"""Reminders, escalation, out-of-office and case alerts.

Cast: see tests/support/approval_world (bob analyst, lena & lars leads,
alice fraud project admin). Cases time out after 900s, so with the
default policy the holder is reminded at ~450s and escalated at ~675s.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from awaithumans.server.services import escalation_scheduler
from awaithumans.server.services.escalation_service import Alert
from tests.support.approval_world import (
    ASSIGN_BOB,
    Chain,
    _approvals,
    _decide,
    _new_case,
    _pending_reviewer,
    _task,
)
from tests.support.project_world import _create_task, _login

SOON = timedelta(seconds=500)  # past the reminder, before escalation
LATE = timedelta(seconds=700)  # past both


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[Alert]:
    captured: list[Alert] = []

    async def _capture(alerts: list[Alert]) -> None:
        captured.extend(alerts)

    monkeypatch.setattr(escalation_scheduler, "send_alerts", _capture)
    return captured


def _tick(after: timedelta) -> None:
    now = datetime.now(timezone.utc) + after
    asyncio.new_event_loop().run_until_complete(escalation_scheduler.run_escalation_tick(now))


def _actions(c: Chain, task_id: str) -> list[str]:
    _login(c.world.client, "alice@example.com")
    return [e["action"] for e in c.world.client.get(f"/api/tasks/{task_id}/audit").json()]


def _ids(c: Chain) -> dict[str, str]:
    w = c.world
    return {w.alice.id: "alice", w.bob.id: "bob", c.lena_id: "lena", c.lars_id: "lars"}


# ─── Scheduling ──────────────────────────────────────────────────────


def test_new_case_gets_a_reminder_and_escalation_time(chain: Chain) -> None:
    task_id = _create_task(chain.world.client, chain.world.fraud_key, "es-1", **ASSIGN_BOB)
    task = _task(chain, task_id)
    assert task["remind_at"] is not None
    assert task["escalate_at"] is not None
    assert task["remind_at"] < task["escalate_at"]


def test_agent_can_turn_escalation_off_for_a_case(chain: Chain) -> None:
    task_id = _create_task(
        chain.world.client,
        chain.world.fraud_key,
        "es-2",
        escalation={"remind_at_percent": 0, "escalate_at_percent": 0},
        **ASSIGN_BOB,
    )
    task = _task(chain, task_id)
    assert task["remind_at"] is None
    assert task["escalate_at"] is None


def test_reminder_after_escalation_is_rejected(chain: Chain) -> None:
    chain.world.client.cookies.clear()
    resp = chain.world.client.post(
        "/api/tasks",
        json={
            "task": "x",
            "payload": {},
            "payload_schema": {"type": "object"},
            "response_schema": {"type": "object"},
            "timeout_seconds": 900,
            "idempotency_key": "es-3",
            "escalation": {"remind_at_percent": 80, "escalate_at_percent": 60},
        },
        headers={"Authorization": f"Bearer {chain.world.fraud_key}"},
    )
    assert resp.status_code == 422
    assert resp.json()["error"] == "INVALID_ESCALATION_POLICY"


def test_reaching_a_review_stage_starts_a_new_window(chain: Chain) -> None:
    task_id = _new_case(chain, "es-4")
    before = _task(chain, task_id)["remind_at"]
    _decide(chain, task_id, "bob@example.com")
    after = _task(chain, task_id)["remind_at"]
    assert after is not None and after != before


# ─── Reminders ───────────────────────────────────────────────────────


def test_holder_is_reminded_once(chain: Chain, sent: list[Alert]) -> None:
    task_id = _create_task(chain.world.client, chain.world.fraud_key, "es-5", **ASSIGN_BOB)
    _tick(SOON)
    _tick(SOON)
    assert sent == [Alert(chain.world.bob.id, task_id, "reminder")]
    assert _actions(chain, task_id).count("reminder_sent") == 1
    assert _task(chain, task_id)["assigned_to_email"] == "bob@example.com"


# ─── Escalation ──────────────────────────────────────────────────────


def test_analyst_case_escalates_to_a_lead(chain: Chain, sent: list[Alert]) -> None:
    task_id = _create_task(chain.world.client, chain.world.fraud_key, "es-6", **ASSIGN_BOB)
    _tick(LATE)
    task = _task(chain, task_id)
    new_holder = _ids(chain)[str(task["assigned_to_user_id"])]
    # Without an escalation role, the backup is someone who can reassign.
    assert new_holder in {"alice", "lena", "lars"}
    assert task["status"] not in {"cancelled", "timed_out"}  # never acts on its own
    assert "escalated" in _actions(chain, task_id)
    assert Alert(str(task["assigned_to_user_id"]), task_id, "escalated") in sent
    # Only the new holder can decide now.
    assert _decide(chain, task_id, "bob@example.com") == 403


def test_escalation_role_picks_the_backup(chain: Chain, sent: list[Alert]) -> None:
    _login(chain.world.client, "alice@example.com")
    resp = chain.world.client.patch("/api/projects/fraud", json={"escalation_role": "lead"})
    assert resp.status_code == 200, resp.text
    task_id = _create_task(chain.world.client, chain.world.fraud_key, "es-7", **ASSIGN_BOB)
    _tick(LATE)
    holder = _ids(chain)[str(_task(chain, task_id)["assigned_to_user_id"])]
    assert holder in {"lena", "lars"}


def test_review_slot_escalates_to_someone_outside_the_case(chain: Chain, sent: list[Alert]) -> None:
    task_id = _new_case(chain, "es-8")
    _decide(chain, task_id, "bob@example.com")
    first = _pending_reviewer(chain, task_id)
    _tick(LATE)
    slot = next(r for r in _approvals(chain, task_id) if r["verdict"] == "pending")
    holder = _ids(chain)[str(slot["user_id"])]
    assert holder not in {"bob", first.split("@")[0]}
    assert "escalated" in _actions(chain, task_id)


def test_no_backup_records_a_failure_and_reminds(chain: Chain, sent: list[Alert]) -> None:
    _login(chain.world.client, "alice@example.com")
    chain.world.client.patch("/api/projects/fraud", json={"escalation_role": "nobody-has-this"})
    task_id = _create_task(chain.world.client, chain.world.fraud_key, "es-9", **ASSIGN_BOB)
    _tick(LATE)
    assert "escalation_failed" in _actions(chain, task_id)
    assert _task(chain, task_id)["assigned_to_email"] == "bob@example.com"
    assert Alert(chain.world.bob.id, task_id, "reminder") in sent


# ─── Project policy ──────────────────────────────────────────────────


def test_project_policy_validation_and_permissions(chain: Chain) -> None:
    _login(chain.world.client, "alice@example.com")
    bad = chain.world.client.patch(
        "/api/projects/fraud", json={"reminder_at_percent": 80, "escalate_at_percent": 70}
    )
    assert bad.status_code == 422
    ok = chain.world.client.patch(
        "/api/projects/fraud", json={"reminder_at_percent": 30, "escalate_at_percent": 0}
    )
    body = ok.json()
    assert (body["reminder_at_percent"], body["escalate_at_percent"]) == (30, None)
    _login(chain.world.client, "bob@example.com")
    resp = chain.world.client.patch("/api/projects/fraud", json={"reminder_at_percent": 10})
    assert resp.status_code == 403


# ─── Out of office ───────────────────────────────────────────────────


def _go_away(c: Chain, who: str, delegate_id: str | None, days: int = 3) -> dict[str, object]:
    _login(c.world.client, who)
    until = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()
    resp = c.world.client.put(
        "/api/me/away", json={"away_until": until, "delegate_user_id": delegate_id}
    )
    assert resp.status_code == 200, resp.text
    return dict(resp.json())


def test_away_hands_open_cases_to_the_delegate(chain: Chain) -> None:
    task_id = _create_task(chain.world.client, chain.world.fraud_key, "es-10", **ASSIGN_BOB)
    body = _go_away(chain, "bob@example.com", chain.lena_id)
    assert body["handed_over"] == 1
    assert body["delegate_label"]
    assert _task(chain, task_id)["assigned_to_user_id"] == chain.lena_id
    assert "delegated" in _actions(chain, task_id)


def test_new_case_for_an_away_person_goes_to_the_delegate(chain: Chain) -> None:
    _go_away(chain, "bob@example.com", chain.lena_id)
    task_id = _create_task(chain.world.client, chain.world.fraud_key, "es-11", **ASSIGN_BOB)
    assert _task(chain, task_id)["assigned_to_user_id"] == chain.lena_id


def test_router_skips_away_people(chain: Chain) -> None:
    _go_away(chain, "bob@example.com", None)
    for n in range(3):
        task_id = _create_task(
            chain.world.client,
            chain.world.fraud_key,
            f"es-12-{n}",
            assign_to={"emails": ["bob@example.com", "lena@example.com"]},
        )
        assert _task(chain, task_id)["assigned_to_user_id"] == chain.lena_id


def test_coming_back_clears_out_of_office(chain: Chain) -> None:
    _go_away(chain, "bob@example.com", chain.lena_id)
    assert chain.world.client.delete("/api/me/away").status_code == 200
    assert chain.world.client.get("/api/me/away").json()["away_until"] is None
    task_id = _create_task(chain.world.client, chain.world.fraud_key, "es-13", **ASSIGN_BOB)
    assert _task(chain, task_id)["assigned_to_user_id"] == chain.world.bob.id


@pytest.mark.parametrize("days", [-1, 400])
def test_away_dates_are_validated(chain: Chain, days: int) -> None:
    _login(chain.world.client, "bob@example.com")
    until = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()
    resp = chain.world.client.put("/api/me/away", json={"away_until": until})
    assert resp.status_code == 422


def test_cannot_delegate_to_yourself(chain: Chain) -> None:
    _login(chain.world.client, "bob@example.com")
    until = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    resp = chain.world.client.put(
        "/api/me/away", json={"away_until": until, "delegate_user_id": chain.world.bob.id}
    )
    assert resp.status_code == 422


def test_delegate_candidates_share_a_project(chain: Chain) -> None:
    _login(chain.world.client, "bob@example.com")
    ids = {c["user_id"] for c in chain.world.client.get("/api/me/delegate-candidates").json()}
    assert {chain.lena_id, chain.lars_id, chain.world.alice.id} <= ids
    assert chain.world.bob.id not in ids
    assert chain.world.carol.id not in ids  # payments only


# ─── Alerts from actions ─────────────────────────────────────────────


def test_actions_alert_the_next_person(chain: Chain, monkeypatch: pytest.MonkeyPatch) -> None:
    from awaithumans.server.routes import task_approvals, task_assignment, tasks

    got: list[tuple[str, str]] = []

    async def _send(alerts: list[Alert]) -> None:
        got.extend((a.user_id, a.kind) for a in alerts)

    async def _one(user_id: str, task_id: str, kind: str) -> None:
        got.append((user_id, kind))

    monkeypatch.setattr(tasks, "send_alerts", _send)
    monkeypatch.setattr(task_approvals, "send_alerts", _send)
    monkeypatch.setattr(task_assignment, "alert_user", _one)

    task_id = _new_case(chain, "es-14")
    assert (chain.world.bob.id, "assigned") in got  # routed, no notify list

    _decide(chain, task_id, "bob@example.com")
    lead = _pending_reviewer(chain, task_id)
    lead_id = chain.lena_id if lead == "lena@example.com" else chain.lars_id
    assert (lead_id, "review") in got

    _login(chain.world.client, lead)
    chain.world.client.post(
        f"/api/tasks/{task_id}/review", json={"verdict": "send_back", "comment": "Recheck."}
    )
    assert (chain.world.bob.id, "sent_back") in got

    _login(chain.world.client, "alice@example.com")
    chain.world.client.post(f"/api/tasks/{task_id}/reassign", json={"user_id": chain.lars_id})
    assert (chain.lars_id, "assigned") in got


def test_alert_text_carries_no_payload(chain: Chain) -> None:
    from awaithumans.server.channels.case_alerts import alert_text
    from awaithumans.server.db.models import Task

    task = Task(
        id="t1",
        idempotency_key="k",
        task="Block account?",
        payload={"card_number": "4111111111111111"},
        payload_schema={},
        response_schema={},
        timeout_seconds=900,
        timeout_at=datetime.now(timezone.utc),
    )
    headline, body = alert_text("escalated", task)
    assert "escalated" in headline
    assert "Block account?" in body and "/task?id=t1" in body
    assert "4111" not in body
