"""Turn audit entries into case events, inside the same flush.

A `before_flush` listener on every ORM session: each new `AuditEntry`
whose action is in CASE_EVENT_ACTIONS gets a sibling `CaseEvent` in
the same transaction. So the event commits if and only if the action
it describes commits — no service needs to remember to emit, and a
crash can't lose an event between the two writes (outbox pattern).

Registered once, at import, by `db/connection.py`.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import Session

from awaithumans.server.db.models import AuditEntry, CaseEvent
from awaithumans.utils.constants import CASE_EVENT_ACTIONS, CASE_EVENT_TYPE_PREFIX


def _capture(session: Session, _flush_context: Any, _instances: Any) -> None:
    for obj in list(session.new):
        if not isinstance(obj, AuditEntry) or obj.action not in CASE_EVENT_ACTIONS:
            continue
        session.add(
            CaseEvent(
                task_id=obj.task_id,
                audit_id=obj.id,
                type=CASE_EVENT_TYPE_PREFIX + obj.action,
                actor_type=obj.actor_type,
                actor_email=obj.actor_email,
                channel=obj.channel,
                details=obj.extra_data,
                occurred_at=obj.created_at,
            )
        )


if not event.contains(Session, "before_flush", _capture):
    event.listen(Session, "before_flush", _capture)
