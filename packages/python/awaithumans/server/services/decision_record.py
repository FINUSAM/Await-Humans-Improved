"""The full decision record for a case — what a records system keeps.

One self-contained JSON object: the case, its project, who it was
assigned to and who decided, the agent's metadata (risk score,
recommendation, ...), the proposed action and its fingerprint, every
approval with reviewer, verdict, comment, fingerprint and time, and
the case history. Sent inside every case event and served by the
read API.

Redaction is honoured: `redact_payload` drops the payload, and a
response cleared after delivery (`redact_response_after_submit`) stays
cleared.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.db.models import AuditEntry, Project, Task, TaskApproval, User
from awaithumans.server.services.approval_chain import stage_label
from awaithumans.utils.constants import TERMINAL_STATUSES_SET
from awaithumans.utils.time import ensure_utc

RECORD_SCHEMA_VERSION = 1


def _iso(dt: datetime | None) -> str | None:
    return ensure_utc(dt).isoformat() if dt is not None else None


def _person(
    users: dict[str, User], user_id: str | None, email: str | None
) -> dict[str, Any] | None:
    user = users.get(user_id) if user_id else None
    if user is None and email is None:
        return None
    return {
        "user_id": user.id if user else user_id,
        "email": user.email if user and user.email else email,
        "name": user.display_name if user else None,
    }


async def _users(session: AsyncSession, ids: set[str]) -> dict[str, User]:
    if not ids:
        return {}
    rows = await session.execute(select(User).where(User.id.in_(ids)))  # type: ignore[attr-defined]
    return {u.id: u for u in rows.scalars().all()}


def _approval(task: Task, row: TaskApproval, users: dict[str, User]) -> dict[str, Any]:
    return {
        "round": row.round,
        "stage": row.stage,
        "stage_label": stage_label(task.approval_chain, row.stage),
        "reviewer": _person(users, row.user_id, None),
        "verdict": row.verdict,
        "comment": row.comment,
        "proposed_response": row.proposed_response,
        "decision_fingerprint": row.decision_fingerprint,
        "assigned_at": _iso(row.created_at),
        "decided_at": _iso(row.decided_at),
    }


def _history(entry: AuditEntry) -> dict[str, Any]:
    return {
        "action": entry.action,
        "at": _iso(entry.created_at),
        "actor_type": entry.actor_type,
        "actor_email": entry.actor_email,
        "channel": entry.channel,
        "from_status": entry.from_status,
        "to_status": entry.to_status,
    }


async def build_record(session: AsyncSession, task: Task) -> dict[str, Any]:
    project = await session.get(Project, task.project_id)
    approvals = list(
        (
            await session.execute(
                select(TaskApproval)
                .where(TaskApproval.task_id == task.id)
                .where(TaskApproval.verdict != "superseded")
                .order_by(TaskApproval.round, TaskApproval.stage, TaskApproval.created_at)  # type: ignore[arg-type]
            )
        )
        .scalars()
        .all()
    )
    trail = list(
        (
            await session.execute(
                select(AuditEntry)
                .where(AuditEntry.task_id == task.id)
                .order_by(AuditEntry.created_at)  # type: ignore[arg-type]
            )
        )
        .scalars()
        .all()
    )
    ids = {a.user_id for a in approvals if a.user_id}
    ids.update(i for i in (task.assigned_to_user_id, task.completed_by_user_id) if i)
    users = await _users(session, ids)

    response_redacted = task.response_redacted_at is not None
    return {
        "schema_version": RECORD_SCHEMA_VERSION,
        "case": {
            "id": task.id,
            "title": task.task,
            "status": task.status.value,
            "project": (
                {"id": project.id, "slug": project.slug, "name": project.name} if project else None
            ),
            "idempotency_key": task.idempotency_key,
            "created_by_agent_key_id": task.created_by_agent_key_id,
            "metadata": task.task_metadata,
            "payload": None if task.redact_payload else task.payload,
            "payload_redacted": task.redact_payload,
            "response": None if response_redacted else task.response,
            "response_redacted": response_redacted,
            "assigned_to": _person(users, task.assigned_to_user_id, task.assigned_to_email),
            "completed_by": _person(users, task.completed_by_user_id, task.completed_by_email),
            "completed_via_channel": task.completed_via_channel,
            "created_at": _iso(task.created_at),
            "timeout_at": _iso(task.timeout_at),
            "completed_at": _iso(task.completed_at),
            "timed_out_at": _iso(task.timed_out_at),
        },
        "action": task.action,
        "action_fingerprint": task.action_fingerprint,
        "approval": (
            {
                "chain": task.approval_chain,
                "stage": task.approval_stage,
                "round": task.approval_round,
            }
            if task.approval_chain
            else None
        ),
        "approvals": [_approval(task, a, users) for a in approvals],
        "history": [_history(e) for e in trail],
    }


async def list_decided(
    session: AsyncSession,
    *,
    project_id: str,
    since: datetime | None,
    until: datetime | None,
    limit: int,
    offset: int,
) -> list[Task]:
    """Finished cases of a project, ordered by when they finished
    (completed, timed out, or last updated for cancelled ones)."""
    finished_at = func.coalesce(Task.completed_at, Task.timed_out_at, Task.updated_at)
    query = (
        select(Task)
        .where(Task.project_id == project_id)
        .where(Task.status.in_(TERMINAL_STATUSES_SET))  # type: ignore[attr-defined]
    )
    if since is not None:
        query = query.where(finished_at >= since)
    if until is not None:
        query = query.where(finished_at < until)
    rows = await session.execute(query.order_by(finished_at, Task.id).offset(offset).limit(limit))
    return list(rows.scalars().all())
