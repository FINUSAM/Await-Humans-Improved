"""Project webhook subscriptions — `/api/projects/{ref}/webhooks`.

Managing them needs `configure_project` (or the admin token). Agent
keys can't. See services/webhook_subscription_service.py.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.core.caller import resolve_caller
from awaithumans.server.core.permissions import Permission
from awaithumans.server.core.project_auth import require_project_permission
from awaithumans.server.db.connection import get_session
from awaithumans.server.db.models import Project, WebhookSubscription
from awaithumans.server.schemas.webhook_subscription import (
    CaseEventTypesResponse,
    CreatedWebhookResponse,
    CreateWebhookRequest,
    RetryFailedResponse,
    WebhookSubscriptionResponse,
)
from awaithumans.server.services import project_service
from awaithumans.server.services import webhook_subscription_service as subs
from awaithumans.utils.constants import CASE_EVENT_TYPES

router = APIRouter(tags=["webhooks"])


async def _project(request: Request, session: AsyncSession, ref: str) -> tuple[str | None, Project]:
    caller = await resolve_caller(request, session)
    project = await project_service.get_project(session, ref)
    await require_project_permission(session, caller, project.id, Permission.CONFIGURE_PROJECT)
    return caller.user_id, project


def _health(sub: WebhookSubscription) -> str:
    if sub.failing_since is not None:
        return "failing"
    return "healthy" if sub.last_success_at is not None else "new"


async def _response(session: AsyncSession, sub: WebhookSubscription) -> WebhookSubscriptionResponse:
    return WebhookSubscriptionResponse(
        id=sub.id,
        url=sub.url,
        description=sub.description,
        event_types=sub.event_types,
        active=sub.active,
        created_at=sub.created_at,
        health=_health(sub),
        consecutive_failures=sub.consecutive_failures,
        failing_since=sub.failing_since,
        last_success_at=sub.last_success_at,
        last_failure_at=sub.last_failure_at,
        last_error=sub.last_error,
        failed_deliveries=await subs.failed_deliveries(session, sub.id),
    )


@router.get("/case-event-types", response_model=CaseEventTypesResponse)
async def case_event_types() -> CaseEventTypesResponse:
    return CaseEventTypesResponse(event_types=sorted(CASE_EVENT_TYPES))


@router.get("/projects/{ref}/webhooks", response_model=list[WebhookSubscriptionResponse])
async def list_webhooks(
    ref: str, request: Request, session: AsyncSession = Depends(get_session)
) -> list[WebhookSubscriptionResponse]:
    _, project = await _project(request, session, ref)
    return [await _response(session, s) for s in await subs.list_for_project(session, project.id)]


@router.post(
    "/projects/{ref}/webhooks",
    response_model=CreatedWebhookResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_webhook(
    ref: str,
    body: CreateWebhookRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> CreatedWebhookResponse:
    user_id, project = await _project(request, session, ref)
    sub, secret = await subs.create(
        session,
        project_id=project.id,
        url=body.url,
        description=body.description,
        event_types=body.event_types,
        created_by_user_id=user_id,
    )
    return CreatedWebhookResponse(subscription=await _response(session, sub), secret=secret)


@router.delete("/projects/{ref}/webhooks/{sub_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_webhook(
    ref: str, sub_id: str, request: Request, session: AsyncSession = Depends(get_session)
) -> Response:
    _, project = await _project(request, session, ref)
    await subs.delete(session, project.id, sub_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/projects/{ref}/webhooks/{sub_id}/retry-failed", response_model=RetryFailedResponse)
async def retry_failed(
    ref: str, sub_id: str, request: Request, session: AsyncSession = Depends(get_session)
) -> RetryFailedResponse:
    _, project = await _project(request, session, ref)
    return RetryFailedResponse(requeued=await subs.retry_failed(session, project.id, sub_id))
