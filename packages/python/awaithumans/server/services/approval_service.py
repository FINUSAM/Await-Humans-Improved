"""Approval chains: review stages after the analyst's decision.

Lifecycle of a case with a chain (see db/models/task_approval.py):

  stage 0  the assignee (analyst) submits the decision form
           → recorded as `submitted`, the case moves to stage 1
  stage k  `required` reviewers, each assigned a pending slot, approve
           → when all have, the case moves to stage k+1; after the last
             stage it completes with the analyst's decision as `response`
           or one sends it back with a comment
           → round + 1, back to the analyst (stage 0)
           → at the project's send-back limit it is rejected instead and
             the case is cancelled: nothing is executed

Rules: nobody acts in two stages of the same case; only the person a
slot is assigned to can act on it; every verdict records the
fingerprint of the exact action + decision it approved.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.db.models import (
    AuditEntry,
    Project,
    ProjectMembership,
    Task,
    TaskApproval,
    TaskStatus,
    User,
)
from awaithumans.server.services.approval_chain import (
    decision_fingerprint,
    stage_label,
    total_approvers,
)
from awaithumans.server.services.availability import available_clause, is_away
from awaithumans.server.services.exceptions import (
    ApprovalChainBelowMinimumError,
    NoPendingApprovalError,
    ReassignTargetNotEligibleError,
    SendBackCommentRequiredError,
    TaskAlreadyTerminalError,
    TaskNotFoundError,
)
from awaithumans.server.services.task_router_eligibility import eligible_users_query
from awaithumans.utils.constants import DEFAULT_MAX_SEND_BACKS, TERMINAL_STATUSES_SET

logger = logging.getLogger("awaithumans.server.services.approval_service")

PENDING = "pending"
SUBMITTED = "submitted"
APPROVED = "approved"
SENT_BACK = "sent_back"
REJECTED = "rejected"
SUPERSEDED = "superseded"

APPROVE = "approve"
SEND_BACK = "send_back"


# ─── Creating a case ─────────────────────────────────────────────────


async def check_chain_for_project(
    session: AsyncSession, project_id: str, chain: list[dict[str, Any]] | None
) -> list[dict[str, Any]] | None:
    """Enforce the project's floor on people per case. The agent chooses
    the chain; the project can only demand more, never less."""
    project = await session.get(Project, project_id)
    if project is not None and project.min_approvers:
        requested = total_approvers(chain)
        if requested < project.min_approvers:
            raise ApprovalChainBelowMinimumError(project.slug, project.min_approvers, requested)
    return chain


# ─── Reads ───────────────────────────────────────────────────────────


async def list_approvals(session: AsyncSession, task_id: str) -> list[TaskApproval]:
    result = await session.execute(
        select(TaskApproval)
        .where(TaskApproval.task_id == task_id)
        .order_by(TaskApproval.round, TaskApproval.stage, TaskApproval.created_at)  # type: ignore[arg-type]
    )
    return list(result.scalars().all())


async def has_approval_role(session: AsyncSession, *, task_id: str, user_id: str) -> bool:
    """Whether the user holds (or held) any part in the case's chain."""
    result = await session.execute(
        select(TaskApproval.id)
        .where(TaskApproval.task_id == task_id, TaskApproval.user_id == user_id)
        .where(TaskApproval.verdict != SUPERSEDED)
        .limit(1)
    )
    return result.scalar_one_or_none() is not None


def pending_task_ids_for(user_id: str) -> Any:
    """Subquery of case ids waiting on this user's approval."""
    return select(TaskApproval.task_id).where(
        TaskApproval.user_id == user_id, TaskApproval.verdict == PENDING
    )


async def people_in_other_stages(session: AsyncSession, task: Task, stage: int) -> set[str]:
    """Everyone who holds a part in the case outside `stage` — they can't
    also act in `stage`. The analyst counts as stage 0."""
    result = await session.execute(
        select(TaskApproval.user_id)
        .where(TaskApproval.task_id == task.id, TaskApproval.stage != stage)
        .where(TaskApproval.user_id.is_not(None))  # type: ignore[union-attr]
        .where(TaskApproval.verdict != SUPERSEDED)
    )
    people = {uid for uid in result.scalars().all() if uid}
    if stage != 0 and task.assigned_to_user_id:
        people.add(task.assigned_to_user_id)
    return people


