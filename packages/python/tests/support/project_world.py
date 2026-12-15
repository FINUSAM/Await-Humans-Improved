"""The project world used by the project / decision-rule tests.

Cast:
  operator — platform admin (creates projects) with NO project grants
  alice    — fraud project admin (every permission)
  bob      — fraud reviewer (decide_cases only)
  carol    — payments project admin
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient

from awaithumans.server.app import create_app
from awaithumans.server.core.config import settings
from awaithumans.server.core.permissions import Preset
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
