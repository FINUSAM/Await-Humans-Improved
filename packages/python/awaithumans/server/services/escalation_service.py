"""Reminders and escalation, so no case stalls before its deadline.

Every time a case reaches someone (created, decided into a review
stage, sent back, reassigned, delegated), the time left until its
deadline becomes that holder's window. The holder is reminded at
`remind_at_percent` of the window; at `escalate_at_percent` the case
moves to a backup: a project member with the escalation role, or —
with no role set — someone who can reassign cases (a lead). The backup
must be able to decide cases and must not already be part of the case.

Policy comes from the agent's per-case `escalation` first, then the
project. Escalation only moves cases between people: a case that still
times out ends `timed_out`, and nothing is executed.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.core.permissions import Permission
from awaithumans.server.db.models import (
    AuditEntry,
    Project,
    ProjectMembership,
    ProjectPermissionGrant,
    Task,
    TaskApproval,
    User,
)
from awaithumans.server.services.availability import available_clause
from awaithumans.server.services.exceptions import InvalidEscalationPolicyError
from awaithumans.server.services.task_router_eligibility import eligible_users_query
from awaithumans.types import EscalationPolicy
from awaithumans.utils.constants import TERMINAL_STATUSES_SET
from awaithumans.utils.time import ensure_utc

logger = logging.getLogger("awaithumans.server.services.escalation_service")

# Alert kinds (see channels/case_alerts.py).
ASSIGNED = "assigned"
REVIEW = "review"
SENT_BACK = "sent_back"
REMINDER = "reminder"
ESCALATED = "escalated"
DELEGATED = "delegated"


@dataclass(frozen=True)
class Alert:
    user_id: str
    task_id: str
    kind: str


def normalize_policy(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    if not raw:
        return None
    try:
        policy = EscalationPolicy.model_validate(raw)
    except ValidationError as exc:
        raise InvalidEscalationPolicyError(f"escalation: {exc.errors()[0]['msg']}") from exc
    if (
        policy.remind_at_percent
        and policy.escalate_at_percent
        and policy.remind_at_percent >= policy.escalate_at_percent
    ):
        raise InvalidEscalationPolicyError(
            "escalation: the reminder must come before the escalation."
        )
    return policy.model_dump(exclude_none=True) or None


def _effective(task: Task, project: Project | None) -> tuple[int | None, int | None, str | None]:
    override = task.escalation_policy or {}
    remind = override.get("remind_at_percent", project.reminder_at_percent if project else None)
    escalate = override.get("escalate_at_percent", project.escalate_at_percent if project else None)
    role = override.get("role", project.escalation_role if project else None)
    return remind or None, escalate or None, role


async def reschedule(session: AsyncSession, task: Task, now: datetime | None = None) -> None:
    """Start a fresh reminder / escalation window for the case's current
    holder. Mutates `task`; the caller commits."""
    now = now or datetime.now(timezone.utc)
    task.reminded_at = None
    task.escalated_at = None
    task.remind_at = None
    task.escalate_at = None
    if task.status in TERMINAL_STATUSES_SET or task.timeout_at is None:
        session.add(task)
        return
    project = await session.get(Project, task.project_id) if task.project_id else None
    remind, escalate, _ = _effective(task, project)
    window = ensure_utc(task.timeout_at) - now
    if window.total_seconds() > 0:
        if remind:
            task.remind_at = now + window * (remind / 100)
        if escalate:
            task.escalate_at = now + window * (escalate / 100)
    session.add(task)


async def current_holders(session: AsyncSession, task: Task) -> list[str]:
    """Who the case is waiting on right now."""
    if task.status in TERMINAL_STATUSES_SET:
        return []
    if not task.approval_chain or task.approval_stage == 0:
        return [task.assigned_to_user_id] if task.assigned_to_user_id else []
    result = await session.execute(
        select(TaskApproval.user_id).where(
            TaskApproval.task_id == task.id,
            TaskApproval.round == task.approval_round,
            TaskApproval.stage == task.approval_stage,
            TaskApproval.verdict == "pending",
        )
    )
    return [uid for uid in result.scalars().all() if uid]


async def holder_alerts(session: AsyncSession, task: Task, kind: str) -> list[Alert]:
    """One alert per person the case now waits on."""
    return [Alert(uid, task.id, kind) for uid in await current_holders(session, task)]


# ─── Scheduler work ──────────────────────────────────────────────────


async def send_due_reminders(session: AsyncSession, now: datetime) -> list[Alert]:
    due = await session.execute(
        select(Task.id)
        .where(Task.status.notin_(list(TERMINAL_STATUSES_SET)))  # type: ignore[attr-defined]
        .where(Task.remind_at <= now, Task.reminded_at.is_(None))  # type: ignore[union-attr,operator]
    )
    alerts: list[Alert] = []
    for task_id in due.scalars().all():
        claimed = await session.execute(
            update(Task)
            .where(Task.id == task_id, Task.reminded_at.is_(None))  # type: ignore[union-attr]
            .values(reminded_at=now)
        )
        await session.commit()
        if not claimed.rowcount:  # type: ignore[attr-defined]
            continue  # another server instance got it
        task = await session.get(Task, task_id)
        if task is None:
            continue
        holders = await current_holders(session, task)
        session.add(_audit(task, "reminder_sent", {"user_ids": holders}))
        await session.commit()
        alerts += [Alert(uid, task_id, REMINDER) for uid in holders]
    return alerts


async def escalate_due(session: AsyncSession, now: datetime) -> list[Alert]:
    due = await session.execute(
        select(Task.id)
        .where(Task.status.notin_(list(TERMINAL_STATUSES_SET)))  # type: ignore[attr-defined]
        .where(Task.escalate_at <= now, Task.escalated_at.is_(None))  # type: ignore[union-attr,operator]
    )
    alerts: list[Alert] = []
    for task_id in due.scalars().all():
        claimed = await session.execute(
            update(Task)
            .where(Task.id == task_id, Task.escalated_at.is_(None))  # type: ignore[union-attr]
            .values(escalated_at=now)
        )
        await session.commit()
        if not claimed.rowcount:  # type: ignore[attr-defined]
            continue
        task = await session.get(Task, task_id)
        if task is not None and task.project_id is not None:
            await session.refresh(task)
            alerts += await _escalate(session, task, now)
    return alerts


async def _people_in_case(session: AsyncSession, task: Task) -> set[str]:
    result = await session.execute(
        select(TaskApproval.user_id)
        .where(TaskApproval.task_id == task.id, TaskApproval.verdict != "superseded")
        .where(TaskApproval.user_id.is_not(None))  # type: ignore[union-attr]
    )
    people = {uid for uid in result.scalars().all() if uid}
    if task.assigned_to_user_id:
        people.add(task.assigned_to_user_id)
    return people


async def pick_backups(
    session: AsyncSession, task: Task, count: int, excluded: set[str]
) -> list[User]:
    assert task.project_id is not None
    project = await session.get(Project, task.project_id)
    _, _, role = _effective(task, project)
    stmt = eligible_users_query(task.project_id).where(available_clause())
    if role:
        stmt = stmt.where(ProjectMembership.role == role)
    else:
        leads = select(ProjectPermissionGrant.membership_id).where(
            ProjectPermissionGrant.permission == Permission.REASSIGN_CASES.value
        )
        stmt = stmt.where(ProjectMembership.id.in_(leads))  # type: ignore[attr-defined]
    if excluded:
        stmt = stmt.where(User.id.notin_(excluded))  # type: ignore[attr-defined]
    stmt = stmt.order_by(
        User.last_assigned_at.asc().nulls_first(),  # type: ignore[union-attr]
        User.created_at.asc(),  # type: ignore[attr-defined]
    ).limit(count)
    users = list((await session.execute(stmt)).scalars().unique().all())
    for user in users:
        user.last_assigned_at = datetime.now(timezone.utc)
        session.add(user)
    return users


async def _escalate(session: AsyncSession, task: Task, now: datetime) -> list[Alert]:
    excluded = await _people_in_case(session, task)
    if not task.approval_chain or task.approval_stage == 0:
        backups = await pick_backups(session, task, 1, excluded)
        if not backups:
            return await _no_backup(session, task)
        backup = backups[0]
        previous = task.assigned_to_user_id
        moved = await session.execute(
            update(Task)
            .where(Task.id == task.id, Task.approval_stage == task.approval_stage)
            .where(Task.status.notin_(list(TERMINAL_STATUSES_SET)))  # type: ignore[attr-defined]
            .values(assigned_to_user_id=backup.id, assigned_to_email=backup.email, updated_at=now)
        )
        if not moved.rowcount:  # type: ignore[attr-defined]
            await session.rollback()
            return []
        session.add(
            _audit(
                task, "escalated", {"stage": 0, "from_user_id": previous, "to_user_id": backup.id}
            )
        )
        await session.commit()
        return [Alert(backup.id, task.id, ESCALATED)]

    slots = (
        (
            await session.execute(
                select(TaskApproval).where(
                    TaskApproval.task_id == task.id,
                    TaskApproval.round == task.approval_round,
                    TaskApproval.stage == task.approval_stage,
                    TaskApproval.verdict == "pending",
                )
            )
        )
        .scalars()
        .all()
    )
    backups = await pick_backups(session, task, len(slots), excluded)
    if not backups:
        return await _no_backup(session, task)
    alerts: list[Alert] = []
    # Fewer backups than open slots: the rest stay with their holders.
    for slot, backup in zip(slots, backups, strict=False):
        session.add(
            _audit(
                task,
                "escalated",
                {"stage": slot.stage, "from_user_id": slot.user_id, "to_user_id": backup.id},
            )
        )
        slot.user_id = backup.id
        session.add(slot)
        alerts.append(Alert(backup.id, task.id, ESCALATED))
    await session.commit()
    return alerts


async def _no_backup(session: AsyncSession, task: Task) -> list[Alert]:
    logger.warning("Task %s: escalation found no available backup", task.id)
    session.add(_audit(task, "escalation_failed", {"reason": "no_available_backup"}))
    await session.commit()
    # Remind whoever still holds it rather than going silent.
    return [Alert(uid, task.id, REMINDER) for uid in await current_holders(session, task)]


def _audit(task: Task, action: str, extra: dict[str, Any]) -> AuditEntry:
    return AuditEntry(
        task_id=task.id,
        from_status=task.status.value,
        to_status=task.status.value,
        action=action,
        actor_type="system",
        channel="escalation",
        extra_data=extra,
    )
