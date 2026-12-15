"""Approval-chain API schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_serializer

from awaithumans.server.schemas._datetime import utc_iso
from awaithumans.utils.constants import MAX_APPROVAL_COMMENT_LENGTH


class ReviewRequest(BaseModel):
    """Approve the analyst's decision, or send it back (comment required)."""

    verdict: Literal["approve", "send_back"]
    comment: str | None = Field(default=None, max_length=MAX_APPROVAL_COMMENT_LENGTH)


class ReassignApprovalRequest(BaseModel):
    user_id: str


class ApprovalResponse(BaseModel):
    """One person's part in a case's chain."""

    id: str
    round: int
    stage: int
    stage_name: str
    user_id: str | None
    user_label: str | None
    verdict: str
    comment: str | None
    proposed_response: dict[str, Any] | None
    decision_fingerprint: str | None
    created_at: datetime
    decided_at: datetime | None

    @field_serializer("created_at", "decided_at")
    def _ser_dt(self, dt: datetime | None) -> str | None:
        return utc_iso(dt)
