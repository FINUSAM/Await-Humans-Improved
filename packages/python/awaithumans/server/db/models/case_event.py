"""One row per meaningful thing that happened to a case.

Written in the same transaction as the audit entry it mirrors (see
`db/case_event_capture.py`), so an event can't be lost between "the
decision committed" and "the event was queued" — the outbox pattern.

A scheduler tick then *prepares* each event: it builds the full
decision record, freezes the exact JSON body that subscribers get in
`body`, and queues one signed delivery per matching project webhook
subscription. The read API serves the same frozen bodies, so a
receiver that missed a delivery can catch up and see byte-identical
data.

`seq` is an always-increasing integer for cursoring; `id` is the
public event id receivers de-duplicate on. There is deliberately no
foreign key to `tasks`: events (like audit entries) outlive a deleted
case.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Index, LargeBinary
from sqlmodel import Column, Field, SQLModel

from awaithumans.server.db.models.base import new_id, tz_timestamp_column, utc_now


class CaseEvent(SQLModel, table=True):
    __tablename__ = "case_events"

    seq: int | None = Field(default=None, primary_key=True)
    id: str = Field(default_factory=new_id, unique=True, index=True)
    task_id: str = Field(index=True)
    audit_id: str = Field(unique=True)
    # Filled when the event is prepared (the task carries the project).
    project_id: str | None = Field(default=None, index=True)

    type: str
    actor_type: str
    actor_email: str | None = Field(default=None)
    channel: str | None = Field(default=None)
    details: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    occurred_at: datetime = Field(default_factory=utc_now, sa_column=tz_timestamp_column())

    # The frozen JSON body (event + full record). NULL until prepared.
    body: bytes | None = Field(default=None, sa_column=Column(LargeBinary, nullable=True))
    prepared_at: datetime | None = Field(
        default=None, sa_column=tz_timestamp_column(nullable=True, index=True)
    )

    __table_args__ = (Index("ix_case_events_project_seq", "project_id", "seq"),)
