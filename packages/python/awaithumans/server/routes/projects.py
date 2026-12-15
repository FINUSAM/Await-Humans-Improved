"""Project routes — projects, members, member search, access log.

Authorisation (see core/project_auth.py):
- create / archive projects: platform admin.
- members, member search, access log: `manage_members` (access log also
  `view_audit`), or a platform admin / auditor for oversight.
- rename / describe: `configure_project` or platform admin.
Platform admins manage structure but see no cases unless granted.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.core.caller import Caller, resolve_caller
from awaithumans.server.core.permissions import (
    ALL_PERMISSIONS,
    PRESETS,
    Permission,
    sorted_values,
)
from awaithumans.server.core.project_auth import (
    caller_permissions,
    manager_scope,
    require_platform_admin,
)
from awaithumans.server.db.connection import get_session
from awaithumans.server.db.models import AccessLogEntry, Project
from awaithumans.server.schemas.project import (
    AccessLogEntryResponse,
    CreateProjectRequest,
    MemberCandidate,
    MemberResponse,
    PermissionCatalog,
    ProjectResponse,
    SetMemberRequest,
    UpdateProjectRequest,
)
from awaithumans.server.services import (
    access_log_service,
    membership_service,
    project_service,
)
from awaithumans.server.services.exceptions import UserNotFoundError
from awaithumans.server.services.membership_service import MemberView
from awaithumans.server.services.user_service import get_user
from awaithumans.utils.constants import ACCESS_LOG_PAGE_MAX, MEMBER_CANDIDATE_SEARCH_LIMIT

router = APIRouter(tags=["projects"])


@router.get("/permissions", response_model=PermissionCatalog)
async def permission_catalog() -> PermissionCatalog:
    """The matrix columns and the presets, for building the members UI."""
    return PermissionCatalog(
        permissions=list(Permission),
        presets={k: sorted(v, key=lambda p: p.value) for k, v in PRESETS.items()},
    )


@router.get("/projects", response_model=list[ProjectResponse])
async def list_projects_route(
    request: Request,
    include_archived: bool = Query(False),
    session: AsyncSession = Depends(get_session),
) -> list[ProjectResponse]:
    caller = await resolve_caller(request, session)
    by_project = (
        await membership_service.permissions_by_project(session, user_id=caller.user_id)
        if caller.user_id
        else {}
    )
    sees_all = (
        caller.kind == "admin_token" or caller.is_platform_admin or caller.is_platform_auditor
    )
    projects = await project_service.list_projects(
        session,
        ids=None if sees_all else list(by_project),
        include_archived=include_archived,
    )
    return [_project(p, by_project.get(p.id, frozenset())) for p in projects]


@router.post("/projects", response_model=ProjectResponse, status_code=201)
async def create_project_route(
    body: CreateProjectRequest, request: Request, session: AsyncSession = Depends(get_session)
) -> ProjectResponse:
    caller = await resolve_caller(request, session)
    require_platform_admin(caller)
    # Validate the first admin before creating, so a typo can't leave a
    # project nobody manages.
    if body.admin_user_id and await get_user(session, body.admin_user_id) is None:
        raise UserNotFoundError(body.admin_user_id)
    project = await project_service.create_project(
        session,
        slug=body.slug,
        name=body.name,
        description=body.description,
        actor=caller.actor,
    )
    if body.admin_user_id:
        await membership_service.set_member(
            session,
            project=project,
            user_id=body.admin_user_id,
            permissions=ALL_PERMISSIONS,
            role=None,
            access_level=None,
            pool=None,
            actor=caller.actor,
            actor_permissions=None,
        )
    return _project(project, await caller_permissions(session, caller, project.id))


@router.get("/projects/{ref}", response_model=ProjectResponse)
async def get_project_route(
    ref: str, request: Request, session: AsyncSession = Depends(get_session)
) -> ProjectResponse:
    caller, project = await _load(request, session, ref)
    perms = await caller_permissions(session, caller, project.id)
    oversight = (
        caller.kind == "admin_token" or caller.is_platform_admin or caller.is_platform_auditor
    )
    if not perms and not oversight and await _not_member(session, caller, project):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    return _project(project, perms)


@router.patch("/projects/{ref}", response_model=ProjectResponse)
async def update_project_route(
    ref: str,
    body: UpdateProjectRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> ProjectResponse:
    caller, project = await _load(request, session, ref)
    if body.archived is not None:
        require_platform_admin(caller)
        project = await project_service.set_archived(
            session, project, archived=body.archived, actor=caller.actor
        )
    if body.name is not None or body.description is not None:
        await manager_scope(session, caller, project.id, Permission.CONFIGURE_PROJECT)
        project = await project_service.update_project(
            session, project, name=body.name, description=body.description, actor=caller.actor
        )
    if body.changes_policy():
        await manager_scope(session, caller, project.id, Permission.CONFIGURE_PROJECT)
        project = await project_service.update_approval_policy(
            session,
            project,
            min_approvers=body.min_approvers,
            max_send_backs=body.max_send_backs,
            actor=caller.actor,
            reminder_at_percent=body.reminder_at_percent,
            escalate_at_percent=body.escalate_at_percent,
            escalation_role=body.escalation_role,
        )
    return _project(project, await caller_permissions(session, caller, project.id))


@router.get("/projects/{ref}/members", response_model=list[MemberResponse])
async def list_members_route(
    ref: str, request: Request, session: AsyncSession = Depends(get_session)
) -> list[MemberResponse]:
    caller, project = await _load(request, session, ref)
    if not caller.is_platform_auditor:
        await manager_scope(session, caller, project.id, Permission.MANAGE_MEMBERS)
    return [
        _member(m) for m in await membership_service.list_members(session, project_id=project.id)
    ]


@router.put("/projects/{ref}/members/{user_id}", response_model=MemberResponse)
async def set_member_route(
    ref: str,
    user_id: str,
    body: SetMemberRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> MemberResponse:
    caller, project = await _load(request, session, ref)
    actor_perms = await manager_scope(session, caller, project.id, Permission.MANAGE_MEMBERS)
    if (body.permissions is None) == (body.preset is None):
        raise HTTPException(status_code=422, detail="Give exactly one of permissions or preset.")
    perms = PRESETS[body.preset] if body.preset else frozenset(body.permissions or [])
    view = await membership_service.set_member(
        session,
        project=project,
        user_id=user_id,
        permissions=perms,
        role=body.role,
        access_level=body.access_level,
        pool=body.pool,
        actor=caller.actor,
        actor_permissions=actor_perms,
    )
    return _member(view)


@router.delete("/projects/{ref}/members/{user_id}", status_code=204, response_class=Response)
async def remove_member_route(
    ref: str, user_id: str, request: Request, session: AsyncSession = Depends(get_session)
) -> Response:
    caller, project = await _load(request, session, ref)
    actor_perms = await manager_scope(session, caller, project.id, Permission.MANAGE_MEMBERS)
    await membership_service.remove_member(
        session,
        project=project,
        user_id=user_id,
        actor=caller.actor,
        actor_permissions=actor_perms,
    )
    return Response(status_code=204)


@router.get("/projects/{ref}/member-candidates", response_model=list[MemberCandidate])
async def member_candidates_route(
    ref: str,
    request: Request,
    q: str = Query(..., min_length=2, max_length=100),
    session: AsyncSession = Depends(get_session),
) -> list[MemberCandidate]:
    caller, project = await _load(request, session, ref)
    await manager_scope(session, caller, project.id, Permission.MANAGE_MEMBERS)
    users = await membership_service.search_candidates(
        session, query=q, limit=MEMBER_CANDIDATE_SEARCH_LIMIT
    )
    return [
        MemberCandidate(user_id=u.id, email=u.email, display_name=u.display_name) for u in users
    ]


@router.get("/projects/{ref}/access-log", response_model=list[AccessLogEntryResponse])
async def access_log_route(
    ref: str,
    request: Request,
    limit: int = Query(50, ge=1, le=ACCESS_LOG_PAGE_MAX),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> list[AccessLogEntryResponse]:
    caller, project = await _load(request, session, ref)
    if not caller.is_platform_auditor:
        perms = await caller_permissions(session, caller, project.id)
        if Permission.VIEW_AUDIT not in perms:
            await manager_scope(session, caller, project.id, Permission.MANAGE_MEMBERS)
    entries = await access_log_service.list_entries(
        session, project_id=project.id, limit=limit, offset=offset
    )
    labels = await access_log_service.labels_for(session, entries)
    return [_log_entry(e, labels) for e in entries]


# ─── Helpers (response shaping only) ─────────────────────────────────


async def _load(request: Request, session: AsyncSession, ref: str) -> tuple[Caller, Project]:
    caller = await resolve_caller(request, session)
    if caller.kind == "agent":
        raise HTTPException(status_code=403, detail="Agent keys can't manage projects.")
    return caller, await project_service.get_project(session, ref)


async def _not_member(session: AsyncSession, caller: Caller, project: Project) -> bool:
    if caller.user_id is None:
        return True
    membership = await membership_service.get_membership(
        session, project_id=project.id, user_id=caller.user_id
    )
    return membership is None


def _project(project: Project, perms: frozenset[Permission]) -> ProjectResponse:
    data = ProjectResponse.model_validate(project)
    data.my_permissions = [Permission(v) for v in sorted_values(perms)]
    return data


def _log_entry(entry: AccessLogEntry, labels: dict[str, str]) -> AccessLogEntryResponse:
    data = AccessLogEntryResponse.model_validate(entry)
    data.actor_label = labels.get(entry.actor_user_id or "")
    target = entry.target_user_id or entry.target_agent_key_id
    data.target_label = labels.get(target or "")
    return data


def _member(view: MemberView) -> MemberResponse:
    return MemberResponse(
        user_id=view.user.id,
        email=view.user.email,
        display_name=view.user.display_name,
        active=view.user.active,
        permissions=[Permission(v) for v in sorted_values(view.permissions)],
        role=view.membership.role,
        access_level=view.membership.access_level,
        pool=view.membership.pool,
    )
