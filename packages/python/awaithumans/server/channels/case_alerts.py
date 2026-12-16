"""Tell one person that a case has reached them.

Sent when a case is assigned or reassigned to someone, waits on their
approval, is sent back to them, needs a reminder, is escalated to them,
or comes to them while covering for someone away.

Deliberately minimal: a Slack DM (when the person has a Slack user id
and a workspace is connected) and an email (when they have an address
and email is configured), each carrying only the case title, the
deadline and a link to the case in the dashboard — never the payload.
Decisions happen in the dashboard, after sign-in.

Runs outside the request (BackgroundTasks / scheduler), opens its own
session, and never raises: a failed alert must not fail the action
that triggered it.
"""

from __future__ import annotations

import html
import logging
from collections.abc import Iterable

from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.channels.email.transport.base import EmailMessage
from awaithumans.server.channels.email.transport.factory import resolve_default_transport
from awaithumans.server.channels.slack.client import get_default_client
from awaithumans.server.core.config import settings
from awaithumans.server.db.connection import get_async_session_factory
from awaithumans.server.db.models import Task, User
from awaithumans.server.services.escalation_service import (
    ASSIGNED,
    DELEGATED,
    ESCALATED,
    REMINDER,
    REVIEW,
    SENT_BACK,
    Alert,
)
from awaithumans.utils.time import ensure_utc

logger = logging.getLogger("awaithumans.server.channels.case_alerts")

_HEADLINES = {
    ASSIGNED: "A case was assigned to you",
    REVIEW: "Your approval is needed",
    SENT_BACK: "A case was sent back to you",
    REMINDER: "Reminder: a case is waiting for you",
    ESCALATED: "A case was escalated to you",
    DELEGATED: "You're covering a case for a colleague who is away",
}


def case_url(task_id: str) -> str:
    return f"{settings.PUBLIC_URL.rstrip('/')}/task?id={task_id}"


def alert_text(kind: str, task: Task) -> tuple[str, str]:
    """(headline, body) — plain text, shared by Slack and email."""
    headline = _HEADLINES.get(kind, "A case needs you")
    deadline = (
        ensure_utc(task.timeout_at).strftime("%Y-%m-%d %H:%M UTC") if task.timeout_at else None
    )
    body = f"{task.task}\n" + (f"Deadline: {deadline}\n" if deadline else "")
    body += f"Open it in the dashboard: {case_url(task.id)}"
    return headline, body


async def send_alerts(alerts: Iterable[Alert]) -> None:
    for alert in alerts:
        await alert_user(alert.user_id, alert.task_id, alert.kind)


async def alert_user(user_id: str, task_id: str, kind: str) -> None:
    if not settings.CASE_ALERTS_ENABLED:
        return
    try:
        async with get_async_session_factory()() as session:
            user = await session.get(User, user_id)
            task = await session.get(Task, task_id)
            if user is None or task is None or not user.active:
                return
            headline, body = alert_text(kind, task)
            if user.slack_user_id:
                await post_slack_dm(session, user.slack_user_id, headline, body, case_url(task_id))
            if user.email:
                await send_alert_email(user.email, headline, body, case_url(task_id))
    except Exception:  # noqa: BLE001 — an alert never fails its trigger
        logger.exception("Case alert %s for task %s to %s failed", kind, task_id, user_id)


async def post_slack_dm(
    session: AsyncSession, slack_user_id: str, headline: str, body: str, url: str
) -> None:
    """DM `headline` + `body` with one "Open in dashboard" button to `url`."""
    client = await get_default_client(session)
    if client is None:
        return
    await client.chat_postMessage(
        channel=slack_user_id,
        text=f"{headline}: {body}",
        blocks=[
            {"type": "section", "text": {"type": "mrkdwn", "text": f"*{headline}*\n{body}"}},
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Open in dashboard"},
                        "url": url,
                    }
                ],
            },
        ],
    )


async def send_alert_email(
    to: str, headline: str, body: str, url: str, kind: str = "case_alert"
) -> None:
    """Email `headline` + `body` with an "Open in dashboard" link to `url`."""
    transport = resolve_default_transport()
    if transport is None or not settings.EMAIL_FROM:
        return
    lines = "<br>".join(html.escape(line) for line in body.splitlines())
    await transport.send(
        EmailMessage(
            to=to,
            subject=headline,
            text=f"{headline}\n\n{body}\n",
            html=(
                f"<p><strong>{html.escape(headline)}</strong></p><p>{lines}</p>"
                f'<p><a href="{html.escape(url)}">Open in dashboard</a></p>'
            ),
            from_email=settings.EMAIL_FROM,
            from_name=settings.EMAIL_FROM_NAME,
            reply_to=settings.EMAIL_REPLY_TO,
            tags={"kind": kind},
        )
    )
