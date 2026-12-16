"""Background loop: send due reminders and escalate due cases.

Reads the indexed `remind_at` / `escalate_at` columns; each case is
claimed with an atomic UPDATE so several server instances can run the
loop without double-sending. Alerts go out after the claim commits.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from awaithumans.server.channels.case_alerts import send_alerts
from awaithumans.server.db.connection import get_async_session_factory
from awaithumans.server.services.escalation_service import escalate_due, send_due_reminders
from awaithumans.utils.constants import ESCALATION_CHECK_INTERVAL_SECONDS

logger = logging.getLogger("awaithumans.escalation_scheduler")


async def run_escalation_scheduler() -> None:
    logger.info(
        "Escalation scheduler started (check interval: %ds)", ESCALATION_CHECK_INTERVAL_SECONDS
    )
    while True:
        try:
            await run_escalation_tick()
        except Exception:  # noqa: BLE001 — keep the loop alive; logged with traceback
            logger.exception("Error in escalation scheduler")
        await asyncio.sleep(ESCALATION_CHECK_INTERVAL_SECONDS)


async def run_escalation_tick(now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    async with get_async_session_factory()() as session:
        alerts = await send_due_reminders(session, now)
        alerts += await escalate_due(session, now)
    await send_alerts(alerts)
