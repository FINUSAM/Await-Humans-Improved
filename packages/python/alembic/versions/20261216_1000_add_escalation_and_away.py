"""Reminders, escalation and out-of-office.

- ``users``: ``away_until``, ``delegate_user_id``.
- ``projects``: ``reminder_at_percent`` (default 50),
  ``escalate_at_percent`` (default 75), ``escalation_role``.
- ``tasks``: ``escalation_policy``, ``remind_at`` / ``escalate_at``
  (indexed, read by the escalation scheduler), ``reminded_at``,
  ``escalated_at``.

Open cases created before this migration get no reminder schedule;
they are picked up the next time they reach someone.

Revision ID: 3c9d1e5f7a42
Revises: 8a3e5c7d9f21
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "3c9d1e5f7a42"
down_revision: str | None = "8a3e5c7d9f21"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ts(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.DateTime(timezone=True), nullable=True)


def upgrade() -> None:
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(_ts("away_until"))
        batch_op.add_column(sa.Column("delegate_user_id", sa.String(), nullable=True))

    with op.batch_alter_table("projects", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("reminder_at_percent", sa.Integer(), nullable=True, server_default="50")
        )
        batch_op.add_column(
            sa.Column("escalate_at_percent", sa.Integer(), nullable=True, server_default="75")
        )
        batch_op.add_column(sa.Column("escalation_role", sa.String(length=80), nullable=True))

    with op.batch_alter_table("tasks", schema=None) as batch_op:
        batch_op.add_column(sa.Column("escalation_policy", sa.JSON(), nullable=True))
        batch_op.add_column(_ts("remind_at"))
        batch_op.add_column(_ts("escalate_at"))
        batch_op.add_column(_ts("reminded_at"))
        batch_op.add_column(_ts("escalated_at"))
        batch_op.create_index("ix_tasks_remind_at", ["remind_at"])
        batch_op.create_index("ix_tasks_escalate_at", ["escalate_at"])


def downgrade() -> None:
    with op.batch_alter_table("tasks", schema=None) as batch_op:
        batch_op.drop_index("ix_tasks_escalate_at")
        batch_op.drop_index("ix_tasks_remind_at")
        batch_op.drop_column("escalated_at")
        batch_op.drop_column("reminded_at")
        batch_op.drop_column("escalate_at")
        batch_op.drop_column("remind_at")
        batch_op.drop_column("escalation_policy")
    with op.batch_alter_table("projects", schema=None) as batch_op:
        batch_op.drop_column("escalation_role")
        batch_op.drop_column("escalate_at_percent")
        batch_op.drop_column("reminder_at_percent")
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_column("delegate_user_id")
        batch_op.drop_column("away_until")
