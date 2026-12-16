"""Track whether a project webhook subscription is being reached.

Called by the delivery dispatcher after every attempt of a
subscription delivery. Returns the alert to send, if any:

- FAILING once per failing spell, after WEBHOOK_FAILURE_ALERT_THRESHOLD
  consecutive failed attempts;
- ABANDONED every time a delivery gives up (retry window exhausted) —
  a decision record that was never delivered is always worth a page.

The first successful attempt ends the spell and re-arms the alert.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.db.models import WebhookDelivery, WebhookSubscription
from awaithumans.utils.constants import WEBHOOK_FAILURE_ALERT_THRESHOLD

FAILING = "failing"
ABANDONED = "abandoned"


async def note_attempt(
    session: AsyncSession,
    delivery: WebhookDelivery,
    *,
    success: bool,
    abandoned: bool,
    error: str | None,
    now: datetime,
) -> str | None:
    if delivery.subscription_id is None:
        return None
    sub = await session.get(WebhookSubscription, delivery.subscription_id)
    if sub is None:
        return None
    if success:
        sub.consecutive_failures = 0
        sub.failing_since = None
        sub.alerted_at = None
        sub.last_success_at = now
        session.add(sub)
        return None
    sub.consecutive_failures += 1
    sub.last_failure_at = now
    sub.last_error = error
    if sub.failing_since is None:
        sub.failing_since = now
    alert = None
    if sub.consecutive_failures >= WEBHOOK_FAILURE_ALERT_THRESHOLD and sub.alerted_at is None:
        sub.alerted_at = now
        alert = FAILING
    if abandoned:
        alert = ABANDONED
    session.add(sub)
    return alert
