"""Project-scoped agent keys — create, verify, list, revoke."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.db.models import AgentKey, Project
from awaithumans.server.services import access_log_service
from awaithumans.server.services.access_log_service import Actor
from awaithumans.server.services.exceptions import (
    AgentKeyNotFoundError,
    InvalidProjectError,
    ProjectArchivedError,
)
from awaithumans.utils.constants import (
    AGENT_KEY_DISPLAY_PREFIX_LENGTH,
    AGENT_KEY_LAST_USED_TOUCH_SECONDS,
    AGENT_KEY_MAX_NAME_LENGTH,
    AGENT_KEY_PREFIX,
    AGENT_KEY_RAW_BYTES,
)


def _hash(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def looks_like_agent_key(value: str) -> bool:
    return value.startswith(AGENT_KEY_PREFIX)


async def create_agent_key(
    session: AsyncSession, *, project: Project, name: str, actor: Actor
) -> tuple[str, AgentKey]:
    """Create a key. Returns (raw, row); the raw key is never stored."""
    name = name.strip()
    if not name or len(name) > AGENT_KEY_MAX_NAME_LENGTH:
        raise InvalidProjectError(
            f"Agent key name must be 1..{AGENT_KEY_MAX_NAME_LENGTH} characters."
        )
    if project.archived_at is not None:
        raise ProjectArchivedError(project.slug)

    raw = f"{AGENT_KEY_PREFIX}{secrets.token_hex(AGENT_KEY_RAW_BYTES)}"
    row = AgentKey(
        project_id=project.id,
        name=name,
        key_hash=_hash(raw),
        key_prefix=raw[:AGENT_KEY_DISPLAY_PREFIX_LENGTH],
        created_by_user_id=actor.user_id,
    )
    session.add(row)
    await session.flush()
    access_log_service.record(
        session,
        actor=actor,
        action="agent_key_created",
        project_id=project.id,
        target_agent_key_id=row.id,
        after={"name": name, "prefix": row.key_prefix},
    )
    await session.commit()
    await session.refresh(row)
    return raw, row


async def verify_agent_key(session: AsyncSession, raw_key: str) -> AgentKey | None:
    """Return the active key for `raw_key`, or None (unknown or revoked).

    Lookup is by SHA-256 (indexed, unique); the final compare_digest is
    belt-and-braces. `last_used_at` is touched at most once per
    AGENT_KEY_LAST_USED_TOUCH_SECONDS so long-polling agents don't write
    on every request."""
    digest = _hash(raw_key)
    result = await session.execute(select(AgentKey).where(AgentKey.key_hash == digest))
    row = result.scalar_one_or_none()
    if row is None or row.revoked_at is not None:
        return None
    if not hmac.compare_digest(row.key_hash, digest):
        return None

    now = datetime.now(timezone.utc)
    last = row.last_used_at
    if last is not None and last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    if last is None or now - last > timedelta(seconds=AGENT_KEY_LAST_USED_TOUCH_SECONDS):
        row.last_used_at = now
        session.add(row)
        await session.commit()
        await session.refresh(row)
    return row


async def list_agent_keys(
    session: AsyncSession, *, project_id: str, include_revoked: bool = False
) -> list[AgentKey]:
    stmt = select(AgentKey).where(AgentKey.project_id == project_id).order_by(AgentKey.created_at)
    if not include_revoked:
        stmt = stmt.where(AgentKey.revoked_at.is_(None))  # type: ignore[union-attr]
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def revoke_agent_key(
    session: AsyncSession, *, project: Project, key_id: str, actor: Actor
) -> AgentKey:
    """Idempotent. A key from another project is reported as not found."""
    row = await session.get(AgentKey, key_id)
    if row is None or row.project_id != project.id:
        raise AgentKeyNotFoundError(key_id)
    if row.revoked_at is None:
        row.revoked_at = datetime.now(timezone.utc)
        session.add(row)
        access_log_service.record(
            session,
            actor=actor,
            action="agent_key_revoked",
            project_id=project.id,
            target_agent_key_id=row.id,
            before={"name": row.name, "prefix": row.key_prefix},
        )
        await session.commit()
        await session.refresh(row)
    return row
