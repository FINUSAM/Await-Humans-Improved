"""Reassigning cases — `POST /api/tasks/{id}/reassign` and the picker
that feeds it. Needs `reassign_cases` in the case's project."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.channels.case_alerts import alert_user
from awaithumans.server.core.task_auth import require_task_reassign
from awaithumans.server.db.connection import get_session
from awaithumans.server.routes.tasks import _session_user_email, _task_to_response_with_lookup
from awaithumans.server.schemas import AssigneeCandidate, ReassignTaskRequest, TaskResponse
from awaithumans.server.services.escalation_service import ASSIGNED
from awaithumans.server.services.task_assignment import eligible_assignees, reassign_task
from awaithumans.server.services.task_service import get_task

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.get("/{task_id}/assignee-candidates", response_model=list[AssigneeCandidate])
async def assignee_candidates_route(
    task_id: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> list[AssigneeCandidate]:
    """People this case can be reassigned to: active project members
    with `decide_cases`."""
    task = await get_task(session, task_id)
    await require_task_reassign(request, session, task)
    if task.project_id is None:
        return []
    return [
        AssigneeCandidate(user_id=u.id, email=u.email, display_name=u.display_name)
        for u in await eligible_assignees(session, task)
    ]


@router.post("/{task_id}/reassign", response_model=TaskResponse)
async def reassign_task_route(
    task_id: str,
    body: ReassignTaskRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
) -> TaskResponse:
    """Assign an open case to another eligible reviewer. The previous
    assignee loses the ability to decide it immediately."""
    caller = await require_task_reassign(request, session, await get_task(session, task_id))
    assert caller.user_id is not None  # require_task_reassign only admits users
    task = await reassign_task(
        session,
        task_id=task_id,
        to_user_id=body.user_id,
        by_user_id=caller.user_id,
        by_email=await _session_user_email(request, session),
    )
    background_tasks.add_task(alert_user, body.user_id, task.id, ASSIGNED)
    return await _task_to_response_with_lookup(session, task)