async def people_in_stage(session: AsyncSession, task: Task, stage: int) -> set[str]:
    """Everyone holding a live slot in `stage` of the current round."""
    result = await session.execute(
        select(TaskApproval.user_id).where(
            TaskApproval.task_id == task.id,
            TaskApproval.round == task.approval_round,
            TaskApproval.stage == stage,
            TaskApproval.verdict != SUPERSEDED,
        )
    )
    return {uid for uid in result.scalars().all() if uid}


# ─── Picking reviewers ───────────────────────────────────────────────


def _stage_query(task: Task, spec: dict[str, Any]) -> Any:
    assert task.project_id is not None
    stmt = eligible_users_query(task.project_id)
    for label in ("role", "access_level", "pool"):
        if spec.get(label) is not None:
            stmt = stmt.where(getattr(ProjectMembership, label) == spec[label])
    if spec.get("emails"):
        stmt = stmt.where(func.lower(User.email).in_(spec["emails"]))
    return stmt


async def is_eligible_for_stage(
    session: AsyncSession, task: Task, stage: int, user_id: str
) -> bool:
    if stage == 0 or not task.approval_chain or task.project_id is None:
        return False
    spec = task.approval_chain[stage - 1]
    result = await session.execute(_stage_query(task, spec).where(User.id == user_id).limit(1))
    return result.scalars().first() is not None


async def _pick_reviewers(
    session: AsyncSession, task: Task, stage: int, count: int
) -> list[str | None]:
    """`count` reviewers for `stage`: last round's reviewers at this stage
    first (continuity after a send-back), then the least recently
    assigned eligible members. Unfilled places come back as None for a
    lead to assign."""
    spec = (task.approval_chain or [])[stage - 1]
    excluded = await people_in_other_stages(session, task, stage)
    picked: list[str] = []

    if task.approval_round > 0:
        prior = await session.execute(
            select(TaskApproval.user_id)
            .where(TaskApproval.task_id == task.id, TaskApproval.stage == stage)
            .where(TaskApproval.round == task.approval_round - 1)
            .where(TaskApproval.user_id.is_not(None))  # type: ignore[union-attr]
            .order_by(TaskApproval.created_at)
        )
        for uid in prior.scalars().all():
            if len(picked) == count or uid is None or uid in excluded or uid in picked:
                continue
            prior_user = await session.get(User, uid)
            if prior_user is None or is_away(prior_user):
                continue
            if await is_eligible_for_stage(session, task, stage, uid):
                picked.append(uid)

    if len(picked) < count:
        stmt = (
            _stage_query(task, spec)
            .where(available_clause())
            .where(User.id.notin_(excluded | set(picked)))  # type: ignore[attr-defined]
            .order_by(
                User.last_assigned_at.asc().nulls_first(),  # type: ignore[union-attr]
                User.created_at.asc(),  # type: ignore[attr-defined]
            )
            .limit(count - len(picked))
        )
        now = datetime.now(timezone.utc)
        for user in (await session.execute(stmt)).scalars().unique().all():
            user.last_assigned_at = now
            session.add(user)
            picked.append(user.id)

    if len(picked) < count:
        logger.info(
            "Task %s stage %s: only %s of %s reviewers available; the rest await a lead.",
            task.id,
            stage,
            len(picked),
            count,
        )
    return [*picked, *([None] * (count - len(picked)))]


async def _open_stage(session: AsyncSession, task: Task, stage: int) -> None:
    spec = (task.approval_chain or [])[stage - 1]
    for uid in await _pick_reviewers(session, task, stage, int(spec.get("required", 1))):
        session.add(
            TaskApproval(task_id=task.id, round=task.approval_round, stage=stage, user_id=uid)
        )


# ─── Transitions ─────────────────────────────────────────────────────


async def record_submission(
    session: AsyncSession,
    task: Task,
    *,
    proposed_response: dict[str, Any],
    user_id: str | None,
) -> None:
    """The analyst's decision went to review (the caller has already
    moved the case to stage 1). Adds rows; the caller commits."""
    session.add(
        TaskApproval(
            task_id=task.id,
            round=task.approval_round,
            stage=0,
            user_id=user_id,
            verdict=SUBMITTED,
            proposed_response=proposed_response,
            decision_fingerprint=decision_fingerprint(task.action, proposed_response),
            decided_at=datetime.now(timezone.utc),
        )
    )
    task.approval_stage = 1
    task.proposed_response = proposed_response
    await _open_stage(session, task, 1)
    await _reschedule(session, task)


