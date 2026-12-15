"""Decision records: case events and project webhook subscriptions.

Revision ID: 5e1b7c9d2a63
Revises: 3c9d1e5f7a42
Create Date: 2026-12-17 10:00:00
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "5e1b7c9d2a63"
down_revision: str | None = "3c9d1e5f7a42"
branch_labels = None
depends_on = None


def _ts(name: str, *, nullable: bool = True) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "case_events",
        sa.Column("seq", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("task_id", sa.String(), nullable=False),
        sa.Column("audit_id", sa.String(), nullable=False),
        sa.Column("project_id", sa.String(), nullable=True),
        sa.Column("type", sa.String(), nullable=False),
        sa.Column("actor_type", sa.String(), nullable=False),
        sa.Column("actor_email", sa.String(), nullable=True),
        sa.Column("channel", sa.String(), nullable=True),
        sa.Column("details", sa.JSON(), nullable=True),
        _ts("occurred_at", nullable=False),
        sa.Column("body", sa.LargeBinary(), nullable=True),
        _ts("prepared_at"),
        sa.UniqueConstraint("audit_id", name="uq_case_events_audit_id"),
    )
    op.create_index("ix_case_events_id", "case_events", ["id"], unique=True)
    op.create_index("ix_case_events_task_id", "case_events", ["task_id"])
    op.create_index("ix_case_events_project_id", "case_events", ["project_id"])
    op.create_index("ix_case_events_prepared_at", "case_events", ["prepared_at"])
    op.create_index("ix_case_events_project_seq", "case_events", ["project_id", "seq"])

    op.create_table(
        "webhook_subscriptions",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("project_id", sa.String(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("url", sa.String(), nullable=False),
        sa.Column("description", sa.String(), nullable=True),
        sa.Column("event_types", sa.JSON(), nullable=True),
        sa.Column("secret_encrypted", sa.String(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by_user_id", sa.String(), nullable=True),
        _ts("created_at", nullable=False),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
        _ts("failing_since"),
        _ts("alerted_at"),
        _ts("last_success_at"),
        _ts("last_failure_at"),
        sa.Column("last_error", sa.String(), nullable=True),
    )
    op.create_index("ix_webhook_subscriptions_project_id", "webhook_subscriptions", ["project_id"])

    with op.batch_alter_table("webhook_deliveries", schema=None) as batch_op:
        batch_op.add_column(sa.Column("subscription_id", sa.String(), nullable=True))
        batch_op.add_column(sa.Column("event_id", sa.String(), nullable=True))
        batch_op.create_index("ix_webhook_deliveries_subscription_id", ["subscription_id"])


def downgrade() -> None:
    with op.batch_alter_table("webhook_deliveries", schema=None) as batch_op:
        batch_op.drop_index("ix_webhook_deliveries_subscription_id")
        batch_op.drop_column("event_id")
        batch_op.drop_column("subscription_id")
    op.drop_index("ix_webhook_subscriptions_project_id", table_name="webhook_subscriptions")
    op.drop_table("webhook_subscriptions")
    for name in (
        "ix_case_events_project_seq",
        "ix_case_events_prepared_at",
        "ix_case_events_project_id",
        "ix_case_events_task_id",
        "ix_case_events_id",
    ):
        op.drop_index(name, table_name="case_events")
    op.drop_table("case_events")
