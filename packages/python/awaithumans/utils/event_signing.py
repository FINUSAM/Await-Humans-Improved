"""Signatures for project webhook subscriptions (decision records).

Each subscription has its own secret (`whsec_...`, shown once when the
subscription is created). The signature is plain
HMAC-SHA256(secret, raw body), sent as `X-Awaithumans-Signature:
sha256=<hex>` — no key derivation, so a receiver in any language can
check it with its standard library.

Standard library only: the lightweight SDK install (httpx + pydantic)
can verify events.
"""

from __future__ import annotations

import hashlib
import hmac


def sign_event(secret: str, body: bytes) -> str:
    """The `sha256=<hex>` header value for `body` under `secret`."""
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def verify_event_signature(*, secret: str, body: bytes, signature: str | None) -> bool:
    """Constant-time check of a decision-record webhook.

    `body` must be the raw request bytes, before any JSON parsing.
    Accepts the header with or without the `sha256=` prefix; a missing
    signature or secret fails closed."""
    if not signature or not secret:
        return False
    supplied = signature if signature.startswith("sha256=") else f"sha256={signature}"
    return hmac.compare_digest(supplied, sign_event(secret, body))
