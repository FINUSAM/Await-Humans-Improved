"""Project model — the unit of isolation for people, agents and cases."""

from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel

from awaithumans.server.db.models.base import new_id, tz_timestamp_column, utc_now
from awaithumans.utils.constants import (
    DEFAULT_ESCALATE_AT_PERCENT,
    DEFAULT_MAX_SEND_BACKS,
    DEFAULT_REMINDER_AT_PERCENT,
)


class Project(SQLModel, table=True):
    __tablename__ = "projects"

    id: str = Field(default_factory=new_id, primary_key=True)
    slug: str = Field(unique=True, index=True, max_length=64)
    name: str = Field(max_length=120)
    description: str | None = Field(default=None)
    created_by_user_id: str | None = Field(default=None)
    created_at: datetime = Field(default_factory=utc_now, sa_column=tz_timestamp_column())
    updated_at: datetime = Field(default_factory=utc_now, sa_column=tz_timestamp_column())
    # Archived projects keep their data and history but accept no new
    # cases and no new agent keys.
    archived_at: datetime | None = Field(default=None, sa_column=tz_timestamp_column(nullable=True))
    # Approval policy. `min_approvers` is a floor on the number of
    # people (analyst + reviewers) every case in the project needs,
    # whatever the agent asks for; None → no floor.
    min_approvers: int | None = Field(default=None)
    max_send_backs: int = Field(default=DEFAULT_MAX_SEND_BACKS)
    # Reminders and escalation, as a percentage of each stage's time
    # left (None → off). The backup is a member with `escalation_role`
    # (or, without one, any member who can reassign cases).
    reminder_at_percent: int | None = Field(default=DEFAULT_REMINDER_AT_PERCENT)
    escalate_at_percent: int | None = Field(default=DEFAULT_ESCALATE_AT_PERCENT)
    escalation_role: str | None = Field(default=None, max_length=80)
