"""Only the assignee decides a case, and tokens never decide.

Uses the project world from tests/support/project_world:
  alice — fraud project admin (view, decide, reassign, …)
  bob   — fraud reviewer (decide only)
  carol — payments project admin (not in fraud)
"""

from __future__ import annotations

from tests.support.project_world import World, _admin, _create_task, _login

ASSIGN_BOB = {"assign_to": {"email": "bob@example.com"}}


def _decide(world: World, task_id: str, **body: object) -> int:
    payload: dict[str, object] = {"response": {"approved": True}, **body}
    return world.client.post(f"/api/tasks/{task_id}/complete", json=payload).status_code


def test_admin_token_cannot_decide_even_its_own_case(world: World) -> None:
    world.client.cookies.clear()
    resp = world.client.post(
        "/api/tasks",
        json={
            "task": "Block account?",
            "payload": {},
            "payload_schema": {"type": "object"},
            "response_schema": {"type": "object"},
            "timeout_seconds": 900,
            "idempotency_key": "dr-admin",
            "project": "fraud",
            "assign_to": {"email": "bob@example.com"},
        },
        headers=_admin(),
    )
    assert resp.status_code == 201, resp.text
    task_id = resp.json()["id"]
    resp = world.client.post(
        f"/api/tasks/{task_id}/complete",
        json={"response": {"approved": True}},
        headers=_admin(),
    )
    assert resp.status_code == 403
    assert "can't decide" in resp.json()["detail"]


def test_project_admin_cannot_decide_someone_elses_case(world: World) -> None:
    task_id = _create_task(world.client, world.fraud_key, "dr-1", **ASSIGN_BOB)
    _login(world.client, "alice@example.com")
    # Alice can see it (view_cases) but it isn't hers to decide.
    assert world.client.get(f"/api/tasks/{task_id}").status_code == 200
    assert _decide(world, task_id) == 403
    _login(world.client, "bob@example.com")
    assert _decide(world, task_id) == 200


def test_unassigned_case_must_be_claimed_before_deciding(world: World) -> None:
    task_id = _create_task(world.client, world.fraud_key, "dr-2")
    _login(world.client, "alice@example.com")
    assert world.client.get(f"/api/tasks/{task_id}").json()["assigned_to_user_id"] is None
    assert _decide(world, task_id) == 403
    assert world.client.post(f"/api/tasks/{task_id}/claim").status_code == 200
    assert _decide(world, task_id) == 200


def test_attribution_comes_from_the_session_not_the_body(world: World) -> None:
    task_id = _create_task(world.client, world.fraud_key, "dr-3", **ASSIGN_BOB)
    _login(world.client, "bob@example.com")
    status = _decide(
        world,
        task_id,
        completed_by_email="someone-else@example.com",
        completed_via_channel="slack",
    )
    assert status == 200
    task = world.client.get(f"/api/tasks/{task_id}").json()
    assert task["completed_by_email"] == "bob@example.com"
    assert task["completed_by_user_id"] == world.bob.id
    assert task["completed_via_channel"] == "dashboard"


# ─── Reassign ────────────────────────────────────────────────────────


def test_lead_reassigns_and_only_the_new_assignee_can_decide(world: World) -> None:
    task_id = _create_task(world.client, world.fraud_key, "dr-4", **ASSIGN_BOB)
    _login(world.client, "alice@example.com")
    resp = world.client.post(f"/api/tasks/{task_id}/reassign", json={"user_id": world.alice.id})
    assert resp.status_code == 200, resp.text
    assert resp.json()["assigned_to_user_id"] == world.alice.id

    _login(world.client, "bob@example.com")
    assert _decide(world, task_id) == 403
    _login(world.client, "alice@example.com")
    assert _decide(world, task_id) == 200

    trail = world.client.get(f"/api/tasks/{task_id}/audit").json()
    reassigned = [e for e in trail if e["action"] == "reassigned"]
    assert len(reassigned) == 1
    assert reassigned[0]["actor_email"] == "alice@example.com"


def test_reassign_candidates_are_project_deciders_only(world: World) -> None:
    task_id = _create_task(world.client, world.fraud_key, "dr-5", **ASSIGN_BOB)
    _login(world.client, "alice@example.com")
    resp = world.client.get(f"/api/tasks/{task_id}/assignee-candidates")
    assert resp.status_code == 200
    ids = {c["user_id"] for c in resp.json()}
    assert ids == {world.alice.id, world.bob.id}


def test_cannot_reassign_outside_the_project(world: World) -> None:
    task_id = _create_task(world.client, world.fraud_key, "dr-6", **ASSIGN_BOB)
    _login(world.client, "alice@example.com")
    resp = world.client.post(f"/api/tasks/{task_id}/reassign", json={"user_id": world.carol.id})
    assert resp.status_code == 422
    assert resp.json()["error"] == "REASSIGN_TARGET_NOT_ELIGIBLE"


def test_reassign_needs_the_permission(world: World) -> None:
    task_id = _create_task(world.client, world.fraud_key, "dr-7", **ASSIGN_BOB)
    _login(world.client, "bob@example.com")
    resp = world.client.post(f"/api/tasks/{task_id}/reassign", json={"user_id": world.alice.id})
    assert resp.status_code == 403
    assert world.client.get(f"/api/tasks/{task_id}/assignee-candidates").status_code == 403


def test_tokens_cannot_reassign(world: World) -> None:
    task_id = _create_task(world.client, world.fraud_key, "dr-8", **ASSIGN_BOB)
    world.client.cookies.clear()
    resp = world.client.post(
        f"/api/tasks/{task_id}/reassign",
        json={"user_id": world.alice.id},
        headers=_admin(),
    )
    assert resp.status_code == 403


def test_closed_case_cannot_be_reassigned(world: World) -> None:
    task_id = _create_task(world.client, world.fraud_key, "dr-9", **ASSIGN_BOB)
    world.client.cookies.clear()
    world.client.post(f"/api/tasks/{task_id}/cancel", headers=_admin())
    _login(world.client, "alice@example.com")
    resp = world.client.post(f"/api/tasks/{task_id}/reassign", json={"user_id": world.alice.id})
    assert resp.status_code == 409
