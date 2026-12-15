"""One person's part in a case's approval chain.

Stage 0 is the analyst's decision (verdict `submitted`, with the
decision they proposed). Stages 1..n are review slots: created
`pending` for a specific person when the case reaches that stage, then
`approved` or `sent_back`. A send-back at the limit is `rejected` and
closes the case. Slots left open when a round ends are `superseded`.

Every decided row records `decision_fingerprint` — the hash of the
exact action and proposed decision that person saw — so the agent can
check that what it is about to execute is what every approver approved.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlmodel import JSON, Column, Field, SQLModel

from awaithumans.server.db.models.base import new_id, tz_timestamp_column, utc_now


class TaskApproval(SQLModel, table=True):
    __tablename__ = "task_approvals"

    id: str = Field(default_factory=new_id, primary_key=True)
    task_id: str = Field(foreign_key="tasks.id", index=True)
    round: int = Field(default=0)
    stage: int = Field(default=0)
    user_id: str | None = Field(default=None, index=True)
    verdict: str = Field(default="pending", max_length=20, index=True)
    comment: str | None = Field(default=None)
    # Stage 0 only: the decision the analyst proposed in this round.
    proposed_response: dict[str, Any] | None = Field(sa_column=Column(JSON), default=None)
    decision_fingerprint: str | None = Field(default=None, max_length=64)
    created_at: datetime = Field(default_factory=utc_now, sa_column=tz_timestamp_column())
    decided_at: datetime | None = Field(default=None, sa_column=tz_timestamp_column(nullable=True))
