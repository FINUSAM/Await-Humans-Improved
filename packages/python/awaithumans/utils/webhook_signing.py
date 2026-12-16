"""HMAC signing for outbound webhooks.

Lives in `utils/` rather than `server/services/` so the durable
adapters (Temporal, LangGraph) can verify callback signatures
WITHOUT pulling in the full `[server]` extra (FastAPI, SQLModel,
slack-sdk, etc.) — see PR #71. The previous home transitively
imported half the server package via `from awaithumans.server.db.models
import Task`, which meant a Temporal callback receiver hit
`ModuleNotFoundError: cryptography` (and several others) on the
first webhook.

What this module does:

  - Derive a 32-byte HMAC key via HKDF-SHA256 (channel-scoped salt +
    info) from a dedicated root, `AWAITHUMANS_WEBHOOK_SECRET`.
    Webhook receivers run outside the server, so they must not hold
    `AWAITHUMANS_PAYLOAD_KEY` — that key also roots session cookies
    and at-rest encryption, so a receiver holding it could forge a
    reviewer's dashboard session. When WEBHOOK_SECRET is unset we fall
    back to PAYLOAD_KEY (legacy behaviour; the server warns at boot).
  - Accept `AWAITHUMANS_WEBHOOK_SECRET_PREVIOUS` on verify only, so
    the secret can be rotated without breaking in-flight retries.
  - Sign a request body to produce the `sha256=<hex>` value of the
    `X-Awaithumans-Signature` header.
  - Verify an incoming signature with constant-time comparison,
    tolerating a header value with or without the `sha256=` prefix
    (some routing layers strip it).

Cross-language compat is the source of truth: the TS adapters do the
SAME HKDF derivation in `signBody` / `verifySignature`, so a Python
server can ship a webhook to a TS receiver and vice versa.

Dependencies: `cryptography` (HKDF). NOT `awaithumans.server.*` —
the import surface is intentionally tiny.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
from functools import lru_cache

from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from awaithumans.utils.constants import (
    HMAC_SHA256_DIGEST_BYTES,
    PAYLOAD_KEY_ENV,
    WEBHOOK_HKDF_INFO,
    WEBHOOK_HKDF_SALT,
    WEBHOOK_SECRET_ENV,
    WEBHOOK_SECRET_PREVIOUS_ENV,
)


class PayloadKeyMissingError(RuntimeError):
    """Raised when neither AWAITHUMANS_WEBHOOK_SECRET nor the legacy
    AWAITHUMANS_PAYLOAD_KEY fallback is set.

    Distinct error class so callers can choose to surface a clearer
    "the webhook receiver isn't configured" message instead of a
    generic 500."""


class PayloadKeyInvalidError(RuntimeError):
    """Raised when the webhook root (WEBHOOK_SECRET, its _PREVIOUS, or
    the PAYLOAD_KEY fallback) is set but not a valid 32-byte base64
    value. Most often a copy-paste truncation."""


def _decode_payload_key(raw: str, env_name: str = PAYLOAD_KEY_ENV) -> bytes:
    """Accept urlsafe-base64 or standard base64, with or without
    padding. Mirrors `server.core.encryption.get_key` exactly so
    a single PAYLOAD_KEY produces the same bytes whether it's used
    for AES at the storage layer or HKDF here."""
    padded = raw + "=" * (-len(raw) % 4)
    decoded: bytes | None = None
    try:
        decoded = base64.urlsafe_b64decode(padded)
    except Exception:  # noqa: BLE001
        try:
            decoded = base64.b64decode(padded, validate=True)
        except Exception:  # noqa: BLE001
            decoded = None
    if decoded is None:
        raise PayloadKeyInvalidError(
            f"{env_name} is not valid base64. "
            "Regenerate with: python -c 'import secrets; print(secrets.token_urlsafe(32))'"
        )
    if len(decoded) != HMAC_SHA256_DIGEST_BYTES:
        raise PayloadKeyInvalidError(
            f"{env_name} must decode to {HMAC_SHA256_DIGEST_BYTES} "
            f"bytes; got {len(decoded)}. Generate with: "
            "python -c 'import secrets; print(secrets.token_urlsafe(32))'"
        )
    return decoded


def active_root_env() -> str | None:
    """Which env var currently roots webhook signing, or None if neither
    is set. Lets the server's boot check and `awaithumans doctor` tell
    the operator whether they're still on the legacy PAYLOAD_KEY path."""
    if os.environ.get(WEBHOOK_SECRET_ENV):
        return WEBHOOK_SECRET_ENV
    if os.environ.get(PAYLOAD_KEY_ENV):
        return PAYLOAD_KEY_ENV
    return None


