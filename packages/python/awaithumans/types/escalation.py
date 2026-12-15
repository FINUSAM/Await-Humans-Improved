"""Per-case reminder and escalation settings an agent can send.

Overrides the project's policy for one case. Percentages are of the
time a holder has left when the case reaches them; 0 turns that step
off. `role` names the project role escalations go to (without one, a
project member who can reassign cases).
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class EscalationPolicy(BaseModel):
    remind_at_percent: int | None = Field(default=None, ge=0, le=99)
    escalate_at_percent: int | None = Field(default=None, ge=0, le=99)
    role: str | None = Field(default=None, max_length=80)
