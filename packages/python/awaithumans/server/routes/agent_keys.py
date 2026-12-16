"""Agent key routes — per project, `manage_agents` only.

Platform admins get no implicit access: an agent key can read the cases
it creates, so minting one is case access and needs the explicit
project permission (granting it to yourself is access-logged).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.core.caller import Caller, resolve_caller
from awaithumans.server.core.permissions import Permission
from awaithumans.server.core.project_auth import require_project_permission
from awaithumans.server.db.connection import get_session
from awaithumans.server.db.models import Project
from awaithumans.server.schemas.project import (
    AgentKeyResponse,
    CreateAgentKeyRequest,
    CreatedAgentKeyResponse,
)
from awaithumans.server.services import agent_key_service, project_service

router = APIRouter(prefix="/projects/{ref}/agent-keys", tags=["agent-keys"])


@router.get("", response_model=list[AgentKeyResponse])
async def list_agent_keys_route(
    ref: str,
    request: Request,
    include_revoked: bool = Query(False),
    session: AsyncSession = Depends(get_session),
) -> list[AgentKeyResponse]:
    _, project = await _authorise(request, session, ref)
    rows = await agent_key_service.list_agent_keys(
        session, project_id=project.id, include_revoked=include_revoked
    )
    return [AgentKeyResponse.model_validate(r) for r in rows]


@router.post("", response_model=CreatedAgentKeyResponse, status_code=201)
async def create_agent_key_route(
    ref: str,
    body: CreateAgentKeyRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> CreatedAgentKeyResponse:
    caller, project = await _authorise(request, session, ref)
    raw, row = await agent_key_service.create_agent_key(
        session, project=project, name=body.name, actor=caller.actor
    )
    return CreatedAgentKeyResponse(**AgentKeyResponse.model_validate(row).model_dump(), key=raw)


@router.delete("/{key_id}", status_code=204, response_class=Response)
async def revoke_agent_key_route(
    ref: str, key_id: str, request: Request, session: AsyncSession = Depends(get_session)
) -> Response:
    caller, project = await _authorise(request, session, ref)
    await agent_key_service.revoke_agent_key(
        session, project=project, key_id=key_id, actor=caller.actor
    )
    return Response(status_code=204)


async def _authorise(request: Request, session: AsyncSession, ref: str) -> tuple[Caller, Project]:
    caller = await resolve_caller(request, session)
    if caller.kind == "agent":
        raise HTTPException(status_code=403, detail="Agent keys can't manage agent keys.")
    project = await project_service.get_project(session, ref)
    await require_project_permission(session, caller, project.id, Permission.MANAGE_AGENTS)
    return caller, project