async def _load(session: AsyncSession, task_id: str) -> Task:
    task = await session.get(Task, task_id)
    if task is None:
        raise TaskNotFoundError(task_id)
    return task


async def review(
    session: AsyncSession,
    *,
    task_id: str,
    user_id: str,
    user_email: str | None,
    verdict: str,
    comment: str | None,
) -> Task:
    """Approve the analyst's decision, or send it back (comment required)."""
    task = await _load(session, task_id)
    if task.status in TERMINAL_STATUSES_SET:
        raise TaskAlreadyTerminalError(task_id, task.status)
    comment = (comment or "").strip() or None
    if verdict == SEND_BACK and comment is None:
        raise SendBackCommentRequiredError()
    if not task.approval_chain or task.approval_stage == 0:
        raise NoPendingApprovalError(task_id)

    stage, round_ = task.approval_stage, task.approval_round
    slot = (
        await session.execute(
            select(TaskApproval).where(
                TaskApproval.task_id == task_id,
                TaskApproval.round == round_,
                TaskApproval.stage == stage,
                TaskApproval.user_id == user_id,
                TaskApproval.verdict == PENDING,
            )
        )
    ).scalar_one_or_none()
    if slot is None:
        raise NoPendingApprovalError(task_id)

    if verdict == APPROVE:
        new_verdict = APPROVED
    else:
        project = await session.get(Project, task.project_id) if task.project_id else None
        limit = project.max_send_backs if project else DEFAULT_MAX_SEND_BACKS
        new_verdict = SENT_BACK if round_ < limit else REJECTED

    now = datetime.now(timezone.utc)
    claimed = await session.execute(
        update(TaskApproval)
        .where(TaskApproval.id == slot.id, TaskApproval.verdict == PENDING)
        .values(
            verdict=new_verdict,
            comment=comment,
            decision_fingerprint=decision_fingerprint(task.action, task.proposed_response),
            decided_at=now,
        )
    )
    if claimed.rowcount == 0:  # type: ignore[attr-defined]
        raise NoPendingApprovalError(task_id)
    session.add(
        _audit(
            task,
            action={APPROVED: "approved", SENT_BACK: "sent_back", REJECTED: "approval_rejected"}[
                new_verdict
            ],
            email=user_email,
            extra={"stage": stage, "stage_name": stage_label(task.approval_chain, stage)}
            | ({"comment": comment} if comment else {}),
            to_status={
                APPROVED: None,
                SENT_BACK: TaskStatus.ASSIGNED,
                REJECTED: TaskStatus.CANCELLED,
            }[new_verdict],
        )
    )
    # Commit the verdict before counting, so of two reviewers approving
    # at once the later one always sees both approvals.
    await session.commit()

    if new_verdict == APPROVED:
        await _advance_if_stage_complete(session, task, stage, round_, user_email)
    else:
        await _end_round(session, task, stage, round_, rejected=new_verdict == REJECTED)
    await session.refresh(task)
    return task


async def _advance_if_stage_complete(
    session: AsyncSession, task: Task, stage: int, round_: int, email: str | None
) -> None:
    approved = (
        await session.execute(
            select(func.count())
            .select_from(TaskApproval)
            .where(
                TaskApproval.task_id == task.id,
                TaskApproval.round == round_,
                TaskApproval.stage == stage,
                TaskApproval.verdict == APPROVED,
            )
        )
    ).scalar_one()
    chain = task.approval_chain or []
    if approved < int(chain[stage - 1].get("required", 1)):
        return

    now = datetime.now(timezone.utc)
    current = (
        update(Task)
        .where(Task.id == task.id, Task.status == TaskStatus.SUBMITTED)
        .where(Task.approval_stage == stage, Task.approval_round == round_)
    )
    if stage == len(chain):
        moved = await session.execute(
            current.values(
                status=TaskStatus.COMPLETED,
                response=task.proposed_response,
                completed_at=now,
                updated_at=now,
            )
        )
        if moved.rowcount:  # type: ignore[attr-defined]
            session.add(
                _audit(
                    task,
                    action="completed",
                    email=email,
                    to_status=TaskStatus.COMPLETED,
                    extra={"approved_by_stages": len(chain)},
                )
            )
    else:
        moved = await session.execute(current.values(approval_stage=stage + 1, updated_at=now))
        if moved.rowcount:  # type: ignore[attr-defined]
            await session.refresh(task)
            await _open_stage(session, task, stage + 1)
            await _reschedule(session, task)
    await session.commit()


