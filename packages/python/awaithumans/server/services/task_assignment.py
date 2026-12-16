"""Reassigning a case to another reviewer in the same project.

Only the assignee can decide a case (see `core/task_auth`), so a lead
who wants someone else to decide it moves the assignment instead of
submitting on that person's behalf. The target must be an active
project member holding `decide_cases` — the same rule the router uses.
With an approval chain, the analyst can only be changed before they
submit, and never to someone who reviews the case.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import cast

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.db.models import AuditEntry, Task, User
from awaithumans.server.services import approval_service, escalation_service
from awaithumans.server.services.exceptions import (
    ReassignTargetNotEligibleError,
    TaskAlreadyTerminalError,
    TaskAwaitingApprovalError,
)
from awaithumans.server.services.task_router_eligibility import (
    eligible_users_query,
    is_eligible,
)
from awaithumans.server.services.task_service import get_task
from awaithumans.utils.constants import TERMINAL_STATUSES_SET


async def eligible_assignees(session: AsyncSession, task: Task) -> list[User]:
    """Everyone the case may be assigned to, by name."""
    if task.project_id is None or (task.approval_chain and task.approval_stage != 0):
        return []
    excluded = await approval_service.people_in_other_stages(session, task, 0)
    result = await session.execute(eligible_users_query(task.project_id).distinct())
    users = [
        u for u in cast("list[User]", list(result.scalars().all())) if u.id not in excluded
    ]
    return sorted(users, key=lambda u: (u.display_name or u.email or u.id).lower())


async def reassign_task(
    session: AsyncSession,
    *,
    task_id: str,
    to_user_id: str,
    by_user_id: str,
    by_email: str | None,
) -> Task:
    task = await get_task(session, task_id)
    if task.status in TERMINAL_STATUSES_SET:
        raise TaskAlreadyTerminalError(task_id, task.status)
    if task.approval_chain and task.approval_stage != 0:
        raise TaskAwaitingApprovalError(task_id)

    target = await session.get(User, to_user_id)
    if (
        target is None
        or task.project_id is None
        or not await is_eligible(session, project_id=task.project_id, user=target)
        or target.id in await approval_service.people_in_other_stages(session, task, 0)
    ):
        raise ReassignTargetNotEligibleError(to_user_id)

    previous = task.assigned_to_user_id
    if previous == target.id:
        return task

    result = await session.execute(
        update(Task)
        .where(Task.id == task_id)
        .where(Task.status.notin_(list(TERMINAL_STATUSES_SET)))
        .values(
            assigned_to_user_id=target.id,
            assigned_to_email=target.email,
            updated_at=datetime.now(timezone.utc),
        )
    )
    if result.rowcount == 0:
        await session.refresh(task)
        raise TaskAlreadyTerminalError(task_id, task.status)

    session.add(
        AuditEntry(
            task_id=task_id,
            from_status=task.status.value,
            to_status=task.status.value,  # reassign doesn't change status
            action="reassigned",
            actor_type="human",
            actor_email=by_email,
            channel="dashboard",
            extra_data={
                "by_user_id": by_user_id,
                "from_user_id": previous,
                "to_user_id": target.id,
            },
        )
    )
    await session.refresh(task)
    await escalation_service.reschedule(session, task)
    await session.commit()
    await session.refresh(task)
    return task
