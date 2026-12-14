"""Task router — resolve `assign_to` dict to an eligible project member.

Covers the paths:
  1. explicit email (must be an eligible member of the project)
  2. role/access_level/pool filter on the membership → least-recently-assigned
  3. no match (filters match nothing)
  4. null / unroutable assign_to
  5. eligibility: other-project members and members without decide_cases
     are never routed a task

Plus fairness: calling the router twice with the same filter should
pick a different user each time, so `last_assigned_at` is actually
doing work.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.core.permissions import Permission, Preset
from awaithumans.server.db.models import User
from awaithumans.server.services import project_service
from awaithumans.server.services.exceptions import AssigneeNotFoundError
from awaithumans.server.services.task_router import (
    RoutingResult,
    resolve_assign_to,
)
from awaithumans.server.services.user_service import create_user, get_user
from tests.support.projects import grant_async, make_project_async


@pytest_asyncio.fixture
async def pid(session: AsyncSession) -> str:
    return (await project_service.ensure_default_project(session)).id


async def _member(
    session: AsyncSession,
    *,
    role: str | None = None,
    access_level: str | None = None,
    pool: str | None = None,
    perms: Iterable[Permission] | Preset = Preset.REVIEWER,
    project: str = "default",
    **user_fields: Any,
) -> User:
    """Create a directory user and make them a member of `project`.
    Routing labels live on the membership, not the user row."""
    user = await create_user(session, **user_fields)
    await grant_async(
        session, user.id, perms, project=project, role=role, access_level=access_level, pool=pool
    )
    return user


async def get_user_by_email(session: AsyncSession, email: str) -> User:
    from awaithumans.server.services.task_router_eligibility import get_by_email

    user = await get_by_email(session, email)
    assert user is not None
    return user


# ─── Null / unroutable inputs ─────────────────────────────────────────


@pytest.mark.asyncio
async def test_null_assign_to_returns_empty(session: AsyncSession, pid: str) -> None:
    result = await resolve_assign_to(session, None, pid)
    assert result == RoutingResult(user_id=None, email=None)


@pytest.mark.asyncio
async def test_empty_dict_returns_empty(session: AsyncSession, pid: str) -> None:
    result = await resolve_assign_to(session, {}, pid)
    assert result == RoutingResult(user_id=None, email=None)


@pytest.mark.asyncio
async def test_marketplace_stub_returns_empty(session: AsyncSession, pid: str) -> None:
    """Marketplace is reserved for post-launch; router must not pretend
    to route to it."""
    result = await resolve_assign_to(session, {"marketplace": "global"}, pid)
    assert result.user_id is None
    assert result.email is None


# ─── Explicit email ──────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_explicit_email_known_member(session: AsyncSession, pid: str) -> None:
    u = await _member(session, email="alice@example.com", role="reviewer")
    result = await resolve_assign_to(session, {"email": "alice@example.com"}, pid)
    assert result.user_id == u.id
    assert result.email == "alice@example.com"


@pytest.mark.asyncio
async def test_explicit_email_unknown_user_raises(session: AsyncSession, pid: str) -> None:
    """An address that isn't in the directory can't be routed a task —
    nobody could ever complete it. (The old literal-email fallback is
    gone.)"""
    with pytest.raises(AssigneeNotFoundError):
        await resolve_assign_to(session, {"email": "stranger@example.com"}, pid)


@pytest.mark.asyncio
async def test_explicit_email_non_member_raises(session: AsyncSession, pid: str) -> None:
    """A directory user who isn't in the project is not eligible."""
    await create_user(session, email="outsider@example.com")
    with pytest.raises(AssigneeNotFoundError):
        await resolve_assign_to(session, {"email": "outsider@example.com"}, pid)


# ─── Eligibility: project isolation + decide_cases ───────────────────


@pytest.mark.asyncio
async def test_member_of_other_project_not_eligible(session: AsyncSession, pid: str) -> None:
    """Cross-project isolation: a reviewer in `payments` is never routed
    a `default` task, by email or by role."""
    await make_project_async(session, "payments")
    await _member(session, email="pay@x.com", role="kyc", project="payments")

    with pytest.raises(AssigneeNotFoundError):
        await resolve_assign_to(session, {"email": "pay@x.com"}, pid)
    result = await resolve_assign_to(session, {"role": "kyc"}, pid)
    assert result.user_id is None


@pytest.mark.asyncio
async def test_member_without_decide_not_eligible(session: AsyncSession, pid: str) -> None:
    """View-only members can watch the queue but can't be routed work."""
    await _member(session, email="viewer@x.com", role="kyc", perms=Preset.VIEWER)

    with pytest.raises(AssigneeNotFoundError):
        await resolve_assign_to(session, {"email": "viewer@x.com"}, pid)
    result = await resolve_assign_to(session, {"role": "kyc"}, pid)
    assert result.user_id is None


