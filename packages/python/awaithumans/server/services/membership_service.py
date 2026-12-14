"""Project memberships and permission grants (the access matrix).

Rules enforced here, not in routes, so the CLI and any future caller
get them too:

- A manager can only grant or revoke permissions they hold themselves
  (`actor_permissions`); `None` means unrestricted (platform admin
  appointing a project's first admin, CLI, legacy admin token).
- A project can never be left without an active member holding
  `manage_members`.
- Every change writes an access-log entry in the same transaction.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.core.permissions import Permission, sorted_values
from awaithumans.server.db.models import (
    Project,
    ProjectMembership,
    ProjectPermissionGrant,
    User,
)
from awaithumans.server.services import access_log_service
from awaithumans.server.services.access_log_service import Actor
from awaithumans.server.services.exceptions import (
    LastProjectManagerError,
    MembershipNotFoundError,
    PermissionEscalationError,
    ProjectArchivedError,
    UserNotFoundError,
)


@dataclass(frozen=True)
class MemberView:
    user: User
    membership: ProjectMembership
    permissions: frozenset[Permission]


# ─── Reads ───────────────────────────────────────────────────────────


async def get_membership(
    session: AsyncSession, *, project_id: str, user_id: str
) -> ProjectMembership | None:
    result = await session.execute(
        select(ProjectMembership).where(
            ProjectMembership.project_id == project_id,
            ProjectMembership.user_id == user_id,
        )
    )
    return result.scalar_one_or_none()


async def permissions_for(
    session: AsyncSession, *, project_id: str, user_id: str
) -> frozenset[Permission]:
    """The caller's granted permissions in one project (empty if not a member)."""
    result = await session.execute(
        select(ProjectPermissionGrant.permission)
        .join(ProjectMembership, ProjectMembership.id == ProjectPermissionGrant.membership_id)
        .where(ProjectMembership.project_id == project_id, ProjectMembership.user_id == user_id)
    )
    return _parse(result.scalars().all())


async def project_ids_with_permission(
    session: AsyncSession, *, user_id: str, permission: Permission
) -> list[str]:
    result = await session.execute(
        select(ProjectMembership.project_id)
        .join(
            ProjectPermissionGrant,
            ProjectPermissionGrant.membership_id == ProjectMembership.id,
        )
        .where(
            ProjectMembership.user_id == user_id,
            ProjectPermissionGrant.permission == permission.value,
        )
    )
    return list(result.scalars().all())


async def permissions_by_project(
    session: AsyncSession, *, user_id: str
) -> dict[str, frozenset[Permission]]:
    """Every project the user belongs to → their permissions there."""
    result = await session.execute(
        select(ProjectMembership.project_id, ProjectPermissionGrant.permission)
        .outerjoin(
            ProjectPermissionGrant,
            ProjectPermissionGrant.membership_id == ProjectMembership.id,
        )
        .where(ProjectMembership.user_id == user_id)
    )
    grouped: dict[str, set[str]] = {}
    for project_id, perm in result.all():
        grouped.setdefault(project_id, set())
        if perm is not None:
            grouped[project_id].add(perm)
    return {pid: _parse(perms) for pid, perms in grouped.items()}


async def projects_for_user(
    session: AsyncSession, *, user_id: str
) -> list[tuple[Project, frozenset[Permission]]]:
    """Active projects the user belongs to, with their permissions, by name."""
    by_project = await permissions_by_project(session, user_id=user_id)
    if not by_project:
        return []
    result = await session.execute(
        select(Project)
        .where(Project.id.in_(list(by_project)))  # type: ignore[attr-defined]
        .where(Project.archived_at.is_(None))  # type: ignore[union-attr]
        .order_by(Project.name)
    )
    return [(p, by_project[p.id]) for p in result.scalars().all()]


async def list_members(session: AsyncSession, *, project_id: str) -> list[MemberView]:
    rows = await session.execute(
        select(User, ProjectMembership)
        .join(ProjectMembership, ProjectMembership.user_id == User.id)
        .where(ProjectMembership.project_id == project_id)
        .order_by(User.display_name, User.email)
    )
    pairs = rows.all()
    grants = await _grants_for([m.id for _, m in pairs], session)
    return [
        MemberView(user=u, membership=m, permissions=grants.get(m.id, frozenset()))
        for u, m in pairs
    ]


# ─── Writes ──────────────────────────────────────────────────────────


