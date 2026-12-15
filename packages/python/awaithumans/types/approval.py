"""Approval chains — who must sign off after the first decision.

A case is first decided by its assignee (the analyst, "stage 0"). An
approval chain adds review stages after that: each stage needs
`required` distinct people matching the stage's routing labels to
approve the analyst's decision. Nobody acts in two stages of the same
case. A later stage can send the case back to the analyst with a
comment.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class ApprovalStage(BaseModel):
    """One review stage after the analyst's decision.

    The labels match the project membership's routing labels (the same
    `role` / `access_level` / `pool` used by `assign_to`). `emails`
    restricts the stage to specific people. With no labels, any project
    member who can decide cases is eligible.
    """

    name: str | None = Field(default=None, max_length=60, description="Shown to reviewers.")
    # Upper bound (MAX_APPROVALS_PER_STAGE) is enforced by the server.
    required: int = Field(default=1, ge=1)
    role: str | None = None
    access_level: str | None = None
    pool: str | None = None
    emails: list[str] | None = None
