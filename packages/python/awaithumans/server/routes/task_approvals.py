"""Approval chains — read the chain, review, and reassign a review slot.

`POST /api/tasks/{id}/review` is how a reviewer approves the analyst's
decision or sends it back. See services/approval_service.py.
"""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.channels.case_alerts import alert_user, send_alerts
from awaithumans.server.channels.slack.post_completion import update_slack_messages_for_task
from awaithumans.server.core.task_auth import (
    require_task_read,
    require_task_reassign,
    require_task_review,
)
from awaithumans.server.db.connection import get_session
from awaithumans.server.db.models import Task, TaskApproval, User
from awaithumans.server.routes.tasks import _session_user_email, _task_to_response_with_lookup
from awaithumans.server.schemas import AssigneeCandidate, TaskResponse
from awaithumans.server.schemas.approval import (
    ApprovalResponse,
    ReassignApprovalRequest,
    ReviewRequest,
)
from awaithumans.server.services import approval_service, escalation_service
from awaithumans.server.services.approval_chain import stage_label
from awaithumans.server.services.escalation_service import REVIEW, SENT_BACK
from awaithumans.server.services.exceptions import NoPendingApprovalError
from awaithumans.server.services.task_service import get_task
from awaithumans.server.services.webhook_dispatch import enqueue_completion_webhook
from awaithumans.utils.constants import TERMINAL_STATUSES_SET

router = APIRouter(prefix="/tasks", tags=["approvals"])


def _label(user: User | None) -> str | None:
    if user is None:
        return None
    return user.display_name or user.email or (user.slack_user_id and f"@{user.slack_user_id}")


async def _approval_responses(
    session: AsyncSession, task: Task, rows: list[TaskApproval]
) -> list[ApprovalResponse]:
    ids = {r.user_id for r in rows if r.user_id}
    users: dict[str, User] = {}
    if ids:
        result = await session.execute(select(User).where(User.id.in_(ids)))  # type: ignore[attr-defined]
        users = {u.id: u for u in result.scalars().all()}
    return [
        ApprovalResponse(
            id=r.id,
            round=r.round,
            stage=r.stage,
            stage_name=stage_label(task.approval_chain, r.stage),
            user_id=r.user_id,
            user_label=_label(users.get(r.user_id or "")),
            verdict=r.verdict,
            comment=r.comment,
            proposed_response=r.proposed_response,
            decision_fingerprint=r.decision_fingerprint,
            created_at=r.created_at,
            decided_at=r.decided_at,
        )
        for r in rows
    ]


@router.get("/{task_id}/approvals", response_model=list[ApprovalResponse])
async def list_approvals_route(
    task_id: str, request: Request, session: AsyncSession = Depends(get_session)
) -> list[ApprovalResponse]:
    """Everyone's part in the case's approval chain, oldest first."""
    task = await get_task(session, task_id)
    await require_task_read(request, session, task)
    rows = await approval_service.list_approvals(session, task_id)
    return await _approval_responses(session, task, rows)


@router.post("/{task_id}/review", response_model=TaskResponse)
async def review_route(
    task_id: str,
    body: ReviewRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
) -> TaskResponse:
    """Approve the analyst's decision or send it back to them."""
    before = await get_task(session, task_id)
    caller = await require_task_review(request, session, before)
    assert caller.user_id is not None  # require_task_review only admits users
    stage_before, round_before = before.approval_stage, before.approval_round
    task = await approval_service.review(
        session,
        task_id=task_id,
        user_id=caller.user_id,
        user_email=await _session_user_email(request, session),
        verdict=body.verdict,
        comment=body.comment,
    )
    if task.status in TERMINAL_STATUSES_SET:
        await enqueue_completion_webhook(session, task)
        background_tasks.add_task(update_slack_messages_for_task, task.id)
    elif (task.approval_stage, task.approval_round) != (stage_before, round_before):
        # Moved on: the next stage's approvers, or the analyst on a send-back.
        kind = SENT_BACK if task.approval_stage == 0 else REVIEW
        background_tasks.add_task(
            send_alerts, await escalation_service.holder_alerts(session, task, kind)
        )
    return await _task_to_response_with_lookup(session, task)


async def _pending_slot(session: AsyncSession, task_id: str, slot_id: str) -> TaskApproval:
    slot = await session.get(TaskApproval, slot_id)
    if slot is None or slot.task_id != task_id:
        raise NoPendingApprovalError(task_id)
    return slot


@router.get("/{task_id}/approvals/{slot_id}/candidates", response_model=list[AssigneeCandidate])
async def slot_candidates_route(
    task_id: str, slot_id: str, request: Request, session: AsyncSession = Depends(get_session)
) -> list[AssigneeCandidate]:
    """Who may take this review slot: eligible for the stage, and not
    acting in another stage of the case."""
    task = await get_task(session, task_id)
    await require_task_reassign(request, session, task)
    slot = await _pending_slot(session, task_id, slot_id)
    users = await approval_service.stage_candidates(session, task, slot.stage)
    return [
        AssigneeCandidate(user_id=u.id, email=u.email, display_name=u.display_name) for u in users
    ]


@router.post("/{task_id}/approvals/{slot_id}/reassign", response_model=ApprovalResponse)
async def reassign_slot_route(
    task_id: str,
    slot_id: str,
    body: ReassignApprovalRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
) -> ApprovalResponse:
    """Give an open review slot to someone else (needs `reassign_cases`)."""
    task = await get_task(session, task_id)
    await require_task_reassign(request, session, task)
    background_tasks.add_task(alert_user, body.user_id, task_id, REVIEW)
    slot = await approval_service.reassign_slot(
        session,
        task_id=task_id,
        slot_id=slot_id,
        to_user_id=body.user_id,
        by_email=await _session_user_email(request, session),
    )
    return (await _approval_responses(session, task, [slot]))[0]
