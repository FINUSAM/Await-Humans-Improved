"""Project, membership, agent-key and access-log API schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_serializer

from awaithumans.server.core.permissions import Permission, Preset
from awaithumans.server.schemas._datetime import utc_iso
from awaithumans.utils.constants import (
    AGENT_KEY_MAX_NAME_LENGTH,
    DEFAULT_MAX_SEND_BACKS,
    MAX_APPROVERS_PER_CASE,
    MAX_SEND_BACKS_LIMIT,
    PROJECT_NAME_MAX_LENGTH,
    PROJECT_SLUG_MAX_LENGTH,
)


class _Timestamps(BaseModel):
    @field_serializer("*", when_used="json")
    def _utc(self, value: Any) -> Any:
        return utc_iso(value) if isinstance(value, datetime) else value


# ─── Projects ────────────────────────────────────────────────────────


class ProjectAccess(BaseModel):
    """A project as seen by one caller, with their permissions there."""

    id: str
    slug: str
    name: str
    permissions: list[Permission]


class ProjectResponse(_Timestamps):
    model_config = ConfigDict(from_attributes=True)

    id: str
    slug: str
    name: str
    description: str | None = None
    created_at: datetime
    archived_at: datetime | None = None
    # Approval policy: a floor on people per case (None → none) and how
    # many send-backs before a rejection closes the case.
    min_approvers: int | None = None
    max_send_backs: int = DEFAULT_MAX_SEND_BACKS
    reminder_at_percent: int | None = None
    escalate_at_percent: int | None = None
    escalation_role: str | None = None
    my_permissions: list[Permission] = Field(default_factory=list)


class CreateProjectRequest(BaseModel):
    slug: str = Field(min_length=1, max_length=PROJECT_SLUG_MAX_LENGTH)
    name: str = Field(min_length=1, max_length=PROJECT_NAME_MAX_LENGTH)
    description: str | None = None
    # Optional first project admin (gets every permission). Without one,
    # only a platform admin can add members until someone is appointed.
    admin_user_id: str | None = None


class UpdateProjectRequest(BaseModel):
    name: str | None = Field(default=None, max_length=PROJECT_NAME_MAX_LENGTH)
    description: str | None = None
    archived: bool | None = None
    # 0 or 1 clears the floor (every case already has one decider).
    min_approvers: int | None = Field(default=None, ge=0, le=MAX_APPROVERS_PER_CASE)
    max_send_backs: int | None = Field(default=None, ge=0, le=MAX_SEND_BACKS_LIMIT)
    # 0 turns reminders / escalation off; "" clears the escalation role.
    reminder_at_percent: int | None = Field(default=None, ge=0, le=99)
    escalate_at_percent: int | None = Field(default=None, ge=0, le=99)
    escalation_role: str | None = Field(default=None, max_length=80)

    def changes_policy(self) -> bool:
        return any(
            v is not None
            for v in (
                self.min_approvers,
                self.max_send_backs,
                self.reminder_at_percent,
                self.escalate_at_percent,
                self.escalation_role,
            )
        )


# ─── Members ─────────────────────────────────────────────────────────


class SetMemberRequest(BaseModel):
    """Exactly one of `permissions` / `preset` must be given."""

    permissions: list[Permission] | None = None
    preset: Preset | None = None
    role: str | None = None
    access_level: str | None = None
    pool: str | None = None


class MemberResponse(BaseModel):
    user_id: str
    email: str | None
    display_name: str | None
    active: bool
    permissions: list[Permission]
    role: str | None
    access_level: str | None
    pool: str | None


class MemberCandidate(BaseModel):
    """Minimal directory info so member managers can pick people to add."""

    user_id: str
    email: str | None
    display_name: str | None


class PermissionCatalog(BaseModel):
    permissions: list[Permission]
    presets: dict[Preset, list[Permission]]


# ─── Agent keys ──────────────────────────────────────────────────────


class CreateAgentKeyRequest(BaseModel):
    name: str = Field(min_length=1, max_length=AGENT_KEY_MAX_NAME_LENGTH)


class AgentKeyResponse(_Timestamps):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    key_prefix: str
    created_at: datetime
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None


class CreatedAgentKeyResponse(AgentKeyResponse):
    """Returned once at creation — `key` is never shown again."""

    key: str


# ─── Access log ──────────────────────────────────────────────────────


class AccessLogEntryResponse(_Timestamps):
    model_config = ConfigDict(from_attributes=True)

    id: str
    action: str
    actor_kind: str
    actor_user_id: str | None
    target_user_id: str | None
    target_agent_key_id: str | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    created_at: datetime
    # Display names resolved at read time (None if the user/key is gone).
    actor_label: str | None = None
    target_label: str | None = None
