"""Access log — who changed whose access, and when.

Separate from the per-task `AuditEntry` trail: this records changes to
projects, memberships, permissions and agent keys. Append-only by
convention (no update/delete paths exist in the service layer).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlmodel import JSON, Column, Field, SQLModel

from awaithumans.server.db.models.base import new_id, tz_timestamp_column, utc_now


class AccessLogEntry(SQLModel, table=True):
    __tablename__ = "access_log_entries"

    id: str = Field(default_factory=new_id, primary_key=True)
    # Null for platform-level events (e.g. granting the auditor flag).
    project_id: str | None = Field(default=None, index=True)
    action: str = Field(max_length=40)

    # Who did it. `actor_user_id` is null for the legacy admin token / CLI.
    actor_kind: str = Field(
        max_length=20, description="'user', 'admin_token', 'cli' or 'migration'"
    )
    actor_user_id: str | None = Field(default=None)

    # Who / what it was done to.
    target_user_id: str | None = Field(default=None, index=True)
    target_agent_key_id: str | None = Field(default=None)

    before: dict[str, Any] | None = Field(sa_column=Column(JSON), default=None)
    after: dict[str, Any] | None = Field(sa_column=Column(JSON), default=None)

    created_at: datetime = Field(default_factory=utc_now, sa_column=tz_timestamp_column(index=True))
