"""Out-of-office API schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, field_serializer

from awaithumans.server.schemas._datetime import utc_iso


class SetAwayRequest(BaseModel):
    away_until: datetime
    delegate_user_id: str | None = None


class AwayResponse(BaseModel):
    away_until: datetime | None = None
    delegate_user_id: str | None = None
    delegate_label: str | None = None
    # Cases handed to the delegate by this change.
    handed_over: int = 0

    @field_serializer("away_until")
    def _ser_dt(self, dt: datetime | None) -> str | None:
        return utc_iso(dt)