async def _end_round(
    session: AsyncSession, task: Task, stage: int, round_: int, *, rejected: bool
) -> None:
    now = datetime.now(timezone.utc)
    await session.execute(
        update(TaskApproval)
        .where(TaskApproval.task_id == task.id, TaskApproval.round == round_)
        .where(TaskApproval.verdict == PENDING)
        .values(verdict=SUPERSEDED, decided_at=now)
    )
    current = (
        update(Task)
        .where(Task.id == task.id, Task.status == TaskStatus.SUBMITTED)
        .where(Task.approval_stage == stage, Task.approval_round == round_)
    )
    if rejected:
        # Send-back limit reached: close the case. Cancelled means the
        # agent executes nothing — never block an account by default.
        values: dict[str, Any] = {"status": TaskStatus.CANCELLED, "updated_at": now}
    else:
        values = {
            "status": TaskStatus.ASSIGNED,
            "approval_stage": 0,
            "approval_round": round_ + 1,
            "proposed_response": None,
            "completed_by_email": None,
            "completed_by_user_id": None,
            "completed_via_channel": None,
            "updated_at": now,
        }
    ended = await session.execute(current.values(**values))
    if ended.rowcount and not rejected:  # type: ignore[attr-defined]
        await session.refresh(task)
        await _reschedule(session, task)
    await session.commit()


# ─── Reassigning a review slot ───────────────────────────────────────


async def reassign_slot(
    session: AsyncSession,
    *,
    task_id: str,
    slot_id: str,
    to_user_id: str,
    by_email: str | None,
) -> TaskApproval:
    task = await _load(session, task_id)
    if task.status in TERMINAL_STATUSES_SET:
        raise TaskAlreadyTerminalError(task_id, task.status)
    slot = await session.get(TaskApproval, slot_id)
    if (
        slot is None
        or slot.task_id != task_id
        or slot.verdict != PENDING
        or slot.stage != task.approval_stage
        or slot.round != task.approval_round
    ):
        raise NoPendingApprovalError(task_id)

    taken = await session.execute(
        select(TaskApproval.id).where(
            TaskApproval.task_id == task_id,
            TaskApproval.round == slot.round,
            TaskApproval.stage == slot.stage,
            TaskApproval.user_id == to_user_id,
            TaskApproval.verdict != SUPERSEDED,
        )
    )
    if (
        to_user_id in await people_in_other_stages(session, task, slot.stage)
        or taken.first() is not None
        or not await is_eligible_for_stage(session, task, slot.stage, to_user_id)
    ):
        raise ReassignTargetNotEligibleError(to_user_id)

    previous = slot.user_id
    slot.user_id = to_user_id
    session.add(slot)
    await _reschedule(session, task)
    session.add(
        _audit(
            task,
            action="approval_reassigned",
            email=by_email,
            extra={"stage": slot.stage, "from_user_id": previous, "to_user_id": to_user_id},
        )
    )
    await session.commit()
    await session.refresh(slot)
    return slot


async def stage_candidates(session: AsyncSession, task: Task, stage: int) -> list[User]:
    """Who may take a review slot at `stage` (for the reassign picker)."""
    if stage == 0 or not task.approval_chain:
        return []
    excluded = await people_in_other_stages(session, task, stage)
    stmt = _stage_query(task, task.approval_chain[stage - 1]).where(
        User.id.notin_(excluded)  # type: ignore[attr-defined]
    )
    users = list((await session.execute(stmt)).scalars().unique().all())
    return sorted(users, key=lambda u: (u.display_name or u.email or u.id).lower())


async def _reschedule(session: AsyncSession, task: Task) -> None:
    # Imported here: escalation_service imports this module.
    from awaithumans.server.services.escalation_service import reschedule

    await reschedule(session, task)


def _audit(
    task: Task,
    *,
    action: str,
    email: str | None,
    extra: dict[str, Any],
    to_status: TaskStatus | None = None,
) -> AuditEntry:
    return AuditEntry(
        task_id=task.id,
        from_status=task.status.value,
        to_status=(to_status or task.status).value,
        action=action,
        actor_type="human",
        actor_email=email,
        channel="dashboard",
        extra_data=extra,
    )
