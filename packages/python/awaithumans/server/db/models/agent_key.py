"""Project-scoped agent key — how an AI agent authenticates.

Replaces the shared ADMIN_API_TOKEN for agents. A key belongs to exactly
one project: it can create cases there and read / poll / cancel only the
cases it created itself. It can never decide, claim, reassign or touch
another project. Only the SHA-256 of the raw key is stored.
"""

from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel

from awaithumans.server.db.models.base import new_id, tz_timestamp_column, utc_now


class AgentKey(SQLModel, table=True):
    __tablename__ = "agent_keys"

    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(foreign_key="projects.id", index=True)
    name: str = Field(max_length=80)
    key_hash: str = Field(unique=True, max_length=64)
    key_prefix: str = Field(max_length=12)
    created_by_user_id: str | None = Field(default=None)
    created_at: datetime = Field(default_factory=utc_now, sa_column=tz_timestamp_column())
    last_used_at: datetime | None = Field(
        default=None, sa_column=tz_timestamp_column(nullable=True)
    )
    revoked_at: datetime | None = Field(default=None, sa_column=tz_timestamp_column(nullable=True))
