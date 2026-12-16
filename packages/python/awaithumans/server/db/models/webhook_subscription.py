"""A project's standing webhook: "send every case event (or these
types) to this URL".

Each subscription has its own signing secret, shown once at creation
and stored encrypted. Secrets are per subscription — not the server-
wide webhook secret — so a receiver for one project can't forge events
for another project's receiver.

The health fields drive delivery-failure alerts: after
WEBHOOK_FAILURE_ALERT_THRESHOLD consecutive failures the project's
managers are alerted once (`alerted_at`), and the first success
clears the failing spell.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON
from sqlmodel import Column, Field, SQLModel

from awaithumans.server.db.models.base import new_id, tz_timestamp_column, utc_now


class WebhookSubscription(SQLModel, table=True):
    __tablename__ = "webhook_subscriptions"

    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(foreign_key="projects.id", index=True)
    url: str
    description: str | None = Field(default=None)
    # NULL = every event type.
    event_types: list[str] | None = Field(default=None, sa_column=Column(JSON))
    secret_encrypted: str
    active: bool = Field(default=True)
    created_by_user_id: str | None = Field(default=None)
    created_at: datetime = Field(default_factory=utc_now, sa_column=tz_timestamp_column())

    consecutive_failures: int = Field(default=0)
    failing_since: datetime | None = Field(
        default=None, sa_column=tz_timestamp_column(nullable=True)
    )
    alerted_at: datetime | None = Field(default=None, sa_column=tz_timestamp_column(nullable=True))
    last_success_at: datetime | None = Field(
        default=None, sa_column=tz_timestamp_column(nullable=True)
    )
    last_failure_at: datetime | None = Field(
        default=None, sa_column=tz_timestamp_column(nullable=True)
    )
    last_error: str | None = Field(default=None)
