"""Test helpers for project membership.

Since step 2, routing and case access require explicit project
membership. Tests that used to rely on "any active user" or "operators
see everything" grant the membership they need with these helpers.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable

from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.core.permissions import PRESETS, Permission, Preset
from awaithumans.server.db.models import Project
from awaithumans.server.services import agent_key_service, membership_service, project_service
from awaithumans.server.services.access_log_service import Actor

TEST_ACTOR = Actor(kind="cli")


def _perms(perms: Iterable[Permission] | Preset) -> frozenset[Permission]:
    return PRESETS[perms] if isinstance(perms, Preset) else frozenset(perms)


async def grant_async(
    session: AsyncSession,
    user_id: str,
    perms: Iterable[Permission] | Preset = Preset.REVIEWER,
    *,
    project: str = "default",
    role: str | None = None,
    access_level: str | None = None,
    pool: str | None = None,
) -> Project:
    """Make `user_id` a member of `project` (slug; "default" auto-creates)."""
    proj = await project_service.get_project(session, project)
    await membership_service.set_member(
        session,
        project=proj,
        user_id=user_id,
        permissions=_perms(perms),
        role=role,
        access_level=access_level,
        pool=pool,
        actor=TEST_ACTOR,
        actor_permissions=None,
    )
    return proj


async def make_project_async(session: AsyncSession, slug: str, name: str | None = None) -> Project:
    return await project_service.create_project(
        session, slug=slug, name=name or slug.title(), description=None, actor=TEST_ACTOR
    )


async def make_agent_key_async(session: AsyncSession, project: str = "default") -> str:
    proj = await project_service.get_project(session, project)
    raw, _ = await agent_key_service.create_agent_key(
        session, project=proj, name="test-agent", actor=TEST_ACTOR
    )
    return raw


def _run_in_fresh_session(coro_factory):  # type: ignore[no-untyped-def]
    from awaithumans.server.db.connection import get_async_session_factory

    async def _go():  # type: ignore[no-untyped-def]
        async with get_async_session_factory()() as session:
            return await coro_factory(session)

    return asyncio.new_event_loop().run_until_complete(_go())


def grant(
    user_id: str,
    perms: Iterable[Permission] | Preset = Preset.REVIEWER,
    *,
    project: str = "default",
    role: str | None = None,
    access_level: str | None = None,
    pool: str | None = None,
) -> None:
    """Sync wrapper for fixtures that run outside an event loop."""
    _run_in_fresh_session(
        lambda s: grant_async(
            s, user_id, perms, project=project, role=role, access_level=access_level, pool=pool
        )
    )


def make_project(slug: str) -> Project:
    return _run_in_fresh_session(lambda s: make_project_async(s, slug))  # type: ignore[no-any-return]


def make_agent_key(project: str = "default") -> str:
    return _run_in_fresh_session(lambda s: make_agent_key_async(s, project))  # type: ignore[no-any-return]