@pytest.mark.asyncio
async def test_role_label_read_from_membership_not_user(session: AsyncSession, pid: str) -> None:
    """The global `User.role` is ignored for routing; the project
    membership's label is what counts."""
    await _member(session, email="legacy@x.com", role=None)  # member, no label
    legacy = await get_user_by_email(session, "legacy@x.com")
    legacy.role = "kyc"  # global label only
    session.add(legacy)
    await session.commit()

    result = await resolve_assign_to(session, {"role": "kyc"}, pid)
    assert result.user_id is None


# ─── Role-based routing (Option C) ───────────────────────────────────


@pytest.mark.asyncio
async def test_role_filter_picks_active_matching_user(session: AsyncSession, pid: str) -> None:
    # Inactive user should be skipped even if they match the role.
    await _member(session, email="inactive@x.com", role="kyc", active=False)
    picked_user = await _member(session, email="active@x.com", role="kyc")

    result = await resolve_assign_to(session, {"role": "kyc"}, pid)
    assert result.user_id == picked_user.id


@pytest.mark.asyncio
async def test_no_matching_user_returns_empty(session: AsyncSession, pid: str) -> None:
    await _member(session, email="alice@x.com", role="kyc")
    result = await resolve_assign_to(session, {"role": "support"}, pid)
    assert result.user_id is None
    assert result.email is None


@pytest.mark.asyncio
async def test_new_user_wins_on_first_task(session: AsyncSession, pid: str) -> None:
    """A user with NULL last_assigned_at sorts first — their queue is
    empty by definition."""
    # Seasoned user: assigned a while ago.
    old = await _member(session, email="old@x.com", role="kyc")
    old.last_assigned_at = datetime.now(timezone.utc) - timedelta(days=1)
    session.add(old)
    await session.commit()

    # New hire: last_assigned_at is NULL.
    new_hire = await _member(session, email="newbie@x.com", role="kyc")

    result = await resolve_assign_to(session, {"role": "kyc"}, pid)
    assert result.user_id == new_hire.id


@pytest.mark.asyncio
async def test_router_bumps_last_assigned_at(session: AsyncSession, pid: str) -> None:
    """After the router picks a user, their `last_assigned_at` must
    advance so the NEXT call picks somebody else (fairness)."""
    a = await _member(session, email="a@x.com", role="kyc")
    b = await _member(session, email="b@x.com", role="kyc")

    # First call should pick one of them (deterministic: oldest
    # created_at wins on NULLS-FIRST + created_at tiebreak).
    first = await resolve_assign_to(session, {"role": "kyc"}, pid)
    await session.commit()
    assert first.user_id in {a.id, b.id}

    # Second call: the other user should be picked.
    second = await resolve_assign_to(session, {"role": "kyc"}, pid)
    await session.commit()
    assert second.user_id in {a.id, b.id}
    assert second.user_id != first.user_id


@pytest.mark.asyncio
async def test_access_level_and_pool_filters_compose(session: AsyncSession, pid: str) -> None:
    await _member(session, email="j@x.com", role="kyc", access_level="junior", pool="ops")
    senior_match = await _member(
        session, email="s@x.com", role="kyc", access_level="senior", pool="ops"
    )
    # Correct role + access_level + wrong pool — excluded.
    await _member(session, email="s2@x.com", role="kyc", access_level="senior", pool="fraud")

    result = await resolve_assign_to(
        session, {"role": "kyc", "access_level": "senior", "pool": "ops"}, pid
    )
    assert result.user_id == senior_match.id


@pytest.mark.asyncio
async def test_slack_only_user_is_routable(session: AsyncSession, pid: str) -> None:
    """The router works with users that have no email — the channels
    layer uses the returned slack identifiers instead."""
    slack_user = await _member(
        session,
        slack_team_id="T01",
        slack_user_id="U01",
        role="kyc",
        display_name="Slack-only",
    )

    result = await resolve_assign_to(session, {"role": "kyc"}, pid)
    assert result.user_id == slack_user.id
    assert result.email is None
    assert result.slack_team_id == "T01"
    assert result.slack_user_id == "U01"


@pytest.mark.asyncio
async def test_inactive_user_never_picked(session: AsyncSession, pid: str) -> None:
    """Only matching user is inactive → empty result, not the inactive
    row masquerading as available."""
    u = await _member(session, email="out@x.com", role="kyc")
    u.active = False
    session.add(u)
    await session.commit()

    result = await resolve_assign_to(session, {"role": "kyc"}, pid)
    assert result.user_id is None


@pytest.mark.asyncio
async def test_router_persists_bump_on_commit(session: AsyncSession, pid: str) -> None:
    """The router stages the `last_assigned_at` bump via session.add;
    caller's commit is what makes it durable."""
    picked = await _member(session, email="a@x.com", role="kyc")
    assert picked.last_assigned_at is None

    await resolve_assign_to(session, {"role": "kyc"}, pid)
    await session.commit()

    fresh = await get_user(session, picked.id)
    assert fresh is not None
    assert fresh.last_assigned_at is not None
