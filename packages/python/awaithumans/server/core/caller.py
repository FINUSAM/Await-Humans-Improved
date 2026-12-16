"""Who is calling — resolved once per request from the auth middleware's output.

Four kinds of caller reach authorised routes:

- `admin_token` — the legacy ADMIN_API_TOKEN skeleton key (automation,
  ops scripts). Unscoped. Agents should move to project agent keys.
- `agent` — a project agent key. Scoped to one project and, for reads,
  to the cases the key created itself.
- `user` — a dashboard session. Re-read from the DB on every request so
  deactivation and platform-flag changes apply immediately, instead of
  trusting what was signed into the cookie at login.
- `embed` — a short-lived embed JWT scoped to one task (handled by the
  routes that support it; never reaches the checks in task_auth).
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.core.agent_context import AgentContext
from awaithumans.server.core.auth import SessionClaims
from awaithumans.server.db.models import User
from awaithumans.server.services.access_log_service import Actor


@dataclass(frozen=True)
class Caller:
    kind: str  # "admin_token" | "agent" | "user"
    user_id: str | None = None
    is_platform_admin: bool = False
    is_platform_auditor: bool = False
    agent_key_id: str | None = None
    agent_project_id: str | None = None

    @property
    def actor(self) -> Actor:
        """How this caller is recorded in the access log."""
        return Actor(kind=self.kind, user_id=self.user_id)


async def resolve_caller(request: Request, session: AsyncSession) -> Caller:
    cached = getattr(request.state, "caller", None)
    if isinstance(cached, Caller):
        return cached
    caller = await _resolve(request, session)
    request.state.caller = caller
    return caller


async def _resolve(request: Request, session: AsyncSession) -> Caller:
    if getattr(request.state, "auth_admin_token", False):
        return Caller(kind="admin_token")
    agent = getattr(request.state, "agent_ctx", None)
    if isinstance(agent, AgentContext):
        return Caller(kind="agent", agent_key_id=agent.key_id, agent_project_id=agent.project_id)
    claims = getattr(request.state, "auth_claims", None)
    if isinstance(claims, SessionClaims):
        user = await session.get(User, claims.user_id)
        if user is None or not user.active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Your account is no longer active.",
            )
        return Caller(
            kind="user",
            user_id=user.id,
            is_platform_admin=user.is_operator,
            is_platform_auditor=user.is_platform_auditor,
        )
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
