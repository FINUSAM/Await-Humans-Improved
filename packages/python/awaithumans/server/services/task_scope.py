"""Task visibility scope for list/aggregate queries.

Built by `core/task_auth.task_list_scope` from the caller; applied by
the services so every list and stats query filters the same way.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, TypeVar

from sqlalchemy import false, or_, select

from awaithumans.server.db.models import Task, TaskApproval

Q = TypeVar("Q", bound=Any)


@dataclass(frozen=True)
class TaskScope:
    """`unrestricted` → everything. Otherwise a task is visible if its
    project is in `project_ids` OR it's assigned to `assigned_user_id`.
    `agent_key_id` additionally pins agent callers to their own cases."""

    unrestricted: bool = False
    project_ids: tuple[str, ...] = ()
    assigned_user_id: str | None = None
    # Also show cases waiting on this user's approval.
    approver_user_id: str | None = None
    agent_key_id: str | None = None


def apply_scope(query: Q, scope: TaskScope | None) -> Q:
    """Add the scope's WHERE clauses to a select over `Task`.

    `None` is treated as unrestricted for internal callers (schedulers,
    tests); routes always pass a real scope."""
    if scope is None or scope.unrestricted:
        return query
    conditions = []
    if scope.project_ids:
        conditions.append(Task.project_id.in_(scope.project_ids))  # type: ignore[union-attr]
    if scope.assigned_user_id is not None:
        conditions.append(Task.assigned_to_user_id == scope.assigned_user_id)
    if scope.approver_user_id is not None:
        conditions.append(
            Task.id.in_(  # type: ignore[attr-defined]
                select(TaskApproval.task_id).where(
                    TaskApproval.user_id == scope.approver_user_id,
                    TaskApproval.verdict == "pending",
                )
            )
        )
    query = query.where(or_(*conditions)) if conditions else query.where(false())
    if scope.agent_key_id is not None:
        query = query.where(Task.created_by_agent_key_id == scope.agent_key_id)
    return query
