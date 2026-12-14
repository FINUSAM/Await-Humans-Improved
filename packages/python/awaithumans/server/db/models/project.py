"""Project model — the unit of isolation for people, agents and cases."""

from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel

from awaithumans.server.db.models.base import new_id, tz_timestamp_column, utc_now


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
