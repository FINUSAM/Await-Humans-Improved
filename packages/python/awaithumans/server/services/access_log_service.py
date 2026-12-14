"""Access log — append-only record of access-control changes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.db.models import AccessLogEntry, AgentKey, User


@dataclass(frozen=True)
class Actor:
    """Who is making an access-control change.

    `kind` is 'user' (dashboard session), 'admin_token' (legacy
    automation token) or 'cli' (operator shell)."""

    kind: str
    user_id: str | None = None


def record(
    session: AsyncSession,
    *,
    actor: Actor,
    action: str,
    project_id: str | None = None,
    target_user_id: str | None = None,
    target_agent_key_id: str | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> None:
    """Stage an entry in the caller's transaction (does not commit), so the
    log row and the change it describes land together or not at all."""
    session.add(
        AccessLogEntry(
            project_id=project_id,
            action=action,
            actor_kind=actor.kind,
            actor_user_id=actor.user_id,
            target_user_id=target_user_id,
            target_agent_key_id=target_agent_key_id,
            before=before,
            after=after,
        )
    )


async def list_entries(
    session: AsyncSession, *, project_id: str, limit: int, offset: int = 0
) -> list[AccessLogEntry]:
    result = await session.execute(
        select(AccessLogEntry)
        .where(AccessLogEntry.project_id == project_id)
        .order_by(AccessLogEntry.created_at.desc())  # type: ignore[union-attr]
        .limit(limit)
        .offset(offset)
    )
    return list(result.scalars().all())


async def labels_for(session: AsyncSession, entries: list[AccessLogEntry]) -> dict[str, str]:
    """Human labels for the users and agent keys the entries mention, keyed
    by id, so the log reads as names rather than hex ids. Ids that no
    longer resolve (deleted users) are simply absent."""
    user_ids = {
        uid for e in entries for uid in (e.actor_user_id, e.target_user_id) if uid is not None
    }
    key_ids = {e.target_agent_key_id for e in entries if e.target_agent_key_id is not None}
    labels: dict[str, str] = {}
    if user_ids:
        users = await session.execute(
            select(User).where(User.id.in_(user_ids))  # type: ignore[attr-defined]
        )
        for u in users.scalars().all():
            labels[u.id] = u.display_name or u.email or u.slack_user_id or u.id
    if key_ids:
        keys = await session.execute(
            select(AgentKey).where(AgentKey.id.in_(key_ids))  # type: ignore[attr-defined]
        )
        for k in keys.scalars().all():
            labels[k.id] = k.name
    return labels
