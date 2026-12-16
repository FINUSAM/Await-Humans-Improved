"""Project webhook subscription + decision-record read API schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, field_serializer

from awaithumans.server.schemas._datetime import utc_iso
from awaithumans.utils.constants import WEBHOOK_DESCRIPTION_MAX_LENGTH, WEBHOOK_URL_MAX_LENGTH


class CreateWebhookRequest(BaseModel):
    url: str = Field(min_length=1, max_length=WEBHOOK_URL_MAX_LENGTH)
    description: str | None = Field(default=None, max_length=WEBHOOK_DESCRIPTION_MAX_LENGTH)
    # Empty / omitted = every event type.
    event_types: list[str] | None = None


class WebhookSubscriptionResponse(BaseModel):
    id: str
    url: str
    description: str | None
    event_types: list[str] | None
    active: bool
    created_at: datetime
    # "new" (nothing delivered yet), "healthy" or "failing".
    health: str
    consecutive_failures: int
    failing_since: datetime | None
    last_success_at: datetime | None
    last_failure_at: datetime | None
    last_error: str | None
    # Deliveries that gave up and can be retried.
    failed_deliveries: int

    @field_serializer("created_at", "failing_since", "last_success_at", "last_failure_at")
    def _ser_dt(self, dt: datetime | None) -> str | None:
        return utc_iso(dt)


class CreatedWebhookResponse(BaseModel):
    subscription: WebhookSubscriptionResponse
    # Shown once. Verify `X-Awaithumans-Signature` with it.
    secret: str


class RetryFailedResponse(BaseModel):
    requeued: int


class CaseEventTypesResponse(BaseModel):
    event_types: list[str]


class CaseEventsPage(BaseModel):
    # Each item is the exact event body subscribers received.
    events: list[dict[str, Any]]
    # Pass as `after` to read the next page; null when this page wasn't full.
    next_after: int | None


class DecisionRecordsPage(BaseModel):
    records: list[dict[str, Any]]
    next_offset: int | None
