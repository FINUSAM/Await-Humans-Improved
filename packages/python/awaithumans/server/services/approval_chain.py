"""Approval-chain rules that need no database: validation and fingerprints.

Fingerprints let the agent prove that what it executes is what every
approver approved. They are SHA-256 over canonical JSON (sorted keys,
no whitespace, UTF-8):

    action_fingerprint   = sha256(canonical(action))
    decision_fingerprint = sha256(canonical({"action": action, "response": response}))

An agent recomputes `decision_fingerprint` from the `action` it sent and
the `response` it received, and checks it against every approval.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from pydantic import ValidationError

from awaithumans.server.services.exceptions import InvalidApprovalChainError
from awaithumans.types import ApprovalStage
from awaithumans.utils.constants import MAX_APPROVAL_STAGES, MAX_APPROVALS_PER_STAGE


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _sha256(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def action_fingerprint(action: dict[str, Any] | None) -> str | None:
    return None if action is None else _sha256(action)


def decision_fingerprint(action: dict[str, Any] | None, response: dict[str, Any] | None) -> str:
    return _sha256({"action": action, "response": response})


def normalize_chain(raw: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
    """Validate the agent's review stages; [] and None both mean "no chain"."""
    if not raw:
        return None
    if len(raw) > MAX_APPROVAL_STAGES:
        raise InvalidApprovalChainError(
            f"At most {MAX_APPROVAL_STAGES} review stages are allowed; got {len(raw)}."
        )
    stages: list[dict[str, Any]] = []
    for i, item in enumerate(raw, start=1):
        try:
            stage = ApprovalStage.model_validate(item)
        except ValidationError as exc:
            raise InvalidApprovalChainError(f"Stage {i}: {exc.errors()[0]['msg']}") from exc
        if stage.required > MAX_APPROVALS_PER_STAGE:
            raise InvalidApprovalChainError(
                f"Stage {i} asks for {stage.required} approvers; "
                f"the most per stage is {MAX_APPROVALS_PER_STAGE}."
            )
        if stage.emails is not None:
            stage.emails = sorted({e.strip().lower() for e in stage.emails if e.strip()})
            if len(stage.emails) < stage.required:
                raise InvalidApprovalChainError(
                    f"Stage {i} needs {stage.required} approvers but names "
                    f"only {len(stage.emails)} people."
                )
        stages.append(stage.model_dump(exclude_none=True))
    return stages


def total_approvers(chain: list[dict[str, Any]] | None) -> int:
    """People a case needs: the analyst plus every review slot."""
    return 1 + sum(int(s.get("required", 1)) for s in chain or [])


def stage_label(chain: list[dict[str, Any]] | None, stage: int) -> str:
    if stage == 0:
        return "Decision"
    spec = (chain or [])[stage - 1]
    return str(spec.get("name") or f"Approval {stage}")
