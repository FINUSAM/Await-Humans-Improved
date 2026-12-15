"""Prepare case events and serve them back.

Preparing an event (scheduler tick): build the case's full decision
record, freeze the event JSON in `CaseEvent.body`, and queue one
signed `WebhookDelivery` per active project subscription that wants
this event type. Each event is claimed with an atomic UPDATE first,
so two server instances never prepare the same event twice.

The record is built when the event is prepared — normally within one
webhook-scheduler tick of the action — and stamped `record_as_of`.
The event's own fields (type, actor, details, occurred_at) are exact
as of the action.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.db.models import (
    CaseEvent,
    Project,
    Task,
    WebhookDelivery,
    WebhookDeliveryStatus,
)
from awaithumans.server.services import webhook_subscription_service as subs
from awaithumans.server.services.decision_record import build_record
from awaithumans.utils.constants import CASE_EVENT_PREPARE_BATCH
from awaithumans.utils.event_signing import sign_event
from awaithumans.utils.time import ensure_utc

logger = logging.getLogger("awaithumans.server.services.case_event_service")


def _encode(value: dict[str, Any]) -> bytes:
    return json.dumps(value, separators=(",", ":"), default=str).encode()


def event_json(event: CaseEvent) -> dict[str, Any]:
    """The prepared body as JSON (the read API returns exactly this)."""
    return json.loads(event.body) if event.body else {}


async def _claim(session: AsyncSession, event: CaseEvent, now: datetime) -> bool:
    result = await session.execute(
        update(CaseEvent)
        .where(CaseEvent.seq == event.seq)
        .where(CaseEvent.prepared_at.is_(None))  # type: ignore[union-attr]
        .values(prepared_at=now)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount == 1  # type: ignore[attr-defined]


async def _prepare(session: AsyncSession, event: CaseEvent, now: datetime) -> int:
    task = await session.get(Task, event.task_id)
    project = await session.get(Project, task.project_id) if task else None
    body = {
        "id": event.id,
        # Always increasing per server; order events by it, not by arrival.
        "seq": event.seq,
        "type": event.type,
        "occurred_at": ensure_utc(event.occurred_at).isoformat(),
        "project": (
            {"id": project.id, "slug": project.slug, "name": project.name} if project else None
        ),
        "case_id": event.task_id,
        "actor": {"type": event.actor_type, "email": event.actor_email},
        "channel": event.channel,
        "details": event.details,
        "record_as_of": now.isoformat(),
        "record": await build_record(session, task) if task else None,
    }
    raw = _encode(body)
    event.body = raw
    event.prepared_at = now
    event.project_id = task.project_id if task else None
    session.add(event)
    if task is None:
        return 0  # case deleted before preparation — kept for the read API only
    queued = 0
    for sub in await subs.active_for_project(session, task.project_id):
        if not subs.wants(sub, event.type):
            continue
        session.add(
            WebhookDelivery(
                task_id=task.id,
                url=sub.url,
                body=raw,
                signature=sign_event(subs.secret_of(sub), raw),
                status=WebhookDeliveryStatus.PENDING,
                subscription_id=sub.id,
                event_id=event.id,
            )
        )
        queued += 1
    return queued


async def prepare_due_events(
    session: AsyncSession, *, limit: int = CASE_EVENT_PREPARE_BATCH
) -> int:
    """One tick: prepare up to `limit` events, oldest first. Returns how
    many events were prepared."""
    rows = await session.execute(
        select(CaseEvent)
        .where(CaseEvent.prepared_at.is_(None))  # type: ignore[union-attr]
        .order_by(CaseEvent.seq)  # type: ignore[arg-type]
        .limit(limit)
    )
    prepared = 0
    for event in rows.scalars().all():
        now = datetime.now(timezone.utc)
        if not await _claim(session, event, now):
            continue
        queued = await _prepare(session, event, now)
        await session.commit()
        prepared += 1
        logger.debug("Prepared %s %s (%d deliveries)", event.type, event.id, queued)
    return prepared


async def list_events(
    session: AsyncSession,
    *,
    project_id: str,
    after_seq: int | None,
    since: datetime | None,
    until: datetime | None,
    types: list[str] | None,
    case_id: str | None,
    limit: int,
) -> list[CaseEvent]:
    query = (
        select(CaseEvent)
        .where(CaseEvent.project_id == project_id)
        .where(CaseEvent.prepared_at.is_not(None))  # type: ignore[union-attr]
    )
    if after_seq is not None:
        query = query.where(CaseEvent.seq > after_seq)  # type: ignore[operator]
    if since is not None:
        query = query.where(CaseEvent.occurred_at >= since)
    if until is not None:
        query = query.where(CaseEvent.occurred_at < until)
    if types:
        query = query.where(CaseEvent.type.in_(types))  # type: ignore[attr-defined]
    if case_id:
        query = query.where(CaseEvent.task_id == case_id)
    rows = await session.execute(query.order_by(CaseEvent.seq).limit(limit))  # type: ignore[arg-type]
    return list(rows.scalars().all())
