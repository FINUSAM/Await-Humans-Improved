"""Who may be routed a task in a project, and the router's result type.

Eligible assignee = an active directory user who is a member of the
task's project AND holds `decide_cases` there. Routing labels (role /
access_level / pool) are read from the project membership, not the
global user row.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.core.permissions import Permission
from awaithumans.server.db.models import ProjectMembership, ProjectPermissionGrant, User


@dataclass(frozen=True)
class RoutingResult:
    """What the router decided. Mirrors the fields `create_task` needs
    to set on the new task row."""

    user_id: str | None
    email: str | None
    # Not set on the task directly; returned for the channels layer
    # to consult when `notify` was empty and the router had to pick
    # implicit delivery addresses.
    slack_team_id: str | None = None
    slack_user_id: str | None = None


def eligible_users_query(project_id: str) -> Select[tuple[User]]:
    """Active users holding `decide_cases` in `project_id`."""
    return (
        select(User)
        .join(ProjectMembership, ProjectMembership.user_id == User.id)
        .join(
            ProjectPermissionGrant,
            ProjectPermissionGrant.membership_id == ProjectMembership.id,
        )
        .where(
            ProjectMembership.project_id == project_id,
            ProjectPermissionGrant.permission == Permission.DECIDE_CASES.value,
            User.active == True,  # noqa: E712 — SQLAlchemy idiom
        )
    )


async def is_eligible(session: AsyncSession, *, project_id: str, user: User) -> bool:
    result = await session.execute(
        eligible_users_query(project_id).where(User.id == user.id).limit(1)
    )
    return result.scalar_one_or_none() is not None


async def get_by_email(session: AsyncSession, email: str) -> User | None:
    result = await session.execute(select(User).where(User.email == email))
    return result.scalar_one_or_none()


def result_from_user(user: User) -> RoutingResult:
    return RoutingResult(
        user_id=user.id,
        email=user.email,
        slack_team_id=user.slack_team_id,
        slack_user_id=user.slack_user_id,
    )
