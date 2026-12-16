"""Project membership + permission grants — the rows of the access matrix.

One `ProjectMembership` per (project, user). It carries the user's
approval-routing labels for that project (role / access_level / pool),
which used to live on `User` globally. Permissions are separate rows in
`ProjectPermissionGrant` (one per granted permission) so that "members
of project P holding permission X" is a plain indexed join on both
SQLite and Postgres — no JSON operators.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

from awaithumans.server.db.models.base import new_id, tz_timestamp_column, utc_now


class ProjectMembership(SQLModel, table=True):
    __tablename__ = "project_memberships"

    id: str = Field(default_factory=new_id, primary_key=True)
    project_id: str = Field(foreign_key="projects.id", index=True)
    user_id: str = Field(foreign_key="users.id", index=True)

    # Approval-routing labels, scoped to this project.
    role: str | None = Field(default=None)
    access_level: str | None = Field(default=None)
    pool: str | None = Field(default=None)

    created_at: datetime = Field(default_factory=utc_now, sa_column=tz_timestamp_column())
    updated_at: datetime = Field(default_factory=utc_now, sa_column=tz_timestamp_column())

    __table_args__ = (
        UniqueConstraint("project_id", "user_id", name="uq_project_memberships_project_user"),
    )


class ProjectPermissionGrant(SQLModel, table=True):
    __tablename__ = "project_permission_grants"

    membership_id: str = Field(foreign_key="project_memberships.id", primary_key=True)
    permission: str = Field(primary_key=True, max_length=40, index=True)
