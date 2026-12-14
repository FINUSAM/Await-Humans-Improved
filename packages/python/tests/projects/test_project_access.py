"""Project isolation + Jenkins-style permission matrix, through real HTTP.

Cast:
  operator — platform admin (creates projects) with NO project grants
  alice    — fraud project admin (every permission)
  bob      — fraud reviewer (decide_cases only)
  carol    — payments reviewer
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient

from awaithumans.server.app import create_app
from awaithumans.server.core.config import settings
from awaithumans.server.core.permissions import Permission, Preset
from awaithumans.server.db.models import User
from tests.auth.conftest import OPERATOR_EMAIL, OPERATOR_PASSWORD
from tests.support.projects import grant, make_agent_key

PASSWORD = "a-long-enough-test-password"
ADMIN_TOKEN = "test-admin-token"


@dataclass
class World:
    client: TestClient
    alice: User
    bob: User
    carol: User
    fraud_key: str
    payments_key: str


def _create_user(email: str, *, auditor: bool = False) -> User:
    from awaithumans.server.db.connection import get_async_session_factory
    from awaithumans.server.services.user_service import create_user

    async def _go() -> User:
        async with get_async_session_factory()() as session:
            return await create_user(
                session,
                email=email,
                display_name=email.split("@")[0].title(),
                password=PASSWORD,
                is_platform_auditor=auditor,
            )

    return asyncio.new_event_loop().run_until_complete(_go())


def _admin() -> dict[str, str]:
    return {"Authorization": f"Bearer {ADMIN_TOKEN}"}


def _bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def _login(client: TestClient, email: str, password: str = PASSWORD) -> None:
    client.cookies.clear()
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 204, resp.text


def _task_body(key: str, **extra: object) -> dict[str, object]:
    body: dict[str, object] = {
        "task": "Block account?",
        "payload": {"account": "A-1"},
        "payload_schema": {"type": "object"},
        "response_schema": {"type": "object"},
        "timeout_seconds": 900,
        "idempotency_key": key,
    }
    body.update(extra)
    return body


def _create_task(client: TestClient, agent_key: str, key: str, **extra: object) -> str:
    client.cookies.clear()
    resp = client.post("/api/tasks", json=_task_body(key, **extra), headers=_bearer(agent_key))
    assert resp.status_code == 201, resp.text
    return str(resp.json()["id"])


@pytest.fixture
def world(operator_user: User) -> Iterator[World]:
    settings.ADMIN_API_TOKEN = ADMIN_TOKEN
    app = create_app(serve_dashboard=False)
    with TestClient(app) as client:
        alice = _create_user("alice@example.com")
        bob = _create_user("bob@example.com")
        carol = _create_user("carol@example.com")
        _login(client, OPERATOR_EMAIL, OPERATOR_PASSWORD)
        for slug, admin in (("fraud", alice), ("payments", carol)):
            resp = client.post(
                "/api/projects",
                json={"slug": slug, "name": slug.title(), "admin_user_id": admin.id},
            )
            assert resp.status_code == 201, resp.text
        grant(bob.id, Preset.REVIEWER, project="fraud")
        grant(carol.id, Preset.PROJECT_ADMIN, project="payments")
        yield World(
            client=client,
            alice=alice,
            bob=bob,
            carol=carol,
            fraud_key=make_agent_key("fraud"),
            payments_key=make_agent_key("payments"),
        )
    settings.ADMIN_API_TOKEN = None


# ─── Platform admin is not a case reader ─────────────────────────────


def test_platform_admin_without_grants_sees_no_cases(world: World) -> None:
    task_id = _create_task(world.client, world.fraud_key, "pa-1")
    _login(world.client, OPERATOR_EMAIL, OPERATOR_PASSWORD)
    assert world.client.get("/api/tasks").json() == []
    assert world.client.get(f"/api/tasks/{task_id}").status_code == 403
    # …but they do manage structure: every project is listed.
    slugs = {p["slug"] for p in world.client.get("/api/projects").json()}
    assert {"fraud", "payments"} <= slugs


def test_platform_admin_cannot_mint_agent_keys_without_grant(world: World) -> None:
    _login(world.client, OPERATOR_EMAIL, OPERATOR_PASSWORD)
    resp = world.client.post("/api/projects/fraud/agent-keys", json={"name": "x"})
    assert resp.status_code == 403


def test_only_platform_admin_creates_projects(world: World) -> None:
    _login(world.client, "alice@example.com")
    resp = world.client.post("/api/projects", json={"slug": "loyalty", "name": "Loyalty"})
    assert resp.status_code == 403


# ─── Agent keys are bound to one project ─────────────────────────────


def test_agent_key_creates_in_its_own_project(world: World) -> None:
    resp = world.client.post(
        "/api/tasks", json=_task_body("ak-1"), headers=_bearer(world.fraud_key)
    )
    assert resp.status_code == 201
    project = world.client.get("/api/projects/fraud", headers=_admin()).json()
    assert resp.json()["project_id"] == project["id"]


def test_agent_key_cannot_target_another_project(world: World) -> None:
    resp = world.client.post(
        "/api/tasks",
        json=_task_body("ak-2", project="payments"),
        headers=_bearer(world.fraud_key),
    )
    assert resp.status_code == 403


def test_agent_key_reads_only_its_own_cases(world: World) -> None:
    mine = _create_task(world.client, world.fraud_key, "ak-3")
    theirs = _create_task(world.client, world.payments_key, "ak-4")
    listed = world.client.get("/api/tasks", headers=_bearer(world.fraud_key)).json()
    assert [t["id"] for t in listed] == [mine]
    assert (
        world.client.get(f"/api/tasks/{theirs}", headers=_bearer(world.fraud_key)).status_code
        == 403
    )
    assert (
        world.client.get(
            f"/api/tasks/{mine}/poll?timeout=1", headers=_bearer(world.fraud_key)
        ).status_code
        == 200
    )


def test_agent_key_cannot_decide(world: World) -> None:
    task_id = _create_task(world.client, world.fraud_key, "ak-5")
    resp = world.client.post(
        f"/api/tasks/{task_id}/complete",
        json={"response": {"approved": True}},
        headers=_bearer(world.fraud_key),
    )
    assert resp.status_code == 403


def test_revoked_agent_key_is_rejected(world: World) -> None:
    _login(world.client, "alice@example.com")
    created = world.client.post("/api/projects/fraud/agent-keys", json={"name": "temp"}).json()
    assert created["key"].startswith("ah_ak_")
    assert world.client.delete(f"/api/projects/fraud/agent-keys/{created['id']}").status_code == 204
    world.client.cookies.clear()
    resp = world.client.post("/api/tasks", json=_task_body("ak-6"), headers=_bearer(created["key"]))
    assert resp.status_code == 401


def test_users_cannot_create_cases(world: World) -> None:
    _login(world.client, "alice@example.com")
    assert world.client.post("/api/tasks", json=_task_body("u-1")).status_code == 403


def test_hard_delete_needs_admin_token(world: World) -> None:
    task_id = _create_task(world.client, world.fraud_key, "del-1")
    _login(world.client, "alice@example.com")
    assert world.client.delete(f"/api/tasks/{task_id}").status_code == 403
    world.client.cookies.clear()
    assert world.client.delete(f"/api/tasks/{task_id}", headers=_admin()).status_code == 204


# ─── Routing never crosses projects ──────────────────────────────────


def test_assign_to_member_of_other_project_is_refused(world: World) -> None:
    resp = world.client.post(
        "/api/tasks",
        json=_task_body("rt-1", assign_to={"email": "carol@example.com"}),
        headers=_bearer(world.fraud_key),
    )
    assert resp.status_code == 422
    assert resp.json()["error"] == "ASSIGNEE_NOT_FOUND"


# ─── Case visibility follows the matrix ──────────────────────────────


def test_reviewer_sees_only_assigned_cases_and_decides_them(world: World) -> None:
    mine = _create_task(
        world.client, world.fraud_key, "rv-1", assign_to={"email": "bob@example.com"}
    )
    other = _create_task(world.client, world.fraud_key, "rv-2")
    _login(world.client, "bob@example.com")
    ids = {t["id"] for t in world.client.get("/api/tasks").json()}
    assert ids == {mine}
    assert world.client.get(f"/api/tasks/{other}").status_code == 403
    resp = world.client.post(f"/api/tasks/{mine}/complete", json={"response": {"ok": True}})
    assert resp.status_code == 200


def test_project_admin_sees_whole_project_only(world: World) -> None:
    fraud_task = _create_task(world.client, world.fraud_key, "pv-1")
    payments_task = _create_task(world.client, world.payments_key, "pv-2")
    _login(world.client, "alice@example.com")
    ids = {t["id"] for t in world.client.get("/api/tasks").json()}
    assert fraud_task in ids
    assert payments_task not in ids
    assert world.client.get(f"/api/tasks/{payments_task}").status_code == 403


def test_removing_member_revokes_their_assigned_case(world: World) -> None:
    task_id = _create_task(
        world.client, world.fraud_key, "rm-1", assign_to={"email": "bob@example.com"}
    )
    _login(world.client, "alice@example.com")
    assert world.client.delete(f"/api/projects/fraud/members/{world.bob.id}").status_code == 204
    _login(world.client, "bob@example.com")
    assert world.client.get(f"/api/tasks/{task_id}").status_code == 403
    resp = world.client.post(f"/api/tasks/{task_id}/complete", json={"response": {"ok": True}})
    assert resp.status_code == 403


def test_platform_auditor_reads_everything_decides_nothing(world: World) -> None:
    _create_user("audit@example.com", auditor=True)
    task_id = _create_task(world.client, world.payments_key, "au-1")
    _login(world.client, "audit@example.com")
    assert world.client.get(f"/api/tasks/{task_id}").status_code == 200
    assert world.client.get(f"/api/tasks/{task_id}/audit").status_code == 200
    resp = world.client.post(f"/api/tasks/{task_id}/complete", json={"response": {"ok": True}})
    assert resp.status_code == 403


def test_stats_count_only_visible_cases(world: World) -> None:
    _create_task(world.client, world.fraud_key, "st-1")
    _create_task(world.client, world.payments_key, "st-2")
    _login(world.client, "alice@example.com")
    totals = world.client.get("/api/stats/tasks").json()["totals"]
    assert sum(totals.values()) == 1


# ─── Member management (Jenkins-style) ───────────────────────────────


def test_project_admin_adds_member_with_preset(world: World) -> None:
    dave = _create_user("dave@example.com")
    _login(world.client, "alice@example.com")
    resp = world.client.put(
        f"/api/projects/fraud/members/{dave.id}",
        json={"preset": "lead", "role": "analyst"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert set(body["permissions"]) == {
        "view_cases",
        "decide_cases",
        "reassign_cases",
        "view_audit",
    }
    assert body["role"] == "analyst"


def test_reviewer_cannot_manage_members(world: World) -> None:
    dave = _create_user("dave@example.com")
    _login(world.client, "bob@example.com")
    resp = world.client.put(f"/api/projects/fraud/members/{dave.id}", json={"preset": "viewer"})
    assert resp.status_code == 403


def test_manager_cannot_grant_what_they_do_not_hold(world: World) -> None:
    dave = _create_user("dave@example.com")
    erin = _create_user("erin@example.com")
    grant(dave.id, [Permission.MANAGE_MEMBERS, Permission.VIEW_CASES], project="fraud")
    _login(world.client, "dave@example.com")
    resp = world.client.put(f"/api/projects/fraud/members/{erin.id}", json={"preset": "reviewer"})
    assert resp.status_code == 403
    assert resp.json()["error"] == "PERMISSION_ESCALATION"
    ok = world.client.put(f"/api/projects/fraud/members/{erin.id}", json={"preset": "viewer"})
    assert ok.status_code == 200


def test_last_manager_cannot_leave(world: World) -> None:
    _login(world.client, "alice@example.com")
    resp = world.client.delete(f"/api/projects/fraud/members/{world.alice.id}")
    assert resp.status_code == 409


def test_member_changes_are_access_logged(world: World) -> None:
    dave = _create_user("dave@example.com")
    _login(world.client, "alice@example.com")
    world.client.put(f"/api/projects/fraud/members/{dave.id}", json={"preset": "viewer"})
    entries = world.client.get("/api/projects/fraud/access-log").json()
    added = [e for e in entries if e["target_user_id"] == dave.id]
    assert added and added[0]["action"] == "member_added"
    assert added[0]["actor_user_id"] == world.alice.id
    # Names are resolved for display, so the log doesn't read as hex ids.
    assert added[0]["target_label"] in (dave.display_name, "dave@example.com")
    assert added[0]["target_label"]
    assert added[0]["actor_label"] in (world.alice.display_name, "alice@example.com")
    _login(world.client, "bob@example.com")
    assert world.client.get("/api/projects/fraud/access-log").status_code == 403


def test_me_lists_projects_and_permissions(world: World) -> None:
    _login(world.client, "bob@example.com")
    me = world.client.get("/api/auth/me").json()
    assert [(p["slug"], p["permissions"]) for p in me["projects"]] == [("fraud", ["decide_cases"])]