@lru_cache(maxsize=1)
def _root_key() -> bytes:
    """Resolve and validate the webhook root key once per process.

    Prefers AWAITHUMANS_WEBHOOK_SECRET; falls back to PAYLOAD_KEY.
    Reads directly from `os.environ` so the utils module stays free
    of the server's `pydantic-settings` dependency. Tests can
    monkeypatch `os.environ` and call `reset_cache()`."""
    env_name = active_root_env()
    if env_name is None:
        raise PayloadKeyMissingError(
            f"{WEBHOOK_SECRET_ENV} is not set. The awaithumans server AND "
            "any callback receiver verifying webhooks need the same "
            "value. Generate with:\n"
            "  python -c 'import secrets; print(secrets.token_urlsafe(32))'"
        )
    return _decode_payload_key(os.environ[env_name], env_name)


def _derive(root: bytes) -> bytes:
    """HKDF-SHA256 over a root key, channel-scoped to webhooks.

    Bumping `WEBHOOK_HKDF_INFO` is a versioned breaking change — old
    signatures stop verifying, callers must migrate. The TS adapters
    mirror these parameters exactly."""
    return HKDF(
        algorithm=SHA256(),
        length=HMAC_SHA256_DIGEST_BYTES,
        salt=WEBHOOK_HKDF_SALT,
        info=WEBHOOK_HKDF_INFO,
    ).derive(root)


@lru_cache(maxsize=1)
def _hmac_key() -> bytes:
    return _derive(_root_key())


@lru_cache(maxsize=1)
def _previous_hmac_key() -> bytes | None:
    """Verify-only key from WEBHOOK_SECRET_PREVIOUS, or None."""
    raw = os.environ.get(WEBHOOK_SECRET_PREVIOUS_ENV)
    if not raw:
        return None
    return _derive(_decode_payload_key(raw, WEBHOOK_SECRET_PREVIOUS_ENV))


def reset_cache() -> None:
    """Drop cached keys — used by tests that swap the env vars.
    Without this, a fixture that mutates the env var sees stale
    bytes from the first test that ran in the process."""
    _root_key.cache_clear()
    _hmac_key.cache_clear()
    _previous_hmac_key.cache_clear()


def validate_configuration() -> None:
    """Resolve every configured webhook key now, raising on a missing or
    malformed value. Called at server boot so a bad secret fails the
    deploy instead of the first webhook."""
    _hmac_key()
    _previous_hmac_key()


def _signature_with(key: bytes, body: bytes) -> str:
    return "sha256=" + hmac.new(key, body, hashlib.sha256).hexdigest()


def sign_body(body: bytes) -> str:
    """Compute the `sha256=<hex>` signature header value.

    Public so callback handlers in the SDK adapters (and the docs
    examples) can produce signatures the same way the awaithumans
    server does. Receivers should use `verify_signature` instead —
    constant-time and tolerant of the optional `sha256=` prefix."""
    return _signature_with(_hmac_key(), body)


def verify_signature(*, body: bytes, signature: str | None) -> bool:
    """Constant-time check of the `X-Awaithumans-Signature` header.

    Used by the SDK adapters' callback handlers (Temporal, LangGraph)
    to verify incoming webhook bodies before signalling a workflow.
    `signature` is the header value as received (may include the
    `sha256=` prefix or just be the hex digest). Both shapes are
    accepted; missing/empty signatures fail closed. Signatures made
    with WEBHOOK_SECRET_PREVIOUS are also accepted during rotation.
    """
    if not signature:
        return False
    # Tolerate header-value-without-prefix (some routing layers strip).
    supplied = signature if signature.startswith("sha256=") else f"sha256={signature}"
    keys = [_hmac_key()]
    previous = _previous_hmac_key()
    if previous is not None:
        keys.append(previous)
    # Evaluate every candidate (no short-circuit) so timing doesn't
    # reveal which key matched.
    matches = [hmac.compare_digest(supplied, _signature_with(k, body)) for k in keys]
    return any(matches)
