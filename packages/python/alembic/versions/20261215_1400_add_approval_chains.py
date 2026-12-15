"""Approval chains: review stages after the analyst's decision.

- ``task_approvals`` — one row per person's part in a case's chain.
- ``tasks``: ``approval_chain``, ``approval_stage``, ``approval_round``,
  ``proposed_response``, ``action``, ``action_fingerprint``.
- ``projects``: ``min_approvers`` (floor, nullable) and
  ``max_send_backs`` (default 2).

Existing cases have no chain, so they behave exactly as before.

Revision ID: 8a3e5c7d9f21
Revises: 6d2f0a9c1b7e
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "8a3e5c7d9f21"
down_revision: str | None = "6d2f0a9c1b7e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "task_approvals",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("task_id", sa.String(), sa.ForeignKey("tasks.id"), nullable=False),
        sa.Column("round", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("stage", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("user_id", sa.String(), nullable=True),
        sa.Column("verdict", sa.String(length=20), nullable=False),
        sa.Column("comment", sa.String(), nullable=True),
        sa.Column("proposed_response", sa.JSON(), nullable=True),
        sa.Column("decision_fingerprint", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_task_approvals_task_id", "task_approvals", ["task_id"])
    op.create_index("ix_task_approvals_user_id", "task_approvals", ["user_id"])
    op.create_index("ix_task_approvals_verdict", "task_approvals", ["verdict"])

    with op.batch_alter_table("tasks", schema=None) as batch_op:
        batch_op.add_column(sa.Column("approval_chain", sa.JSON(), nullable=True))
        batch_op.add_column(
            sa.Column("approval_stage", sa.Integer(), nullable=False, server_default="0")
        )
        batch_op.add_column(
            sa.Column("approval_round", sa.Integer(), nullable=False, server_default="0")
        )
        batch_op.add_column(sa.Column("proposed_response", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("action", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("action_fingerprint", sa.String(length=64), nullable=True))

    with op.batch_alter_table("projects", schema=None) as batch_op:
        batch_op.add_column(sa.Column("min_approvers", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("max_send_backs", sa.Integer(), nullable=False, server_default="2")
        )


def downgrade() -> None:
    with op.batch_alter_table("projects", schema=None) as batch_op:
        batch_op.drop_column("max_send_backs")
        batch_op.drop_column("min_approvers")
    with op.batch_alter_table("tasks", schema=None) as batch_op:
        batch_op.drop_column("action_fingerprint")
        batch_op.drop_column("action")
        batch_op.drop_column("proposed_response")
        batch_op.drop_column("approval_round")
        batch_op.drop_column("approval_stage")
        batch_op.drop_column("approval_chain")
    op.drop_index("ix_task_approvals_verdict", table_name="task_approvals")
    op.drop_index("ix_task_approvals_user_id", table_name="task_approvals")
    op.drop_index("ix_task_approvals_task_id", table_name="task_approvals")
    op.drop_table("task_approvals")
