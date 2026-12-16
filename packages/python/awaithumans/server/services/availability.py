"""Out of office: who is away, and who covers for them.

A person sets `away_until` and, optionally, a delegate. While they are
away:

- the router and the reviewer picker skip them;
- a case addressed to them by name goes to their delegate, when the
  delegate can decide cases in that project and isn't already part of
  the case;
- the cases they hold when they go away move to the delegate on the
  same terms. Anything the delegate can't take stays put, and
  escalation moves it before the deadline.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.db.models import AuditEntry, Task, TaskApproval, User
from awaithumans.server.services.exceptions import InvalidAwayError
from awaithumans.server.services.task_router_eligibility import is_eligible
from awaithumans.utils.constants import MAX_AWAY_DAYS, TERMINAL_STATUSES_SET
from awaithumans.utils.time import ensure_utc

logger = logging.getLogger("awaithumans.server.services.availability")


def is_away(user: User, now: datetime | None = None) -> bool:
    if user.away_until is None:
        return False
    return ensure_utc(user.away_until) > (now or datetime.now(timezone.utc))


def available_clause(now: datetime | None = None) -> Any:
    """SQL condition: the user is not away right now."""
    now = now or datetime.now(timezone.utc)
    return or_(User.away_until.is_(None), User.away_until <= now)  # type: ignore[union-attr,operator]


async def delegate_for(
    session: AsyncSession,
    user: User,
    project_id: str,
    *,
    excluded: set[str] | None = None,
) -> User | None:
    """The person covering for `user` in `project_id`, or None when
    `user` is here or nobody suitable covers."""
    if not is_away(user) or not user.delegate_user_id:
        return None
    delegate = await session.get(User, user.delegate_user_id)
    if (
        delegate is None
        or not delegate.active
        or is_away(delegate)
        or delegate.id in (excluded or set())
        or not await is_eligible(session, project_id=project_id, user=delegate)
    ):
        return None
    return delegate


async def set_away(
    session: AsyncSession,
    user: User,
    *,
    away_until: datetime | None,
    delegate_user_id: str | None,
) -> list[tuple[str, str]]:
    """Set or clear out-of-office. Returns (task_id, delegate_id) for
    every case handed to the delegate, so the caller can alert them."""
    now = datetime.now(timezone.utc)
    if away_until is not None:
        away_until = ensure_utc(away_until)
        if away_until <= now:
            raise InvalidAwayError("The return date must be in the future.")
        if away_until > now + timedelta(days=MAX_AWAY_DAYS):
            raise InvalidAwayError(f"Out of office can be set for at most {MAX_AWAY_DAYS} days.")
    if delegate_user_id is not None:
        if delegate_user_id == user.id:
            raise InvalidAwayError("You can't be your own delegate.")
        delegate = await session.get(User, delegate_user_id)
        if delegate is None or not delegate.active:
            raise InvalidAwayError("The delegate must be an active user.")

    user.away_until = away_until
    user.delegate_user_id = delegate_user_id if away_until is not None else None
    session.add(user)
    await session.commit()
    await session.refresh(user)
    if away_until is None:
        return []
    return await hand_over_open_work(session, user)


async def hand_over_open_work(session: AsyncSession, user: User) -> list[tuple[str, str]]:
    """Move the away user's open cases and review slots to their delegate."""
    # Imported here: approval_service imports this module for routing.
    from awaithumans.server.services import approval_service, escalation_service

    moved: list[tuple[str, str]] = []
    open_tasks = select(Task).where(Task.status.notin_(list(TERMINAL_STATUSES_SET)))  # type: ignore[attr-defined]

    decided = await session.execute(open_tasks.where(Task.assigned_to_user_id == user.id))
    for task in decided.scalars().all():
        if task.project_id is None or (task.approval_chain and task.approval_stage != 0):
            continue
        excluded = await approval_service.people_in_other_stages(session, task, 0)
        delegate = await delegate_for(session, user, task.project_id, excluded=excluded)
        if delegate is None:
            continue
        result = await session.execute(
            update(Task)
            .where(Task.id == task.id, Task.assigned_to_user_id == user.id)
            .where(Task.status.notin_(list(TERMINAL_STATUSES_SET)))  # type: ignore[attr-defined]
            .values(
                assigned_to_user_id=delegate.id,
                assigned_to_email=delegate.email,
                updated_at=datetime.now(timezone.utc),
            )
        )
        if result.rowcount:  # type: ignore[attr-defined]
            await session.refresh(task)
            await escalation_service.reschedule(session, task)
            session.add(_delegated_audit(task, user, delegate, stage=0))
            moved.append((task.id, delegate.id))

    slots = await session.execute(
        select(TaskApproval, Task)
        .join(Task, Task.id == TaskApproval.task_id)
        .where(TaskApproval.user_id == user.id, TaskApproval.verdict == "pending")
        .where(Task.status.notin_(list(TERMINAL_STATUSES_SET)))  # type: ignore[attr-defined]
    )
    for slot, task in slots.all():
        if task.project_id is None:
            continue
        excluded = await approval_service.people_in_other_stages(session, task, slot.stage)
        excluded |= await approval_service.people_in_stage(session, task, slot.stage)
        delegate = await delegate_for(session, user, task.project_id, excluded=excluded)
        if delegate is None:
            continue
        slot.user_id = delegate.id
        session.add(slot)
        session.add(_delegated_audit(task, user, delegate, stage=slot.stage))
        moved.append((task.id, delegate.id))

    await session.commit()
    if moved:
        logger.info("Handed %s open item(s) of %s to their delegate", len(moved), user.id)
    return moved


def _delegated_audit(task: Task, user: User, delegate: User, *, stage: int) -> AuditEntry:
    return AuditEntry(
        task_id=task.id,
        from_status=task.status.value,
        to_status=task.status.value,
        action="delegated",
        actor_type="system",
        channel="out_of_office",
        extra_data={"stage": stage, "from_user_id": user.id, "to_user_id": delegate.id},
    )
