"""Project webhook subscriptions: create, list, delete, retry.

A subscription sends the project's case events to one URL, signed
with its own secret. The secret is returned once by `create` and is
stored only encrypted (PAYLOAD_KEY at-rest encryption).
"""

from __future__ import annotations

import secrets
from datetime import datetime, timezone
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.core.encryption import decrypt_str, encrypt_str
from awaithumans.server.db.models import (
    WebhookDelivery,
    WebhookDeliveryStatus,
    WebhookSubscription,
)
from awaithumans.server.services.exceptions import (
    InvalidWebhookSubscriptionError,
    WebhookSubscriptionLimitError,
    WebhookSubscriptionNotFoundError,
)
from awaithumans.utils.constants import (
    CASE_EVENT_TYPES,
    MAX_WEBHOOK_SUBSCRIPTIONS_PER_PROJECT,
    WEBHOOK_DESCRIPTION_MAX_LENGTH,
    WEBHOOK_SUBSCRIPTION_SECRET_BYTES,
    WEBHOOK_SUBSCRIPTION_SECRET_PREFIX,
    WEBHOOK_URL_MAX_LENGTH,
)


def _check_url(url: str) -> str:
    url = url.strip()
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.netloc:
        raise InvalidWebhookSubscriptionError("The URL must be an absolute http(s) URL.")
    if len(url) > WEBHOOK_URL_MAX_LENGTH:
        raise InvalidWebhookSubscriptionError(
            f"The URL is longer than {WEBHOOK_URL_MAX_LENGTH} characters."
        )
    return url


def _check_types(event_types: list[str] | None) -> list[str] | None:
    if not event_types:
        return None  # every event
    unknown = sorted(set(event_types) - CASE_EVENT_TYPES)
    if unknown:
        raise InvalidWebhookSubscriptionError(
            f"Unknown event type(s): {', '.join(unknown)}. "
            f"Known: {', '.join(sorted(CASE_EVENT_TYPES))}."
        )
    return sorted(set(event_types))


def display_url(url: str) -> str:
    """The URL without its query string or credentials — safe to show in
    alerts and logs (query strings often carry tokens)."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    return f"{parts.scheme}://{host}{parts.path}"


async def create(
    session: AsyncSession,
    *,
    project_id: str,
    url: str,
    description: str | None,
    event_types: list[str] | None,
    created_by_user_id: str | None,
) -> tuple[WebhookSubscription, str]:
    """Returns the subscription and its secret (the only time it's shown)."""
    count = await session.scalar(
        select(func.count())
        .select_from(WebhookSubscription)
        .where(WebhookSubscription.project_id == project_id)
    )
    if (count or 0) >= MAX_WEBHOOK_SUBSCRIPTIONS_PER_PROJECT:
        raise WebhookSubscriptionLimitError(
            f"A project can have at most {MAX_WEBHOOK_SUBSCRIPTIONS_PER_PROJECT} webhooks."
        )
    secret = WEBHOOK_SUBSCRIPTION_SECRET_PREFIX + secrets.token_urlsafe(
        WEBHOOK_SUBSCRIPTION_SECRET_BYTES
    )
    sub = WebhookSubscription(
        project_id=project_id,
        url=_check_url(url),
        description=(description or "").strip()[:WEBHOOK_DESCRIPTION_MAX_LENGTH] or None,
        event_types=_check_types(event_types),
        secret_encrypted=encrypt_str(secret),
        created_by_user_id=created_by_user_id,
    )
    session.add(sub)
    await session.commit()
    await session.refresh(sub)
    return sub, secret


async def list_for_project(session: AsyncSession, project_id: str) -> list[WebhookSubscription]:
    rows = await session.execute(
        select(WebhookSubscription)
        .where(WebhookSubscription.project_id == project_id)
        .order_by(WebhookSubscription.created_at)  # type: ignore[arg-type]
    )
    return list(rows.scalars().all())


async def active_for_project(session: AsyncSession, project_id: str) -> list[WebhookSubscription]:
    return [s for s in await list_for_project(session, project_id) if s.active]


def wants(sub: WebhookSubscription, event_type: str) -> bool:
    return sub.event_types is None or event_type in sub.event_types


def secret_of(sub: WebhookSubscription) -> str:
    return decrypt_str(sub.secret_encrypted)


async def get(session: AsyncSession, project_id: str, sub_id: str) -> WebhookSubscription:
    sub = await session.get(WebhookSubscription, sub_id)
    if sub is None or sub.project_id != project_id:
        raise WebhookSubscriptionNotFoundError("No such webhook in this project.")
    return sub


async def delete(session: AsyncSession, project_id: str, sub_id: str) -> None:
    """Remove the subscription and stop its queued deliveries. Delivery
    history stays (as abandoned rows) for the record."""
    sub = await get(session, project_id, sub_id)
    pending = await session.execute(
        select(WebhookDelivery)
        .where(WebhookDelivery.subscription_id == sub.id)
        .where(WebhookDelivery.status == WebhookDeliveryStatus.PENDING)
    )
    for row in pending.scalars().all():
        row.status = WebhookDeliveryStatus.ABANDONED
        row.last_error = "Webhook removed"
        session.add(row)
    await session.delete(sub)
    await session.commit()


async def failed_deliveries(session: AsyncSession, sub_id: str) -> int:
    return int(
        await session.scalar(
            select(func.count())
            .select_from(WebhookDelivery)
            .where(WebhookDelivery.subscription_id == sub_id)
            .where(WebhookDelivery.status == WebhookDeliveryStatus.ABANDONED)
        )
        or 0
    )


async def retry_failed(session: AsyncSession, project_id: str, sub_id: str) -> int:
    """Put every abandoned delivery of this subscription back in the
    queue, due now. Returns how many were requeued."""
    sub = await get(session, project_id, sub_id)
    now = datetime.now(timezone.utc)
    rows = await session.execute(
        select(WebhookDelivery)
        .where(WebhookDelivery.subscription_id == sub.id)
        .where(WebhookDelivery.status == WebhookDeliveryStatus.ABANDONED)
    )
    count = 0
    for row in rows.scalars().all():
        row.status = WebhookDeliveryStatus.PENDING
        row.next_attempt_at = now
        # A fresh age window, or the age cap would abandon it again at once.
        row.created_at = now
        row.updated_at = now
        session.add(row)
        count += 1
    await session.commit()
    return count