async def set_member(
    session: AsyncSession,
    *,
    project: Project,
    user_id: str,
    permissions: frozenset[Permission],
    role: str | None,
    access_level: str | None,
    pool: str | None,
    actor: Actor,
    actor_permissions: frozenset[Permission] | None,
) -> MemberView:
    """Add a member or replace their permissions + routing labels."""
    if project.archived_at is not None:
        raise ProjectArchivedError(project.slug)
    user = await session.get(User, user_id)
    if user is None:
        raise UserNotFoundError(user_id)

    membership = await get_membership(session, project_id=project.id, user_id=user_id)
    before_perms = (
        await permissions_for(session, project_id=project.id, user_id=user_id)
        if membership
        else frozenset()
    )
    _check_escalation(before_perms ^ permissions, actor_permissions)
    if Permission.MANAGE_MEMBERS in before_perms and Permission.MANAGE_MEMBERS not in permissions:
        await _ensure_other_manager(session, project, excluding_user_id=user_id)

    now = datetime.now(timezone.utc)
    before = _snapshot(membership, before_perms) if membership else None
    if membership is None:
        membership = ProjectMembership(project_id=project.id, user_id=user_id)
    membership.role = role or None
    membership.access_level = access_level or None
    membership.pool = pool or None
    membership.updated_at = now
    session.add(membership)
    await session.flush()

    await session.execute(
        delete(ProjectPermissionGrant).where(
            ProjectPermissionGrant.membership_id == membership.id  # type: ignore[arg-type]
        )
    )
    for perm in permissions:
        session.add(ProjectPermissionGrant(membership_id=membership.id, permission=perm.value))

    access_log_service.record(
        session,
        actor=actor,
        action="member_added" if before is None else "member_updated",
        project_id=project.id,
        target_user_id=user_id,
        before=before,
        after=_snapshot(membership, permissions),
    )
    await session.commit()
    await session.refresh(membership)
    return MemberView(user=user, membership=membership, permissions=permissions)


async def remove_member(
    session: AsyncSession,
    *,
    project: Project,
    user_id: str,
    actor: Actor,
    actor_permissions: frozenset[Permission] | None,
) -> None:
    membership = await get_membership(session, project_id=project.id, user_id=user_id)
    if membership is None:
        raise MembershipNotFoundError(project.slug, user_id)
    perms = await permissions_for(session, project_id=project.id, user_id=user_id)
    # Removing someone revokes everything they hold — same rule as revoking.
    _check_escalation(perms, actor_permissions)
    if Permission.MANAGE_MEMBERS in perms:
        await _ensure_other_manager(session, project, excluding_user_id=user_id)

    await session.execute(
        delete(ProjectPermissionGrant).where(
            ProjectPermissionGrant.membership_id == membership.id  # type: ignore[arg-type]
        )
    )
    await session.delete(membership)
    access_log_service.record(
        session,
        actor=actor,
        action="member_removed",
        project_id=project.id,
        target_user_id=user_id,
        before=_snapshot(membership, perms),
    )
    await session.commit()


# ─── Helpers ─────────────────────────────────────────────────────────


def _parse(values: object) -> frozenset[Permission]:
    known = {p.value for p in Permission}
    # Ignore grants for permissions this build doesn't know (e.g. after a
    # downgrade) rather than failing every request for that member.
    return frozenset(Permission(v) for v in values if v in known)  # type: ignore[attr-defined]


def _check_escalation(
    changed: frozenset[Permission], actor_permissions: frozenset[Permission] | None
) -> None:
    if actor_permissions is None:
        return
    not_held = changed - actor_permissions
    if not_held:
        raise PermissionEscalationError(sorted_values(frozenset(not_held)))


async def _ensure_other_manager(
    session: AsyncSession, project: Project, *, excluding_user_id: str
) -> None:
    count = await session.execute(
        select(func.count())
        .select_from(ProjectMembership)
        .join(
            ProjectPermissionGrant,
            ProjectPermissionGrant.membership_id == ProjectMembership.id,
        )
        .join(User, User.id == ProjectMembership.user_id)
        .where(
            ProjectMembership.project_id == project.id,
            ProjectMembership.user_id != excluding_user_id,
            ProjectPermissionGrant.permission == Permission.MANAGE_MEMBERS.value,
            User.active == True,  # noqa: E712 — SQLAlchemy idiom
        )
    )
    if count.scalar_one() == 0:
        raise LastProjectManagerError(project.slug)


async def _grants_for(
    membership_ids: list[str], session: AsyncSession
) -> dict[str, frozenset[Permission]]:
    if not membership_ids:
        return {}
    result = await session.execute(
        select(ProjectPermissionGrant.membership_id, ProjectPermissionGrant.permission).where(
            ProjectPermissionGrant.membership_id.in_(membership_ids)  # type: ignore[attr-defined]
        )
    )
    grouped: dict[str, set[str]] = {}
    for mid, perm in result.all():
        grouped.setdefault(mid, set()).add(perm)
    return {mid: _parse(perms) for mid, perms in grouped.items()}


def _snapshot(membership: ProjectMembership, perms: frozenset[Permission]) -> dict[str, object]:
    return {
        "permissions": sorted_values(perms),
        "role": membership.role,
        "access_level": membership.access_level,
        "pool": membership.pool,
    }


async def search_candidates(session: AsyncSession, *, query: str, limit: int) -> list[User]:
    """Active directory users matching `query` (email / name substring)."""
    needle = f"%{query.strip().lower()}%"
    result = await session.execute(
        select(User)
        .where(User.active == True)  # noqa: E712 — SQLAlchemy idiom
        .where(
            func.lower(func.coalesce(User.email, "")).like(needle)
            | func.lower(func.coalesce(User.display_name, "")).like(needle)
        )
        .order_by(User.display_name, User.email)
        .limit(limit)
    )
    return list(result.scalars().all())
