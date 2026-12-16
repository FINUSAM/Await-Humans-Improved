"""Per-task authorisation — every check is resolved against the task's project.

| Action   | admin token  | agent key         | user session                                  |
|----------|--------------|-------------------|-----------------------------------------------|
| read     | yes          | own cases         | `view_cases`, assignee*, or platform auditor  |
| audit    | yes          | own cases         | `view_audit`, assignee*, or platform auditor  |
| complete | no           | no                | assignee AND `decide_cases`                   |
| claim    | no identity  | no                | `decide_cases`                                |
| reassign | no           | no                | `reassign_cases`                              |
| review   | no           | no                | holder of the pending approval slot**         |
| cancel   | yes          | own cases         | `cancel_cases`                                |

*assignee = assigned to the caller AND they still hold `decide_cases`.
 Reviewers in a case's approval chain count as assignees for reading.
**and still holding `decide_cases`; the service checks the slot.

Decisions are made only by the person the case is assigned to. Tokens
(admin or agent) can raise, track and cancel cases but never decide
them, so nobody can approve their own request. A lead who wants a case
decided by someone else reassigns it; they can't submit on the
assignee's behalf.

The platform-admin flag grants nothing here: a platform admin needs
explicit project permissions like everyone else. "Own cases" for an
agent key means tasks it created (`created_by_agent_key_id`).
"""

from __future__ import annotations

from fastapi import HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.core.auth import SessionClaims
from awaithumans.server.core.caller import Caller, resolve_caller
from awaithumans.server.core.permissions import Permission
from awaithumans.server.core.project_auth import caller_permissions
from awaithumans.server.db.models import Task
from awaithumans.server.services.approval_service import has_approval_role
from awaithumans.server.services.membership_service import project_ids_with_permission
from awaithumans.server.services.task_scope import TaskScope

_NO_ACCESS = "You don't have access to this task."


def _deny() -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_NO_ACCESS)


def _agent_owns(caller: Caller, task: Task) -> bool:
    return (
        caller.kind == "agent"
        and task.project_id == caller.agent_project_id
        and task.created_by_agent_key_id == caller.agent_key_id
    )


def _is_assignee(caller: Caller, task: Task) -> bool:
    return caller.user_id is not None and task.assigned_to_user_id == caller.user_id


async def _active_assignee(
    session: AsyncSession, caller: Caller, task: Task, perms: frozenset[Permission]
) -> bool:
    """Assignees — and reviewers in the case's approval chain — see the
    case only while they can still decide in that project; removing
    someone from a project revokes it."""
    if Permission.DECIDE_CASES not in perms or caller.user_id is None:
        return False
    if _is_assignee(caller, task):
        return True
    return bool(task.approval_chain) and await has_approval_role(
        session, task_id=task.id, user_id=caller.user_id
    )


async def _perms(session: AsyncSession, caller: Caller, task: Task) -> frozenset[Permission]:
    if task.project_id is None:
        return frozenset()
    return await caller_permissions(session, caller, task.project_id)


async def require_task_read(request: Request, session: AsyncSession, task: Task) -> Caller:
    caller = await resolve_caller(request, session)
    if caller.kind == "admin_token" or _agent_owns(caller, task):
        return caller
    if caller.kind == "user":
        if caller.is_platform_auditor:
            return caller
        perms = await _perms(session, caller, task)
        if Permission.VIEW_CASES in perms or await _active_assignee(session, caller, task, perms):
            return caller
    raise _deny()


async def require_task_audit(request: Request, session: AsyncSession, task: Task) -> Caller:
    caller = await resolve_caller(request, session)
    if caller.kind == "admin_token" or _agent_owns(caller, task):
        return caller
    if caller.kind == "user":
        if caller.is_platform_auditor:
            return caller
        perms = await _perms(session, caller, task)
        if Permission.VIEW_AUDIT in perms or await _active_assignee(session, caller, task, perms):
            return caller
    raise _deny()


async def require_task_complete(request: Request, session: AsyncSession, task: Task) -> Caller:
    caller = await resolve_caller(request, session)
    if caller.kind != "user":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "API tokens can create, track and cancel cases but can't decide them. "
                "The assigned reviewer decides in the dashboard."
            ),
        )
    perms = await _perms(session, caller, task)
    if Permission.DECIDE_CASES not in perms:
        raise _deny()
    if not _is_assignee(caller, task):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Only the person this case is assigned to can decide it. "
                "Claim it if it's unassigned, or ask a lead to reassign it."
            ),
        )
    return caller


async def require_task_claim(request: Request, session: AsyncSession, task: Task) -> Caller:
    caller = await resolve_caller(request, session)
    if caller.kind != "user":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Claim requires a logged-in user; tokens have no identity to assign.",
        )
    if Permission.DECIDE_CASES not in await _perms(session, caller, task):
        raise _deny()
    return caller


async def require_task_review(request: Request, session: AsyncSession, task: Task) -> Caller:
    """A signed-in reviewer who can still decide in the case's project.
    Whether they hold a pending slot is checked by approval_service."""
    caller = await resolve_caller(request, session)
    if caller.kind != "user":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Approvals are given by people in the dashboard, not by API tokens.",
        )
    if Permission.DECIDE_CASES not in await _perms(session, caller, task):
        raise _deny()
    return caller


async def require_task_reassign(request: Request, session: AsyncSession, task: Task) -> Caller:
    caller = await resolve_caller(request, session)
    if caller.kind == "user" and Permission.REASSIGN_CASES in await _perms(session, caller, task):
        return caller
    raise _deny()


async def require_task_cancel(request: Request, session: AsyncSession, task: Task) -> Caller:
    caller = await resolve_caller(request, session)
    if caller.kind == "admin_token" or _agent_owns(caller, task):
        return caller
    if caller.kind == "user" and Permission.CANCEL_CASES in await _perms(session, caller, task):
        return caller
    raise _deny()


async def task_list_scope(request: Request, session: AsyncSession) -> TaskScope:
    caller = await resolve_caller(request, session)
    if caller.kind == "admin_token":
        return TaskScope(unrestricted=True)
    if caller.kind == "agent":
        return TaskScope(
            project_ids=(caller.agent_project_id or "",), agent_key_id=caller.agent_key_id
        )
    if caller.is_platform_auditor:
        return TaskScope(unrestricted=True)
    assert caller.user_id is not None
    ids = await project_ids_with_permission(
        session, user_id=caller.user_id, permission=Permission.VIEW_CASES
    )
    return TaskScope(
        project_ids=tuple(ids), assigned_user_id=caller.user_id, approver_user_id=caller.user_id
    )


# ─── Platform-level (non-task) helpers ───────────────────────────────


def caller_user_id(request: Request) -> str | None:
    """The directory user ID of a cookie-authenticated caller, else None."""
    claims = getattr(request.state, "auth_claims", None)
    return claims.user_id if isinstance(claims, SessionClaims) else None


def require_operator_or_admin(request: Request) -> None:
    """Platform-operational surfaces (e.g. webhook delivery metadata):
    platform admins or the admin token. Not for case data."""
    if getattr(request.state, "auth_admin_token", False):
        return
    claims = getattr(request.state, "auth_claims", None)
    if isinstance(claims, SessionClaims) and claims.is_operator:
        return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Operator access required.")
