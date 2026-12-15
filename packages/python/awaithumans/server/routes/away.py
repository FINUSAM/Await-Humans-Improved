"""Out of office — `/api/me/away`. See services/availability.py."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.channels.case_alerts import alert_user
from awaithumans.server.core.caller import Caller, resolve_caller
from awaithumans.server.db.connection import get_session
from awaithumans.server.db.models import ProjectMembership, User
from awaithumans.server.schemas import AssigneeCandidate
from awaithumans.server.schemas.away import AwayResponse, SetAwayRequest
from awaithumans.server.services.availability import is_away, set_away
from awaithumans.server.services.escalation_service import DELEGATED
from awaithumans.server.services.task_router_eligibility import eligible_users_query

router = APIRouter(prefix="/me", tags=["out-of-office"])


async def _me(request: Request, session: AsyncSession) -> tuple[Caller, User]:
    caller = await resolve_caller(request, session)
    user = await session.get(User, caller.user_id) if caller.kind == "user" else None
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Sign in to manage out of office."
        )
    return caller, user


async def _response(session: AsyncSession, user: User, handed_over: int = 0) -> AwayResponse:
    if not is_away(user):
        return AwayResponse()
    delegate = await session.get(User, user.delegate_user_id) if user.delegate_user_id else None
    return AwayResponse(
        away_until=user.away_until,
        delegate_user_id=user.delegate_user_id,
        delegate_label=(delegate.display_name or delegate.email) if delegate else None,
        handed_over=handed_over,
    )


@router.get("/away", response_model=AwayResponse)
async def get_away_route(
    request: Request, session: AsyncSession = Depends(get_session)
) -> AwayResponse:
    _, user = await _me(request, session)
    return await _response(session, user)


@router.put("/away", response_model=AwayResponse)
async def set_away_route(
    body: SetAwayRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
) -> AwayResponse:
    """Go out of office until `away_until`. Open cases move to the
    delegate where they can decide them; the rest escalate as usual."""
    _, user = await _me(request, session)
    moved = await set_away(
        session, user, away_until=body.away_until, delegate_user_id=body.delegate_user_id
    )
    for task_id, delegate_id in moved:
        background_tasks.add_task(alert_user, delegate_id, task_id, DELEGATED)
    return await _response(session, user, handed_over=len(moved))


@router.delete("/away", response_model=AwayResponse)
async def clear_away_route(
    request: Request, session: AsyncSession = Depends(get_session)
) -> AwayResponse:
    _, user = await _me(request, session)
    await set_away(session, user, away_until=None, delegate_user_id=None)
    return AwayResponse()


@router.get("/delegate-candidates", response_model=list[AssigneeCandidate])
async def delegate_candidates_route(
    request: Request, session: AsyncSession = Depends(get_session)
) -> list[AssigneeCandidate]:
    """People who can decide cases in at least one of your projects."""
    _, user = await _me(request, session)
    mine = select(ProjectMembership.project_id).where(ProjectMembership.user_id == user.id)
    project_ids = list((await session.execute(mine)).scalars().all())
    people: dict[str, User] = {}
    for project_id in project_ids:
        for u in (await session.execute(eligible_users_query(project_id))).scalars().unique():
            if u.id != user.id:
                people[u.id] = u
    ordered = sorted(people.values(), key=lambda u: (u.display_name or u.email or u.id).lower())
    return [
        AssigneeCandidate(user_id=u.id, email=u.email, display_name=u.display_name) for u in ordered
    ]
