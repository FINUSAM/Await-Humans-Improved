"""Request-scoped identity of an agent-key caller (set by the auth middleware)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AgentContext:
    key_id: str
    project_id: str
    name: str
