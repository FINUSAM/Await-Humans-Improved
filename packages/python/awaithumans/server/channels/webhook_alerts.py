"""Tell a project's managers when its decision records aren't arriving.

Recipients: active members holding `configure_project` (the people who
can fix the webhook). Slack DM + email, like case alerts, with the
endpoint (without its query string), the last error and a link to the
project's Webhooks tab. Never includes event content.

Opens its own session and never raises.
"""

from __future__ import annotations

import logging

from sqlalchemy import select

from awaithumans.server.channels.case_alerts import post_slack_dm, send_alert_email
from awaithumans.server.core.config import settings
from awaithumans.server.core.permissions import Permission
from awaithumans.server.db.connection import get_async_session_factory
from awaithumans.server.db.models import (
    Project,
    ProjectMembership,
    ProjectPermissionGrant,
    User,
    WebhookSubscription,
)
from awaithumans.server.services.subscription_health import ABANDONED
from awaithumans.server.services.webhook_subscription_service import display_url

logger = logging.getLogger("awaithumans.server.channels.webhook_alerts")


def webhooks_url(project_slug: str) -> str:
    return f"{settings.PUBLIC_URL.rstrip('/')}/project?ref={project_slug}&tab=webhooks"


def alert_text(kind: str, project: Project, sub: WebhookSubscription) -> tuple[str, str]:
    endpoint = display_url(sub.url)
    if kind == ABANDONED:
        headline = f"A decision record for {project.name} could not be delivered"
        lead = f"Delivery to {endpoint} gave up after retrying."
    else:
        headline = f"Decision records for {project.name} aren't being delivered"
        lead = f"{sub.consecutive_failures} attempts in a row to {endpoint} failed."
    body = (
        f"{lead}\nLast error: {sub.last_error or 'unknown'}\n"
        "Deliveries keep retrying. Once the endpoint works, use Retry failed on the "
        "project's Webhooks tab to resend anything that gave up."
    )
    return headline, body


async def _managers(session, project_id: str) -> list[User]:  # type: ignore[no-untyped-def]
    rows = await session.execute(
        select(User)
        .join(ProjectMembership, ProjectMembership.user_id == User.id)
        .join(ProjectPermissionGrant, ProjectPermissionGrant.membership_id == ProjectMembership.id)
        .where(ProjectMembership.project_id == project_id)
        .where(ProjectPermissionGrant.permission == Permission.CONFIGURE_PROJECT.value)
        .where(User.active.is_(True))  # type: ignore[attr-defined]
    )
    return list(rows.scalars().unique().all())


async def alert_project_managers(subscription_id: str, kind: str) -> None:
    try:
        async with get_async_session_factory()() as session:
            sub = await session.get(WebhookSubscription, subscription_id)
            project = await session.get(Project, sub.project_id) if sub else None
            if sub is None or project is None:
                return
            headline, body = alert_text(kind, project, sub)
            logger.error("%s — %s", headline, body.splitlines()[0])
            link = webhooks_url(project.slug)
            for user in await _managers(session, project.id):
                if user.slack_user_id:
                    await post_slack_dm(session, user.slack_user_id, headline, body, link)
                if user.email:
                    await send_alert_email(user.email, headline, body, link, "webhook_alert")
    except Exception:  # noqa: BLE001 — an alert never fails delivery bookkeeping
        logger.exception("Webhook alert %s for subscription %s failed", kind, subscription_id)
