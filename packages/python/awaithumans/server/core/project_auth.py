"""Project-level authorisation helpers (membership / permission checks)."""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.core.caller import Caller
from awaithumans.server.core.permissions import Permission
from awaithumans.server.services.membership_service import permissions_for

_FORBIDDEN = "You don't have permission to do this in this project."


async def caller_permissions(
    session: AsyncSession, caller: Caller, project_id: str
) -> frozenset[Permission]:
    """Explicit grants only — the platform-admin flag grants nothing here."""
    if caller.kind != "user" or caller.user_id is None:
        return frozenset()
    return await permissions_for(session, project_id=project_id, user_id=caller.user_id)


async def require_project_permission(
    session: AsyncSession, caller: Caller, project_id: str, permission: Permission
) -> frozenset[Permission]:
    """Allow the legacy admin token, or a user holding `permission`.

    Returns the user's permission set (for escalation checks), or None-
    equivalent empty set for the admin token."""
    if caller.kind == "admin_token":
        return frozenset()
    perms = await caller_permissions(session, caller, project_id)
    if permission not in perms:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_FORBIDDEN)
    return perms


def require_platform_admin(caller: Caller) -> None:
    if caller.kind == "admin_token" or caller.is_platform_admin:
        return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Platform admin required.")


async def manager_scope(
    session: AsyncSession, caller: Caller, project_id: str, permission: Permission
) -> frozenset[Permission] | None:
    """For administrative actions that platform admins may also perform
    (managing members, reading the member list / access log).

    Returns None when the caller is unrestricted (admin token or platform
    admin — e.g. appointing a project's first admin), otherwise the
    caller's permissions after checking they hold `permission`. Callers
    pass the result to membership_service as `actor_permissions` so the
    "only grant what you hold" rule applies to project managers."""
    if caller.kind == "admin_token" or caller.is_platform_admin:
        return None
    return await require_project_permission(session, caller, project_id, permission)


async def require_records_access(session: AsyncSession, caller: Caller, project_id: str) -> None:
    """Who may read a project's decision records (events + records):

    - the admin token;
    - an agent key of this project (a records service is usually one);
    - a platform auditor;
    - a member holding both `view_cases` and `view_audit` (records carry
      payloads and responses as well as the trail).
    """
    if caller.kind == "admin_token" or caller.is_platform_auditor:
        return
    if caller.kind == "agent":
        if caller.agent_project_id == project_id:
            return
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_FORBIDDEN)
    perms = await caller_permissions(session, caller, project_id)
    if not {Permission.VIEW_CASES, Permission.VIEW_AUDIT} <= perms:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_FORBIDDEN)
