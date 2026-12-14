"""Task router — explicit user_id and candidate-email-list targets.

Both shapes are what the SDKs send for `UserAssignment(user_id=...)`
and `assign_to=["a@x", "b@x"]`. Targets must be eligible members of
the task's project (active, member, decide_cases); otherwise the create
fails loudly rather than leaving a task nobody may complete.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.core.permissions import Preset
from awaithumans.server.db.models import User
from awaithumans.server.services import project_service
from awaithumans.server.services.exceptions import AssigneeNotFoundError
from awaithumans.server.services.task_router import resolve_assign_to
from awaithumans.server.services.user_service import create_user
from tests.support.projects import grant_async, make_project_async


@pytest_asyncio.fixture
async def pid(session: AsyncSession) -> str:
    return (await project_service.ensure_default_project(session)).id


async def _member(session: AsyncSession, **user_fields: Any) -> User:
    user = await create_user(session, **user_fields)
    await grant_async(session, user.id, Preset.REVIEWER)
    return user


# ─── Explicit user_id ────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_user_id_routes_to_that_user(session: AsyncSession, pid: str) -> None:
    u = await _member(session, email="alice@example.com")
    result = await resolve_assign_to(session, {"user_id": u.id}, pid)
    assert result.user_id == u.id
    assert result.email == "alice@example.com"


@pytest.mark.asyncio
async def test_user_id_slack_only_user(session: AsyncSession, pid: str) -> None:
    u = await _member(session, slack_team_id="T1", slack_user_id="U1")
    result = await resolve_assign_to(session, {"user_id": u.id}, pid)
    assert result.user_id == u.id
    assert result.email is None
    assert result.slack_user_id == "U1"


@pytest.mark.asyncio
async def test_unknown_user_id_fails_loudly(session: AsyncSession, pid: str) -> None:
    with pytest.raises(AssigneeNotFoundError):
        await resolve_assign_to(session, {"user_id": "does-not-exist"}, pid)


@pytest.mark.asyncio
async def test_inactive_user_id_fails_loudly(session: AsyncSession, pid: str) -> None:
    u = await _member(session, email="gone@example.com", active=False)
    with pytest.raises(AssigneeNotFoundError):
        await resolve_assign_to(session, {"user_id": u.id}, pid)


@pytest.mark.asyncio
async def test_non_member_user_id_fails_loudly(session: AsyncSession, pid: str) -> None:
    u = await create_user(session, email="outsider@example.com")
    with pytest.raises(AssigneeNotFoundError):
        await resolve_assign_to(session, {"user_id": u.id}, pid)


@pytest.mark.asyncio
async def test_other_project_member_user_id_fails_loudly(session: AsyncSession, pid: str) -> None:
    await make_project_async(session, "payments")
    u = await create_user(session, email="pay@example.com")
    await grant_async(session, u.id, Preset.REVIEWER, project="payments")
    with pytest.raises(AssigneeNotFoundError):
        await resolve_assign_to(session, {"user_id": u.id}, pid)


# ─── Candidate email list ────────────────────────────────────────────


@pytest.mark.asyncio
async def test_email_list_picks_least_recently_assigned(session: AsyncSession, pid: str) -> None:
    now = datetime.now(timezone.utc)
    busy = await _member(session, email="busy@x.com")
    idle = await _member(session, email="idle@x.com")
    busy.last_assigned_at = now
    idle.last_assigned_at = now - timedelta(hours=1)
    await session.commit()

    result = await resolve_assign_to(session, {"emails": ["busy@x.com", "idle@x.com"]}, pid)
    assert result.user_id == idle.id


@pytest.mark.asyncio
async def test_email_list_rotates(session: AsyncSession, pid: str) -> None:
    a = await _member(session, email="a@x.com")
    b = await _member(session, email="b@x.com")

    first = await resolve_assign_to(session, {"emails": ["a@x.com", "b@x.com"]}, pid)
    await session.commit()
    second = await resolve_assign_to(session, {"emails": ["a@x.com", "b@x.com"]}, pid)

    assert {first.user_id, second.user_id} == {a.id, b.id}


@pytest.mark.asyncio
async def test_email_list_never_picks_outside_the_list(session: AsyncSession, pid: str) -> None:
    await _member(session, email="outsider@x.com")
    listed = await _member(session, email="listed@x.com")
    result = await resolve_assign_to(session, {"emails": ["listed@x.com"]}, pid)
    assert result.user_id == listed.id


@pytest.mark.asyncio
async def test_email_list_skips_inactive(session: AsyncSession, pid: str) -> None:
    await _member(session, email="inactive@x.com", active=False)
    active = await _member(session, email="active@x.com")
    result = await resolve_assign_to(session, {"emails": ["inactive@x.com", "active@x.com"]}, pid)
    assert result.user_id == active.id


@pytest.mark.asyncio
async def test_email_list_skips_non_members(session: AsyncSession, pid: str) -> None:
    await create_user(session, email="nonmember@x.com")
    member = await _member(session, email="member@x.com")
    result = await resolve_assign_to(session, {"emails": ["nonmember@x.com", "member@x.com"]}, pid)
    assert result.user_id == member.id


@pytest.mark.asyncio
async def test_email_list_with_no_eligible_address_fails_loudly(
    session: AsyncSession, pid: str
) -> None:
    """Previously unknown addresses routed literally to the first one.
    Now nobody eligible → 422, so the agent learns immediately."""
    with pytest.raises(AssigneeNotFoundError):
        await resolve_assign_to(session, {"emails": ["new1@x.com", "new2@x.com"]}, pid)
