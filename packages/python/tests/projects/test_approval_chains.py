"""Approval chains: review stages after the analyst's decision.

Cast (tests/support/project_world plus the people below, all in fraud):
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


# ─── Happy path ──────────────────────────────────────────────────────


def test_analyst_then_lead_completes_with_the_analysts_decision(chain: Chain) -> None:
    task_id = _new_case(chain, "ac-1")
    created = _task(chain, task_id)
    assert created["action"] == ACTION
    assert (
        created["action_fingerprint"]
        == hashlib.sha256(
            json.dumps(ACTION, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
    )

    assert _decide(chain, task_id, "bob@example.com", {"block": True}) == 200
    after = _task(chain, task_id)
    assert after["status"] == "submitted"
    assert after["approval_stage"] == 1
    assert after["response"] is None
    assert after["proposed_response"] == {"block": True}

    lead = _pending_reviewer(chain, task_id)
    resp = _review(chain, task_id, lead, "approve")
    assert resp.status_code == 200, resp.text
    done = resp.json()
    assert done["status"] == "completed"
    assert done["response"] == {"block": True}

    rows = _approvals(chain, task_id)
    assert [r["verdict"] for r in rows] == ["submitted", "approved"]
    expected = _fingerprint(ACTION, {"block": True})
    assert all(r["decision_fingerprint"] == expected for r in rows)


def test_reviewer_sees_the_case_waiting_on_them(chain: Chain) -> None:
    task_id = _new_case(chain, "ac-2")
    _decide(chain, task_id, "bob@example.com")
    lead = _pending_reviewer(chain, task_id)
    _login(chain.world.client, lead)
    ids = [t["id"] for t in chain.world.client.get("/api/tasks").json()]
    assert task_id in ids


def test_two_approvals_in_one_stage(chain: Chain) -> None:
    task_id = _new_case(chain, "ac-3", approvals=[{"required": 2, "role": "lead"}])
    _decide(chain, task_id, "bob@example.com")
    assert _review(chain, task_id, "lena@example.com", "approve").json()["status"] == "submitted"
    # The same person can't approve twice.
    assert _review(chain, task_id, "lena@example.com", "approve").status_code == 403
    assert _review(chain, task_id, "lars@example.com", "approve").json()["status"] == "completed"


def test_two_stages_never_use_the_same_person(chain: Chain) -> None:
    task_id = _new_case(
        chain, "ac-4", approvals=[{"role": "lead"}, {"name": "Second lead", "role": "lead"}]
    )
    _decide(chain, task_id, "bob@example.com")
    first = _pending_reviewer(chain, task_id)
    assert _review(chain, task_id, first, "approve").json()["approval_stage"] == 2
    second = _pending_reviewer(chain, task_id)
    assert second != first
    assert _review(chain, task_id, second, "approve").json()["status"] == "completed"


# ─── Who may act ─────────────────────────────────────────────────────


def test_analyst_cannot_approve_their_own_decision(chain: Chain) -> None:
    task_id = _new_case(chain, "ac-5")
    _decide(chain, task_id, "bob@example.com")
    assert _review(chain, task_id, "bob@example.com", "approve").status_code == 403
    # And can't resubmit while it's with the reviewers.
    assert _decide(chain, task_id, "bob@example.com") == 409


def test_agent_key_cannot_review(chain: Chain) -> None:
    task_id = _new_case(chain, "ac-6")
    _decide(chain, task_id, "bob@example.com")
    chain.world.client.cookies.clear()
    resp = chain.world.client.post(
        f"/api/tasks/{task_id}/review",
        json={"verdict": "approve"},
        headers={"Authorization": f"Bearer {chain.world.fraud_key}"},
    )
    assert resp.status_code == 403


def test_reviewer_without_a_slot_cannot_approve(chain: Chain) -> None:
    task_id = _new_case(chain, "ac-7")
    _decide(chain, task_id, "bob@example.com")
    other = (
        "lars@example.com"
        if _pending_reviewer(chain, task_id) == "lena@example.com"
        else "lena@example.com"
    )
    assert _review(chain, task_id, other, "approve").status_code == 403


# ─── Send back ───────────────────────────────────────────────────────


def test_send_back_needs_a_comment_and_returns_to_the_analyst(chain: Chain) -> None:
    task_id = _new_case(chain, "ac-8")
    _decide(chain, task_id, "bob@example.com", {"block": True})
    lead = _pending_reviewer(chain, task_id)
    assert _review(chain, task_id, lead, "send_back").status_code == 422

    resp = _review(chain, task_id, lead, "send_back", "Check the device history first.")
    body = resp.json()
    assert body["status"] == "assigned"
    assert body["approval_stage"] == 0
    assert body["approval_round"] == 1
    assert body["assigned_to_email"] == "bob@example.com"

    # Bob decides again; the same lead gets it back.
    assert _decide(chain, task_id, "bob@example.com", {"block": False}) == 200
    assert _pending_reviewer(chain, task_id) == lead
    done = _review(chain, task_id, lead, "approve").json()
    assert done["status"] == "completed"
    assert done["response"] == {"block": False}

    verdicts = [(r["round"], r["verdict"]) for r in _approvals(chain, task_id)]
    assert verdicts == [(0, "submitted"), (0, "sent_back"), (1, "submitted"), (1, "approved")]


def test_send_back_at_the_limit_rejects_and_cancels(chain: Chain) -> None:
    _login(chain.world.client, "alice@example.com")
    resp = chain.world.client.patch("/api/projects/fraud", json={"max_send_backs": 1})
    assert resp.status_code == 200, resp.text
    assert resp.json()["max_send_backs"] == 1

    task_id = _new_case(chain, "ac-9")
    _decide(chain, task_id, "bob@example.com")
    lead = _pending_reviewer(chain, task_id)
    assert _review(chain, task_id, lead, "send_back", "Not enough evidence.").status_code == 200
    _decide(chain, task_id, "bob@example.com")
    final = _review(chain, task_id, lead, "send_back", "Still not enough.").json()
    # Cancelled: the agent executes nothing.
    assert final["status"] == "cancelled"
    assert final["response"] is None
    assert _approvals(chain, task_id)[-1]["verdict"] == "rejected"


# ─── Agent and project rules ─────────────────────────────────────────


def test_project_minimum_rejects_chains_below_it(chain: Chain) -> None:
    _login(chain.world.client, "alice@example.com")
    assert (
        chain.world.client.patch("/api/projects/fraud", json={"min_approvers": 2}).status_code
        == 200
    )
    chain.world.client.cookies.clear()
    resp = chain.world.client.post(
        "/api/tasks",
        json={
            "task": "Block account?",
            "payload": {},
            "payload_schema": {"type": "object"},
            "response_schema": {"type": "object"},
            "timeout_seconds": 900,
            "idempotency_key": "ac-10",
        },
        headers={"Authorization": f"Bearer {chain.world.fraud_key}"},
    )
    assert resp.status_code == 422
    assert resp.json()["error"] == "APPROVAL_CHAIN_BELOW_PROJECT_MINIMUM"
    # With a lead stage it's accepted.
    _new_case(chain, "ac-11")


def test_reviewer_cannot_change_project_minimum(chain: Chain) -> None:
    _login(chain.world.client, "bob@example.com")
    resp = chain.world.client.patch("/api/projects/fraud", json={"min_approvers": 1})
    assert resp.status_code == 403


@pytest.mark.parametrize(
    "approvals",
    [
        [{"required": 4}],
        [{"role": "lead"}] * 4,
        [{"required": 2, "emails": ["lena@example.com"]}],
        [{"required": 0}],
    ],
)
def test_invalid_chains_are_rejected(chain: Chain, approvals: object) -> None:
    chain.world.client.cookies.clear()
    resp = chain.world.client.post(
        "/api/tasks",
        json={
            "task": "x",
            "payload": {},
            "payload_schema": {"type": "object"},
            "response_schema": {"type": "object"},
            "timeout_seconds": 900,
            "idempotency_key": f"ac-bad-{json.dumps(approvals)}",
            "approvals": approvals,
        },
        headers={"Authorization": f"Bearer {chain.world.fraud_key}"},
    )
    assert resp.status_code == 422, resp.text


# ─── Reassigning a review slot ───────────────────────────────────────


def test_lead_slot_can_be_reassigned_but_not_to_the_analyst(chain: Chain) -> None:
    task_id = _new_case(chain, "ac-12")
    _decide(chain, task_id, "bob@example.com")
    slot = next(r for r in _approvals(chain, task_id) if r["verdict"] == "pending")
    other_id = chain.lars_id if slot["user_id"] == chain.lena_id else chain.lena_id

    _login(chain.world.client, "alice@example.com")
    url = f"/api/tasks/{task_id}/approvals/{slot['id']}"
    candidates = [c["user_id"] for c in chain.world.client.get(f"{url}/candidates").json()]
    assert other_id in candidates
    assert chain.world.bob.id not in candidates

    bad = chain.world.client.post(f"{url}/reassign", json={"user_id": chain.world.bob.id})
    assert bad.status_code == 422
    ok = chain.world.client.post(f"{url}/reassign", json={"user_id": other_id})
    assert ok.status_code == 200, ok.text
    other = "lars@example.com" if other_id == chain.lars_id else "lena@example.com"
    assert _review(chain, task_id, other, "approve").json()["status"] == "completed"


def test_reviewer_cannot_reassign_a_slot(chain: Chain) -> None:
    task_id = _new_case(chain, "ac-13")
    _decide(chain, task_id, "bob@example.com")
    slot = next(r for r in _approvals(chain, task_id) if r["verdict"] == "pending")
    _login(chain.world.client, "bob@example.com")
    resp = chain.world.client.post(
        f"/api/tasks/{task_id}/approvals/{slot['id']}/reassign",
        json={"user_id": chain.lena_id},
    )
    assert resp.status_code == 403


def test_case_without_chain_is_unchanged(chain: Chain) -> None:
    task_id = _create_task(chain.world.client, chain.world.fraud_key, "ac-14", **ASSIGN_BOB)
    assert _decide(chain, task_id, "bob@example.com") == 200
    assert _task(chain, task_id)["status"] == "completed"
    assert _approvals(chain, task_id) == []


def test_analyst_cannot_be_swapped_while_reviewers_decide(chain: Chain) -> None:
    task_id = _new_case(chain, "ac-15")
    _decide(chain, task_id, "bob@example.com")
    _login(chain.world.client, "alice@example.com")
    resp = chain.world.client.post(
        f"/api/tasks/{task_id}/reassign", json={"user_id": chain.world.alice.id}
    )
    assert resp.status_code == 409
    assert chain.world.client.get(f"/api/tasks/{task_id}/assignee-candidates").json() == []


def test_analyst_cannot_be_given_to_a_previous_reviewer(chain: Chain) -> None:
    task_id = _new_case(chain, "ac-16")
    _decide(chain, task_id, "bob@example.com")
    lead = _pending_reviewer(chain, task_id)
    _review(chain, task_id, lead, "send_back", "Look again.")
    lead_id = chain.lena_id if lead == "lena@example.com" else chain.lars_id
    _login(chain.world.client, "alice@example.com")
    resp = chain.world.client.post(f"/api/tasks/{task_id}/reassign", json={"user_id": lead_id})
    assert resp.status_code == 422
