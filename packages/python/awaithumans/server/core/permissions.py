"""Project permission catalogue — the columns of the access matrix.

Jenkins-style project-based matrix authorisation: each user is granted
an explicit set of permissions per project. Nothing is inherited from
the platform-admin flag — a platform admin who wants to see a project's
cases must grant themselves `view_cases` there, and that grant is
written to the project's access log like any other.

Presets are conveniences for the dashboard and CLI; what's stored is
always the expanded set of permissions.
"""

from __future__ import annotations

import enum


class Permission(str, enum.Enum):
    VIEW_CASES = "view_cases"
    """See every case in the project (assignees always see their own)."""

    DECIDE_CASES = "decide_cases"
    """Be routed cases, claim unassigned ones, and submit decisions."""

    REASSIGN_CASES = "reassign_cases"
    """Move a case to another eligible member."""

    CANCEL_CASES = "cancel_cases"
    """Withdraw an open case."""

    VIEW_AUDIT = "view_audit"
    """Read the decision trail and the project's access log."""

    MANAGE_AGENTS = "manage_agents"
    """Create and revoke the project's agent keys."""

    CONFIGURE_PROJECT = "configure_project"
    """Edit project settings (name, description; later: approval policy)."""

    MANAGE_MEMBERS = "manage_members"
    """Add/remove members and grant permissions they themselves hold."""


ALL_PERMISSIONS: frozenset[Permission] = frozenset(Permission)


class Preset(str, enum.Enum):
    VIEWER = "viewer"
    REVIEWER = "reviewer"
    LEAD = "lead"
    PROJECT_ADMIN = "project_admin"


PRESETS: dict[Preset, frozenset[Permission]] = {
    Preset.VIEWER: frozenset({Permission.VIEW_CASES}),
    Preset.REVIEWER: frozenset({Permission.DECIDE_CASES}),
    Preset.LEAD: frozenset(
        {
            Permission.VIEW_CASES,
            Permission.DECIDE_CASES,
            Permission.REASSIGN_CASES,
            Permission.VIEW_AUDIT,
        }
    ),
    Preset.PROJECT_ADMIN: ALL_PERMISSIONS,
}


def parse_permissions(values: list[str]) -> frozenset[Permission]:
    """Validate raw permission strings. Raises ValueError on an unknown one."""
    return frozenset(Permission(v) for v in values)


def sorted_values(perms: frozenset[Permission]) -> list[str]:
    """Stable wire/log representation."""
    return sorted(p.value for p in perms)
