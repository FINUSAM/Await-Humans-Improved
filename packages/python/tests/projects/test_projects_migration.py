"""The projects migration moves existing data into the Default project.

Upgrades a SQLite DB to the revision before projects, seeds pre-project
rows, then upgrades to head and checks nobody loses the access they had
(operators keep full access; reviewers can still decide; routing labels
move to the membership) and every case lands in the Default project.
"""

from __future__ import annotations

import sqlite3

from alembic import command
from awaithumans.server.core.config import settings
from awaithumans.server.db.connection import _alembic_config

PRE_PROJECTS = "4c51f4e2d8f9"
PROJECTS = "6d2f0a9c1b7e"


def _seed(db: str) -> None:
    con = sqlite3.connect(db)
    now = "2026-01-01 00:00:00"
    con.executemany(
        "INSERT INTO users (id, email, display_name, role, access_level, pool, is_operator,"
        " active, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        [
            ("u-op", "op@example.com", "Op", None, None, None, 1, 1, now, now),
            ("u-rev", "rev@example.com", "Rev", "analyst", "l2", "fraud", 0, 1, now, now),
            ("u-gone", "gone@example.com", "Gone", None, None, None, 0, 0, now, now),
        ],
    )
    con.execute(
        "INSERT INTO tasks (id, idempotency_key, task, payload, payload_schema, response_schema,"
        " status, verification_attempt, timeout_seconds, redact_payload, created_at, updated_at,"
        " timeout_at, assigned_to_user_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("t-1", "k-1", "Old case", "{}", "{}", "{}", "CREATED", 0, 900, 0, now, now, now, "u-rev"),
    )
    con.commit()
    con.close()


def test_upgrade_moves_existing_data_into_default_project() -> None:
    db = settings.DB_PATH
    cfg = _alembic_config()
    command.upgrade(cfg, PRE_PROJECTS)
    _seed(db)
    command.upgrade(cfg, "head")

    con = sqlite3.connect(db)
    (project_id,) = con.execute("SELECT id FROM projects WHERE slug = 'default'").fetchone()
    assert con.execute("SELECT project_id FROM tasks WHERE id = 't-1'").fetchone() == (project_id,)

    def perms(user_id: str) -> set[str]:
        rows = con.execute(
            "SELECT g.permission FROM project_permission_grants g"
            " JOIN project_memberships m ON m.id = g.membership_id"
            " WHERE m.user_id = ? AND m.project_id = ?",
            (user_id, project_id),
        ).fetchall()
        return {r[0] for r in rows}

    assert perms("u-op") == {
        "view_cases",
        "decide_cases",
        "reassign_cases",
        "cancel_cases",
        "view_audit",
        "manage_agents",
        "configure_project",
        "manage_members",
    }
    assert perms("u-rev") == {"decide_cases"}
    assert perms("u-gone") == set()
    labels = con.execute(
        "SELECT role, access_level, pool FROM project_memberships WHERE user_id = 'u-rev'"
    ).fetchone()
    assert labels == ("analyst", "l2", "fraud")
    logged = con.execute(
        "SELECT COUNT(*) FROM access_log_entries WHERE actor_kind = 'migration'"
    ).fetchone()
    assert logged == (2,)
    con.close()


def test_downgrade_round_trips() -> None:
    cfg = _alembic_config()
    command.upgrade(cfg, "head")
    command.downgrade(cfg, PRE_PROJECTS)
    con = sqlite3.connect(settings.DB_PATH)
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "projects" not in tables
    assert "project_id" not in {r[1] for r in con.execute("PRAGMA table_info(tasks)")}
    con.close()
    command.upgrade(cfg, "head")
