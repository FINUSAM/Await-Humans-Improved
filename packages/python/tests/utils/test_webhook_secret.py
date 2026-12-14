"""Dedicated webhook-signing secret, legacy fallback, and rotation.

Webhook receivers run outside the server. They must be able to verify
signatures without holding PAYLOAD_KEY, which also roots dashboard
session cookies and at-rest encryption.
"""

from __future__ import annotations

import secrets
from collections.abc import Iterator

import pytest

from awaithumans.utils import webhook_signing
from awaithumans.utils.constants import (
    PAYLOAD_KEY_ENV,
    WEBHOOK_SECRET_ENV,
    WEBHOOK_SECRET_PREVIOUS_ENV,
)

BODY = b'{"task_id":"t_1","status":"completed"}'

# Cross-language test vector — the TS adapter tests assert the same
# value, proving both sides derive the identical HKDF key.
VECTOR_SECRET = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8"
VECTOR_SIGNATURE = "sha256=5cfd277782f7fbdd113c263b86f3c30ac23cddd84a293e215357e8af21149526"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for name in (WEBHOOK_SECRET_ENV, WEBHOOK_SECRET_PREVIOUS_ENV, PAYLOAD_KEY_ENV):
        monkeypatch.delenv(name, raising=False)
    webhook_signing.reset_cache()
    yield
    webhook_signing.reset_cache()


def _key() -> str:
    return secrets.token_urlsafe(32)


def _sign_with(monkeypatch: pytest.MonkeyPatch, secret: str) -> str:
    monkeypatch.setenv(WEBHOOK_SECRET_ENV, secret)
    webhook_signing.reset_cache()
    return webhook_signing.sign_body(BODY)


def test_known_vector(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _sign_with(monkeypatch, VECTOR_SECRET) == VECTOR_SIGNATURE


def test_webhook_secret_takes_precedence_over_payload_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload_key, secret = _key(), _key()
    monkeypatch.setenv(PAYLOAD_KEY_ENV, payload_key)
    signed = _sign_with(monkeypatch, secret)

    # A receiver holding ONLY the webhook secret verifies it…
    monkeypatch.delenv(PAYLOAD_KEY_ENV)
    webhook_signing.reset_cache()
    assert webhook_signing.verify_signature(body=BODY, signature=signed)
    assert webhook_signing.active_root_env() == WEBHOOK_SECRET_ENV

    # …and one holding only PAYLOAD_KEY does not.
    monkeypatch.delenv(WEBHOOK_SECRET_ENV)
    monkeypatch.setenv(PAYLOAD_KEY_ENV, payload_key)
    webhook_signing.reset_cache()
    assert not webhook_signing.verify_signature(body=BODY, signature=signed)


def test_legacy_fallback_matches_old_derivation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without WEBHOOK_SECRET, signatures are exactly what they were
    before (HKDF over PAYLOAD_KEY), so existing receivers keep working."""
    key = _key()
    monkeypatch.setenv(PAYLOAD_KEY_ENV, key)
    webhook_signing.reset_cache()
    legacy = webhook_signing.sign_body(BODY)
    assert webhook_signing.active_root_env() == PAYLOAD_KEY_ENV

    monkeypatch.delenv(PAYLOAD_KEY_ENV)
    assert _sign_with(monkeypatch, key) == legacy


def test_previous_secret_verifies_but_never_signs(monkeypatch: pytest.MonkeyPatch) -> None:
    old, new = _key(), _key()
    signed_with_old = _sign_with(monkeypatch, old)

    monkeypatch.setenv(WEBHOOK_SECRET_ENV, new)
    monkeypatch.setenv(WEBHOOK_SECRET_PREVIOUS_ENV, old)
    webhook_signing.reset_cache()

    assert webhook_signing.verify_signature(body=BODY, signature=signed_with_old)
    assert webhook_signing.sign_body(BODY) != signed_with_old
    assert webhook_signing.verify_signature(body=BODY, signature=webhook_signing.sign_body(BODY))


def test_previous_secret_removed_stops_verifying(monkeypatch: pytest.MonkeyPatch) -> None:
    old, new = _key(), _key()
    signed_with_old = _sign_with(monkeypatch, old)
    _sign_with(monkeypatch, new)
    assert not webhook_signing.verify_signature(body=BODY, signature=signed_with_old)


def test_unprefixed_and_wrong_signatures(monkeypatch: pytest.MonkeyPatch) -> None:
    signed = _sign_with(monkeypatch, _key())
    assert webhook_signing.verify_signature(body=BODY, signature=signed.removeprefix("sha256="))
    assert not webhook_signing.verify_signature(body=BODY + b" ", signature=signed)
    assert not webhook_signing.verify_signature(body=BODY, signature=None)
    assert not webhook_signing.verify_signature(body=BODY, signature="")


def test_malformed_previous_fails_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(WEBHOOK_SECRET_ENV, _key())
    monkeypatch.setenv(WEBHOOK_SECRET_PREVIOUS_ENV, "too-short")
    webhook_signing.reset_cache()
    with pytest.raises(webhook_signing.PayloadKeyInvalidError, match=WEBHOOK_SECRET_PREVIOUS_ENV):
        webhook_signing.validate_configuration()


def test_missing_everything_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(webhook_signing.PayloadKeyMissingError):
        webhook_signing.validate_configuration()
