"""Task router — explicit user_id and candidate-email-list targets.

Both shapes are what the SDKs send for `UserAssignment(user_id=...)`
and `assign_to=["a@x", "b@x"]`. Before this was handled the router
ignored both keys and returned an empty result, so the task was
created unassigned and no reviewer was allowed to complete it.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.services.exceptions import AssigneeNotFoundError
from awaithumans.server.services.task_router import resolve_assign_to
from awaithumans.server.services.user_service import create_user

# ─── Explicit user_id ────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_user_id_routes_to_that_user(session: AsyncSession) -> None:
    u = await create_user(session, email="alice@example.com")
    result = await resolve_assign_to(session, {"user_id": u.id})
    assert result.user_id == u.id
    assert result.email == "alice@example.com"


@pytest.mark.asyncio
async def test_user_id_slack_only_user(session: AsyncSession) -> None:
    u = await create_user(session, slack_team_id="T1", slack_user_id="U1")
    result = await resolve_assign_to(session, {"user_id": u.id})
    assert result.user_id == u.id
    assert result.email is None
    assert result.slack_user_id == "U1"


@pytest.mark.asyncio
async def test_unknown_user_id_fails_loudly(session: AsyncSession) -> None:
    with pytest.raises(AssigneeNotFoundError):
        await resolve_assign_to(session, {"user_id": "does-not-exist"})


@pytest.mark.asyncio
async def test_inactive_user_id_fails_loudly(session: AsyncSession) -> None:
    u = await create_user(session, email="gone@example.com", active=False)
    with pytest.raises(AssigneeNotFoundError):
        await resolve_assign_to(session, {"user_id": u.id})


# ─── Candidate email list ────────────────────────────────────────────


@pytest.mark.asyncio
async def test_email_list_picks_least_recently_assigned(session: AsyncSession) -> None:
    now = datetime.now(timezone.utc)
    busy = await create_user(session, email="busy@x.com")
    idle = await create_user(session, email="idle@x.com")
    busy.last_assigned_at = now
    idle.last_assigned_at = now - timedelta(hours=1)
    await session.commit()

    result = await resolve_assign_to(session, {"emails": ["busy@x.com", "idle@x.com"]})
    assert result.user_id == idle.id


@pytest.mark.asyncio
async def test_email_list_rotates(session: AsyncSession) -> None:
    a = await create_user(session, email="a@x.com")
    b = await create_user(session, email="b@x.com")

    first = await resolve_assign_to(session, {"emails": ["a@x.com", "b@x.com"]})
    await session.commit()
    second = await resolve_assign_to(session, {"emails": ["a@x.com", "b@x.com"]})

    assert {first.user_id, second.user_id} == {a.id, b.id}


@pytest.mark.asyncio
async def test_email_list_never_picks_outside_the_list(session: AsyncSession) -> None:
    await create_user(session, email="outsider@x.com")
    listed = await create_user(session, email="listed@x.com")
    result = await resolve_assign_to(session, {"emails": ["listed@x.com"]})
    assert result.user_id == listed.id


@pytest.mark.asyncio
async def test_email_list_skips_inactive(session: AsyncSession) -> None:
    await create_user(session, email="inactive@x.com", active=False)
    active = await create_user(session, email="active@x.com")
    result = await resolve_assign_to(session, {"emails": ["inactive@x.com", "active@x.com"]})
    assert result.user_id == active.id


@pytest.mark.asyncio
async def test_email_list_unknown_addresses_route_to_first(session: AsyncSession) -> None:
    result = await resolve_assign_to(session, {"emails": ["new1@x.com", "new2@x.com"]})
    assert result.user_id is None
    assert result.email == "new1@x.com"
