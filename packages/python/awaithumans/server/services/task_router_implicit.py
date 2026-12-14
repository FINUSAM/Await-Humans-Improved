"""Implicit assignee — infer who owns a task from a single `notify=` target.

Split out of `task_router.py`; re-exported there for existing imports.
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.db.models import User
from awaithumans.server.services.task_router_eligibility import (
    RoutingResult,
    get_by_email,
    is_eligible,
    result_from_user,
)

logger = logging.getLogger("awaithumans.server.services.task_router")


async def derive_implicit_assignee(
    session: AsyncSession,
    notify: list[str] | None,
    project_id: str,
) -> RoutingResult:
    """Infer an assignee when the developer used `notify=` to point at
    a single specific person but didn't pass `assign_to=`.

    `notify=["slack:@alice"]` means "send a DM to alice." The
    developer's mental model is *also* "alice is responsible for
    this task." Without inference, the dashboard's "Assigned to"
    column is empty and the Slack auth check rejects alice's
    submission ("not assigned to you"). The fix: derive the
    assignee at task-creation time when:

      - notify has exactly one entry, AND
      - that entry is a Slack channel route, AND
      - the target is a DM (handle, email, or user_id — not a
        channel sigil), AND
      - the target resolves to a real Slack user, AND
      - that user exists in the awaithumans directory and is active, AND
      - they are a member of the task's project holding `decide_cases`.

    Anything else returns an empty `RoutingResult` and the task
    stays unassigned. Notably:

      - Multiple notify entries → ambiguous; don't guess.
      - `slack:#channel` → broadcast; the claim flow is the right
        path.
      - Resolves to a Slack user not in the directory → can't pin
        an assignee_user_id; we still post the DM (the notifier
        has its own resolution layer), but the task stays
        unassigned. Operator can add the user later if they want
        the routing tracked.
    """
    if not notify or len(notify) != 1:
        return RoutingResult(user_id=None, email=None)

    # Lazy import to avoid pulling routing into modules that don't
    # need the channels layer (e.g. CLI).
    from awaithumans.server.channels.routing import parse_route
    from awaithumans.server.channels.slack.client import (
        get_client_for_team,
        get_default_client,
    )
    from awaithumans.server.channels.slack.resolution import resolve_slack_target

    route = parse_route(notify[0])
    if route is None:
        return RoutingResult(user_id=None, email=None)

    # Email path — `notify=["email+id:reviewer@acme.com"]` means
    # "send a review email to that address." If the address is
    # already in the directory we pin them as the assignee at
    # task-create time. If not, the email handoff endpoint
    # claims the task on first click (see `routes/auth.py`).
    if route.channel == "email":
        user = await get_by_email(session, route.target.lower())
        if user is None or not await is_eligible(session, project_id=project_id, user=user):
            return RoutingResult(user_id=None, email=None)
        return result_from_user(user)

    if route.channel != "slack":
        return RoutingResult(user_id=None, email=None)

    # Channel sigils (`#general`, raw `C…`/`G…`) are broadcasts; the
    # claim flow assigns at click time, not creation time.
    target = route.target
    body = target.removeprefix("@") if target.startswith("@") else target
    if target.startswith("#") or (body.startswith(("C", "G")) and body[1:].isalnum()):
        return RoutingResult(user_id=None, email=None)

    # Resolve target → real Slack user_id. May call users.list /
    # users.lookupByEmail under the hood; cached per-team.
    client = (
        await get_client_for_team(session, route.identity)
        if route.identity
        else await get_default_client(session)
    )
    if client is None:
        # No Slack client configured — nothing to derive.
        return RoutingResult(user_id=None, email=None)

    resolved = await resolve_slack_target(
        client=client, target=route.target, team_id=route.identity
    )
    if resolved is None or not resolved.startswith(("U", "W")):
        return RoutingResult(user_id=None, email=None)

    # Look up directory user by slack_user_id. team_id constraint is
    # nice-to-have but not required — a user_id is workspace-unique
    # in practice for self-hosted single-workspace setups, and the
    # multi-workspace case still has the unique constraint on
    # (slack_team_id, slack_user_id) so over-matching is impossible.
    user = await _get_by_slack_user_id(
        session,
        slack_user_id=resolved,
        slack_team_id=route.identity,
    )
    if user is None or not await is_eligible(session, project_id=project_id, user=user):
        logger.info(
            "derive_implicit_assignee: notify=%s resolved to %s but no "
            "eligible project member matches; task stays unassigned.",
            notify[0],
            resolved,
        )
        return RoutingResult(user_id=None, email=None)

    logger.info(
        "derive_implicit_assignee: notify=%s → user_id=%s (%s)",
        notify[0],
        user.id,
        user.email or user.display_name or user.id,
    )
    return result_from_user(user)


async def _get_by_slack_user_id(
    session: AsyncSession,
    *,
    slack_user_id: str,
    slack_team_id: str | None,
) -> User | None:
    """Look up a directory user by Slack user_id.

    When `slack_team_id` is provided (multi-workspace OAuth case),
    we filter on both — the unique constraint is on the pair. When
    it's None (static-token / default workspace), we filter only
    on user_id. In static-token mode there's only one workspace by
    construction so the over-match risk is zero."""
    stmt = select(User).where(User.slack_user_id == slack_user_id)
    if slack_team_id:
        stmt = stmt.where(User.slack_team_id == slack_team_id)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()
