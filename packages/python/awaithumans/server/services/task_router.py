"""Task routing — resolve `assign_to` to an eligible member of the task's project.

Only active users who are members of the task's project and hold
`decide_cases` there can be routed a task (see
`task_router_eligibility.py`). Input shapes, in priority order:

1. `{"email": "..."}` / `{"user_id": "..."}` — that exact person. If they
   aren't eligible in this project the create fails with
   `AssigneeNotFoundError` (422) rather than leaving a task nobody may
   complete.
2. `{"emails": [...]}` — the least recently assigned eligible member
   among the listed addresses; 422 if none is eligible.
3. `{"role": ..., "access_level": ..., "pool": ...}` — filters on the
   project membership's routing labels; least recently assigned match.
   No match → unassigned, claimable by any member with `decide_cases`.
4. `None` → the caller tries an implicit assignee from `notify`
   (`task_router_implicit.py`), else unassigned.

Picking bumps `last_assigned_at` in the caller's transaction so fairness
advances only when the task commits. The router never writes the task.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.db.models import ProjectMembership, User
from awaithumans.server.services.availability import available_clause, delegate_for
from awaithumans.server.services.exceptions import AssigneeNotFoundError
from awaithumans.server.services.task_router_eligibility import (
    RoutingResult,
    eligible_users_query,
    get_by_email,
    is_eligible,
    result_from_user,
)
from awaithumans.server.services.task_router_implicit import derive_implicit_assignee

logger = logging.getLogger("awaithumans.server.services.task_router")

__all__ = ["RoutingResult", "derive_implicit_assignee", "resolve_assign_to"]

_EMPTY = RoutingResult(user_id=None, email=None)


async def resolve_assign_to(
    session: AsyncSession,
    assign_to: dict[str, Any] | None,
    project_id: str,
) -> RoutingResult:
    """Resolve `assign_to` within `project_id`. Does NOT commit."""
    if not assign_to:
        return _EMPTY

    explicit_email = assign_to.get("email")
    if explicit_email:
        user = await get_by_email(session, explicit_email)
        if user is None or not await is_eligible(session, project_id=project_id, user=user):
            raise AssigneeNotFoundError(f"email={explicit_email!r}")
        return result_from_user(await delegate_for(session, user, project_id) or user)

    explicit_user_id = assign_to.get("user_id")
    if explicit_user_id:
        user = await session.get(User, explicit_user_id)
        if user is None or not await is_eligible(session, project_id=project_id, user=user):
            raise AssigneeNotFoundError(f"user_id={explicit_user_id!r}")
        return result_from_user(await delegate_for(session, user, project_id) or user)

    candidate_emails = [e for e in assign_to.get("emails") or [] if e]
    if candidate_emails:
        picked = await _pick_least_recently_assigned(
            session, project_id=project_id, emails=candidate_emails
        )
        if picked is None:
            raise AssigneeNotFoundError(f"emails={candidate_emails!r}")
        return _bump(session, picked)

    if "marketplace" in assign_to:
        return _EMPTY

    role = assign_to.get("role")
    access_level = assign_to.get("access_level")
    pool = assign_to.get("pool")
    if not any([role, access_level, pool]):
        return _EMPTY

    picked = await _pick_least_recently_assigned(
        session, project_id=project_id, role=role, access_level=access_level, pool=pool
    )
    if picked is None:
        logger.warning(
            "No eligible member of project %s matched role=%r access_level=%r pool=%r; "
            "task left unassigned for any decide_cases member to claim.",
            project_id,
            role,
            access_level,
            pool,
        )
        return _EMPTY
    return _bump(session, picked)


def _bump(session: AsyncSession, user: User) -> RoutingResult:
    user.last_assigned_at = datetime.now(timezone.utc)
    session.add(user)
    return result_from_user(user)


async def _pick_least_recently_assigned(
    session: AsyncSession,
    *,
    project_id: str,
    role: str | None = None,
    access_level: str | None = None,
    pool: str | None = None,
    emails: list[str] | None = None,
) -> User | None:
    """The eligible member with the oldest `last_assigned_at` (nulls first,
    pinned explicitly because Postgres defaults to NULLS LAST)."""
    stmt = eligible_users_query(project_id).where(available_clause()).order_by(
        User.last_assigned_at.asc().nulls_first(),  # type: ignore[union-attr]
        User.created_at.asc(),  # type: ignore[attr-defined]
    )
    if role is not None:
        stmt = stmt.where(ProjectMembership.role == role)
    if access_level is not None:
        stmt = stmt.where(ProjectMembership.access_level == access_level)
    if pool is not None:
        stmt = stmt.where(ProjectMembership.pool == pool)
    if emails is not None:
        stmt = stmt.where(User.email.in_(emails))  # type: ignore[union-attr]
    result = await session.execute(stmt.limit(1))
    return result.scalar_one_or_none()
