"""Projects, per-project permission grants, agent keys, access log.

Introduces project-based isolation (Jenkins-style matrix authorisation):

- ``projects`` — the isolation unit.
- ``project_memberships`` — (project, user) with project-scoped routing
  labels (role / access_level / pool).
- ``project_permission_grants`` — one row per granted permission.
- ``agent_keys`` — project-scoped bearer keys for AI agents.
- ``access_log_entries`` — who changed whose access.
- ``tasks.project_id`` / ``tasks.created_by_agent_key_id``.
- ``users.is_platform_auditor``.

Data migration — nothing loses access it had before:

- A "default" project is created and every existing task moves into it.
- Existing operators (who could see and act on every task) become
  project admins of the default project.
- Existing active non-operator users become reviewers there, keeping
  their role / access_level / pool as membership routing labels.

Revision ID: 6d2f0a9c1b7e
Revises: 4c51f4e2d8f9
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone
from uuid import uuid4

import sqlalchemy as sa

from alembic import op

revision: str = "6d2f0a9c1b7e"
down_revision: str | None = "4c51f4e2d8f9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ALL_PERMISSIONS = (
    "view_cases",
    "decide_cases",
    "reassign_cases",
    "cancel_cases",
    "view_audit",
    "manage_agents",
    "configure_project",
    "manage_members",
)
_REVIEWER_PERMISSIONS = ("decide_cases",)


def _ts(name: str, *, nullable: bool = False, index: bool = False) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable, index=index)


def upgrade() -> None:
    op.create_table(
        "projects",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(), nullable=True),
        sa.Column("created_by_user_id", sa.String(), nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
        _ts("archived_at", nullable=True),
    )
    op.create_index("ix_projects_slug", "projects", ["slug"], unique=True)

    op.create_table(
        "project_memberships",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("project_id", sa.String(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("role", sa.String(), nullable=True),
        sa.Column("access_level", sa.String(), nullable=True),
        sa.Column("pool", sa.String(), nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
        sa.UniqueConstraint("project_id", "user_id", name="uq_project_memberships_project_user"),
    )
    op.create_index("ix_project_memberships_project_id", "project_memberships", ["project_id"])
    op.create_index("ix_project_memberships_user_id", "project_memberships", ["user_id"])

    op.create_table(
        "project_permission_grants",
        sa.Column(
            "membership_id",
            sa.String(),
            sa.ForeignKey("project_memberships.id"),
            primary_key=True,
        ),
        sa.Column("permission", sa.String(length=40), primary_key=True),
    )
    op.create_index(
        "ix_project_permission_grants_permission",
        "project_permission_grants",
        ["permission"],
    )

    op.create_table(
        "agent_keys",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("project_id", sa.String(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("key_prefix", sa.String(length=12), nullable=False),
        sa.Column("created_by_user_id", sa.String(), nullable=True),
        _ts("created_at"),
        _ts("last_used_at", nullable=True),
        _ts("revoked_at", nullable=True),
    )
    op.create_index("ix_agent_keys_project_id", "agent_keys", ["project_id"])

    op.create_table(
        "access_log_entries",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("project_id", sa.String(), nullable=True),
        sa.Column("action", sa.String(length=40), nullable=False),
        sa.Column("actor_kind", sa.String(length=20), nullable=False),
        sa.Column("actor_user_id", sa.String(), nullable=True),
        sa.Column("target_user_id", sa.String(), nullable=True),
        sa.Column("target_agent_key_id", sa.String(), nullable=True),
        sa.Column("before", sa.JSON(), nullable=True),
        sa.Column("after", sa.JSON(), nullable=True),
        _ts("created_at", index=True),
    )
    op.create_index("ix_access_log_entries_project_id", "access_log_entries", ["project_id"])
    op.create_index(
        "ix_access_log_entries_target_user_id", "access_log_entries", ["target_user_id"]
    )

    with op.batch_alter_table("tasks", schema=None) as batch_op:
        batch_op.add_column(sa.Column("project_id", sa.String(), nullable=True))
        batch_op.add_column(sa.Column("created_by_agent_key_id", sa.String(), nullable=True))
        batch_op.create_index("ix_tasks_project_id", ["project_id"])
        batch_op.create_index("ix_tasks_created_by_agent_key_id", ["created_by_agent_key_id"])
        batch_op.create_foreign_key("fk_tasks_project_id", "projects", ["project_id"], ["id"])

    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "is_platform_auditor",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )

    _migrate_existing_data()


def _migrate_existing_data() -> None:
    bind = op.get_bind()
    now = datetime.now(timezone.utc)

    projects = sa.table(
        "projects",
        sa.column("id", sa.String),
        sa.column("slug", sa.String),
        sa.column("name", sa.String),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    memberships = sa.table(
        "project_memberships",
        sa.column("id", sa.String),
        sa.column("project_id", sa.String),
        sa.column("user_id", sa.String),
        sa.column("role", sa.String),
        sa.column("access_level", sa.String),
        sa.column("pool", sa.String),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    grants = sa.table(
        "project_permission_grants",
        sa.column("membership_id", sa.String),
        sa.column("permission", sa.String),
    )
    access_log = sa.table(
        "access_log_entries",
        sa.column("id", sa.String),
        sa.column("project_id", sa.String),
        sa.column("action", sa.String),
        sa.column("actor_kind", sa.String),
        sa.column("target_user_id", sa.String),
        sa.column("after", sa.JSON),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    tasks = sa.table("tasks", sa.column("project_id", sa.String))

    default_id = uuid4().hex
    bind.execute(
        projects.insert().values(
            id=default_id, slug="default", name="Default", created_at=now, updated_at=now
        )
    )
    bind.execute(tasks.update().values(project_id=default_id))

    users = bind.execute(
        sa.text("SELECT id, is_operator, active, role, access_level, pool FROM users")
    ).fetchall()
    for user_id, is_operator, active, role, access_level, pool in users:
        if not is_operator and not active:
            continue
        perms = _ALL_PERMISSIONS if is_operator else _REVIEWER_PERMISSIONS
        membership_id = uuid4().hex
        bind.execute(
            memberships.insert().values(
                id=membership_id,
                project_id=default_id,
                user_id=user_id,
                role=role,
                access_level=access_level,
                pool=pool,
                created_at=now,
                updated_at=now,
            )
        )
        for perm in perms:
            bind.execute(grants.insert().values(membership_id=membership_id, permission=perm))
        bind.execute(
            access_log.insert().values(
                id=uuid4().hex,
                project_id=default_id,
                action="member_added",
                actor_kind="migration",
                target_user_id=user_id,
                after={"permissions": sorted(perms)},
                created_at=now,
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_column("is_platform_auditor")
    with op.batch_alter_table("tasks", schema=None) as batch_op:
        batch_op.drop_constraint("fk_tasks_project_id", type_="foreignkey")
        batch_op.drop_index("ix_tasks_created_by_agent_key_id")
        batch_op.drop_index("ix_tasks_project_id")
        batch_op.drop_column("created_by_agent_key_id")
        batch_op.drop_column("project_id")
    op.drop_table("access_log_entries")
    op.drop_table("agent_keys")
    op.drop_table("project_permission_grants")
    op.drop_table("project_memberships")
    op.drop_table("projects")
