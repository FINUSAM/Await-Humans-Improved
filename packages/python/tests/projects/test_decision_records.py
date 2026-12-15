"""Decision records: case events, project webhooks, the read API and
delivery-failure alerts."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from dataclasses import dataclass, field

import pytest

from awaithumans import verify_event_signature
from awaithumans.server.channels import webhook_alerts
from awaithumans.server.db.connection import get_async_session_factory
from awaithumans.server.services import case_event_service, webhook_dispatch, webhook_scheduler
from awaithumans.utils.event_signing import sign_event
from tests.support.approval_world import (
    ACTION,
    Chain,
    _decide,
    _fingerprint,
    _new_case,
    _pending_reviewer,
    _review,
)
from tests.support.project_world import _admin, _bearer, _create_task, _login

FRAUD_HOOK = "https://records.example.test/fraud?token=abc"
PAYMENTS_HOOK = "https://records.example.test/payments"


@dataclass
class Wire:
    """Stands in for the network: records every POST, fails on demand."""

    sent: list[tuple[str, bytes, dict[str, str]]] = field(default_factory=list)
    alerts: list[tuple[str, str]] = field(default_factory=list)
    fail: bool = False

    def bodies(self, url: str) -> list[dict[str, object]]:
        return [json.loads(b) for u, b, _ in self.sent if u == url]


@pytest.fixture
def wire(chain: Chain, monkeypatch: pytest.MonkeyPatch) -> Iterator[Wire]:
    w = Wire()

    async def _post(delivery):  # type: ignore[no-untyped-def]
        headers = {"signature": delivery.signature, "event_id": delivery.event_id or ""}
        w.sent.append((delivery.url, delivery.body, headers))
        return (False, 503, "HTTP 503") if w.fail else (True, 200, None)

    async def _alert(subscription_id: str, kind: str) -> None:
        w.alerts.append((subscription_id, kind))

    async def _idle(*_args: object, **_kwargs: object) -> int:
        return 0

    monkeypatch.setattr(webhook_dispatch, "_attempt_post", _post)
    monkeypatch.setattr(webhook_alerts, "alert_project_managers", _alert)
    # The app's own background loop stays out of the way; tests tick by hand.
    monkeypatch.setattr(webhook_scheduler, "prepare_due_events", _idle)
    monkeypatch.setattr(webhook_scheduler, "process_due_deliveries", _idle)
    yield w


def _tick() -> None:
    async def _go() -> None:
        factory = get_async_session_factory()
        async with factory() as session:
            await case_event_service.prepare_due_events(session)
        async with factory() as session:
            await webhook_dispatch.process_due_deliveries(session)

    asyncio.new_event_loop().run_until_complete(_go())


def _subscribe(c: Chain, url: str, project: str = "fraud", who: str = "alice@example.com", **body):  # type: ignore[no-untyped-def]
    _login(c.world.client, who)
    resp = c.world.client.post(f"/api/projects/{project}/webhooks", json={"url": url, **body})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _approved_case(c: Chain, key: str) -> str:
    task_id = _new_case(c, key, task_metadata={"risk_score": "91", "recommendation": "block"})
    assert _decide(c, task_id, "bob@example.com", {"block": True}) == 200
    resp = _review(c, task_id, _pending_reviewer(c, task_id), "approve", "Pattern matches")
    assert resp.status_code == 200, resp.text
    return task_id


def test_every_stage_reaches_the_subscription_with_the_full_record(
    chain: Chain, wire: Wire
) -> None:
    created = _subscribe(chain, FRAUD_HOOK, description="Fraud case management")
    secret = created["secret"]
    assert secret.startswith("whsec_")

    task_id = _approved_case(chain, "rec-1")
    _tick()

    sent = [(b, h) for u, b, h in wire.sent if u == FRAUD_HOOK]
    for body, headers in sent:
        assert verify_event_signature(secret=secret, body=body, signature=headers["signature"])
        assert not verify_event_signature(
            secret="whsec_wrong", body=body, signature=headers["signature"]
        )
    events = sorted((json.loads(b) for b, _ in sent), key=lambda e: e["seq"])
    types = [e["type"] for e in events]
    assert types[0] == "case.created"
    assert {"case.submitted_for_approval", "case.approved", "case.completed"} <= set(types)
    assert len({e["id"] for e in events}) == len(events)  # unique event ids

    final = next(e for e in events if e["type"] == "case.completed")
    record = final["record"]
    assert final["project"]["slug"] == "fraud"
    assert record["case"]["id"] == task_id
    assert record["case"]["status"] == "completed"
    assert record["case"]["metadata"] == {"risk_score": "91", "recommendation": "block"}
    assert record["case"]["response"] == {"block": True}
    assert record["action"] == ACTION
    [approval] = [a for a in record["approvals"] if a["verdict"] == "approved"]
    assert approval["comment"] == "Pattern matches"
    assert approval["reviewer"]["email"] in ("lena@example.com", "lars@example.com")
    assert approval["decision_fingerprint"] == _fingerprint(ACTION, {"block": True})
    assert record["history"][0]["action"] == "created"


def test_event_filter_and_project_isolation(chain: Chain, wire: Wire) -> None:
    _subscribe(chain, FRAUD_HOOK, event_types=["case.completed"])
    _subscribe(chain, PAYMENTS_HOOK, project="payments", who="carol@example.com")

    task_id = _create_task(
        chain.world.client, chain.world.fraud_key, "rec-2", assign_to={"email": "bob@example.com"}
    )
    assert _decide(chain, task_id, "bob@example.com") == 200
    _tick()

    assert [e["type"] for e in wire.bodies(FRAUD_HOOK)] == ["case.completed"]
    assert wire.bodies(PAYMENTS_HOOK) == []  # fraud events never reach payments


def test_read_api_serves_the_same_events_to_the_right_callers(chain: Chain, wire: Wire) -> None:
    _subscribe(chain, FRAUD_HOOK)
    task_id = _approved_case(chain, "rec-3")
    _tick()
    client = chain.world.client

    client.cookies.clear()
    page = client.get(
        "/api/projects/fraud/events", params={"limit": 2}, headers=_bearer(chain.world.fraud_key)
    )
    assert page.status_code == 200, page.text
    first = page.json()
    assert len(first["events"]) == 2 and first["next_after"] is not None
    rest = client.get(
        "/api/projects/fraud/events",
        params={"after": first["next_after"]},
        headers=_bearer(chain.world.fraud_key),
    ).json()
    read = first["events"] + rest["events"]
    delivered = {e["id"]: e for e in wire.bodies(FRAUD_HOOK)}
    assert {e["id"] for e in read} == set(delivered)
    for event in read:
        assert event == delivered[event["id"]]
    assert [e["seq"] for e in read] == sorted(e["seq"] for e in read)

    records = client.get("/api/projects/fraud/records", headers=_bearer(chain.world.fraud_key))
    assert records.status_code == 200
    assert [r["case"]["id"] for r in records.json()["records"]] == [task_id]

    # Another project's agent key, and a reviewer without view_audit, are refused.
    assert (
        client.get(
            "/api/projects/fraud/events", headers=_bearer(chain.world.payments_key)
        ).status_code
        == 403
    )
    _login(client, "bob@example.com")
    assert client.get("/api/projects/fraud/records").status_code == 403
    _login(client, "lena@example.com")  # lead: view_cases + view_audit
    assert client.get("/api/projects/fraud/records").status_code == 200


def test_failing_endpoint_alerts_once_then_recovers(
    chain: Chain, wire: Wire, monkeypatch: pytest.MonkeyPatch
) -> None:
    sub = _subscribe(chain, FRAUD_HOOK)["subscription"]
    wire.fail = True
    for i in range(3):
        _create_task(chain.world.client, chain.world.fraud_key, f"fail-{i}")
    _tick()
    assert wire.alerts == [(sub["id"], "failing")]

    _create_task(chain.world.client, chain.world.fraud_key, "fail-3")
    _tick()
    assert wire.alerts == [(sub["id"], "failing")]  # once per failing spell

    _login(chain.world.client, "alice@example.com")
    [listed] = chain.world.client.get("/api/projects/fraud/webhooks").json()
    assert listed["health"] == "failing" and listed["last_error"] == "HTTP 503"
    assert "secret" not in listed

    wire.fail = False
    _create_task(chain.world.client, chain.world.fraud_key, "ok-1")
    _tick()
    _login(chain.world.client, "alice@example.com")
    [listed] = chain.world.client.get("/api/projects/fraud/webhooks").json()
    assert listed["health"] == "healthy" and listed["consecutive_failures"] == 0


def test_given_up_delivery_alerts_and_can_be_retried(
    chain: Chain, wire: Wire, monkeypatch: pytest.MonkeyPatch
) -> None:
    sub = _subscribe(chain, FRAUD_HOOK)["subscription"]
    monkeypatch.setattr(webhook_dispatch, "WEBHOOK_RETRY_MAX_AGE_SECONDS", 0)
    wire.fail = True
    _create_task(chain.world.client, chain.world.fraud_key, "gone-1")
    _tick()
    assert (sub["id"], "abandoned") in wire.alerts

    _login(chain.world.client, "alice@example.com")
    [listed] = chain.world.client.get("/api/projects/fraud/webhooks").json()
    assert listed["failed_deliveries"] == 1
    monkeypatch.setattr(webhook_dispatch, "WEBHOOK_RETRY_MAX_AGE_SECONDS", 3600)
    wire.fail = False
    resp = chain.world.client.post(f"/api/projects/fraud/webhooks/{sub['id']}/retry-failed")
    assert resp.json() == {"requeued": 1}
    before = len(wire.sent)
    _tick()
    assert len(wire.sent) == before + 1
    [listed] = chain.world.client.get("/api/projects/fraud/webhooks").json()
    assert listed["failed_deliveries"] == 0 and listed["health"] == "healthy"


def test_managing_webhooks_needs_configure_project(chain: Chain, wire: Wire) -> None:
    client = chain.world.client
    _login(client, "alice@example.com")
    bad = client.post("/api/projects/fraud/webhooks", json={"url": "ftp://x.example.test"})
    assert bad.status_code == 422
    bad = client.post(
        "/api/projects/fraud/webhooks",
        json={"url": FRAUD_HOOK, "event_types": ["case.exploded"]},
    )
    assert bad.status_code == 422

    for who in ("bob@example.com", "carol@example.com"):
        _login(client, who)
        assert client.get("/api/projects/fraud/webhooks").status_code == 403
    client.cookies.clear()
    resp = client.post(
        "/api/projects/fraud/webhooks",
        json={"url": FRAUD_HOOK},
        headers=_bearer(chain.world.fraud_key),
    )
    assert resp.status_code == 403

    sub = _subscribe(chain, FRAUD_HOOK)["subscription"]
    assert client.delete(f"/api/projects/fraud/webhooks/{sub['id']}").status_code == 204
    assert client.get("/api/projects/fraud/webhooks").json() == []


def test_deleting_a_case_with_approvals_keeps_its_events(chain: Chain, wire: Wire) -> None:
    task_id = _new_case(chain, "del-1")
    assert _decide(chain, task_id, "bob@example.com") == 200  # opens an approval row
    _tick()
    client = chain.world.client
    client.cookies.clear()
    assert client.delete(f"/api/tasks/{task_id}", headers=_admin()).status_code == 204
    events = client.get(
        "/api/projects/fraud/events", params={"case_id": task_id}, headers=_admin()
    ).json()["events"]
    assert [e["type"] for e in events][:2] == ["case.created", "case.submitted_for_approval"]


def test_callback_webhook_carries_the_record(chain: Chain, wire: Wire) -> None:
    hook = "https://agent.example.test/callback"
    task_id = _create_task(
        chain.world.client,
        chain.world.fraud_key,
        "cb-1",
        assign_to={"email": "bob@example.com"},
        callback_url=hook,
    )
    assert _decide(chain, task_id, "bob@example.com") == 200
    _tick()
    [body] = wire.bodies(hook)
    assert body["status"] == "completed"
    assert body["record"]["case"]["id"] == task_id  # type: ignore[index]


def test_event_signature_helper() -> None:
    body = b'{"id":"evt"}'
    sig = sign_event("whsec_x", body)
    assert verify_event_signature(secret="whsec_x", body=body, signature=sig)
    assert verify_event_signature(
        secret="whsec_x", body=body, signature=sig.removeprefix("sha256=")
    )
    assert not verify_event_signature(secret="whsec_x", body=body + b" ", signature=sig)
    assert not verify_event_signature(secret="whsec_x", body=body, signature=None)
