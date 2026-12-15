"""The approval-chain cast on top of the project world.

bob    — analyst (reviewer preset), decides first
lena   — lead (role "lead")
lars   — lead (role "lead")
alice  — fraud project admin (no role label; can reassign)
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from dataclasses import dataclass

import pytest

from awaithumans.server.core.permissions import Preset
from tests.support.project_world import World, _create_task, _create_user, _login
from tests.support.projects import grant

ASSIGN_BOB = {"assign_to": {"email": "bob@example.com"}}
ACTION = {"type": "block_account", "account_id": "A-1", "amount": 1250}
ONE_LEAD = [{"name": "Lead sign-off", "required": 1, "role": "lead"}]


@dataclass
class Chain:
    world: World
    lena_id: str
    lars_id: str


@pytest.fixture
def chain(world: World, monkeypatch: pytest.MonkeyPatch) -> Iterator[Chain]:
    # These tests sign in as several people many times; give the login
    # route its own limiter so the shared one's state can't trip them.
    from awaithumans.server.core.rate_limit import RateLimiter
    from awaithumans.server.routes import auth as auth_routes

    monkeypatch.setattr(auth_routes, "LOGIN_PER_IP", RateLimiter(limit=1000, window_seconds=300))
    monkeypatch.setattr(auth_routes, "LOGIN_PER_EMAIL", RateLimiter(limit=1000, window_seconds=300))
    lena = _create_user("lena@example.com")
    lars = _create_user("lars@example.com")
    grant(lena.id, Preset.LEAD, project="fraud", role="lead")
    grant(lars.id, Preset.LEAD, project="fraud", role="lead")
    yield Chain(world=world, lena_id=lena.id, lars_id=lars.id)


def _fingerprint(action: object, response: object) -> str:
    canonical = json.dumps(
        {"action": action, "response": response},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _new_case(c: Chain, key: str, approvals: object = ONE_LEAD, **extra: object) -> str:
    return _create_task(
        c.world.client,
        c.world.fraud_key,
        key,
        approvals=approvals,
        action=ACTION,
        **ASSIGN_BOB,
        **extra,
    )


def _decide(c: Chain, task_id: str, who: str, response: object | None = None) -> int:
    _login(c.world.client, who)
    body = {"response": response or {"block": True}}
    return c.world.client.post(f"/api/tasks/{task_id}/complete", json=body).status_code


def _review(c: Chain, task_id: str, who: str, verdict: str, comment: str | None = None):  # type: ignore[no-untyped-def]
    _login(c.world.client, who)
    return c.world.client.post(
        f"/api/tasks/{task_id}/review", json={"verdict": verdict, "comment": comment}
    )


def _task(c: Chain, task_id: str) -> dict[str, object]:
    _login(c.world.client, "alice@example.com")
    resp = c.world.client.get(f"/api/tasks/{task_id}")
    assert resp.status_code == 200, resp.text
    return dict(resp.json())


def _approvals(c: Chain, task_id: str) -> list[dict[str, object]]:
    _login(c.world.client, "alice@example.com")
    return list(c.world.client.get(f"/api/tasks/{task_id}/approvals").json())


def _pending_reviewer(c: Chain, task_id: str) -> str:
    rows = [r for r in _approvals(c, task_id) if r["verdict"] == "pending"]
    assert len(rows) == 1
    return {c.lena_id: "lena@example.com", c.lars_id: "lars@example.com"}[str(rows[0]["user_id"])]
