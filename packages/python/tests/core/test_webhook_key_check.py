"""Server boot check for the webhook-signing secret."""

from __future__ import annotations

import logging
import os
import secrets
from collections.abc import Iterator

import pytest

from awaithumans.server.core import webhook_key_check
from awaithumans.server.core.config import settings
from awaithumans.utils import webhook_signing
from awaithumans.utils.constants import (
    PAYLOAD_KEY_ENV,
    WEBHOOK_SECRET_ENV,
    WEBHOOK_SECRET_PREVIOUS_ENV,
)

_NAMES = (WEBHOOK_SECRET_ENV, WEBHOOK_SECRET_PREVIOUS_ENV, PAYLOAD_KEY_ENV)


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # configure_webhook_signing() writes os.environ directly, which
    # monkeypatch can't undo — snapshot and restore by hand.
    original = {name: os.environ.pop(name, None) for name in _NAMES}
    monkeypatch.setattr(settings, "WEBHOOK_SECRET", None)
    monkeypatch.setattr(settings, "WEBHOOK_SECRET_PREVIOUS", None)
    monkeypatch.setattr(settings, "PAYLOAD_KEY", secrets.token_urlsafe(32))
    yield
    for name, value in original.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value
    webhook_signing.reset_cache()


def test_settings_value_reaches_signing_module(monkeypatch: pytest.MonkeyPatch) -> None:
    """A secret configured only via `.env` (Settings) must still be the
    one the env-reading signing module uses."""
    secret = secrets.token_urlsafe(32)
    monkeypatch.setattr(settings, "WEBHOOK_SECRET", secret)
    webhook_key_check.configure_webhook_signing()
    assert webhook_signing.active_root_env() == WEBHOOK_SECRET_ENV


def test_reusing_payload_key_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "WEBHOOK_SECRET", settings.PAYLOAD_KEY)
    with pytest.raises(RuntimeError, match="must differ"):
        webhook_key_check.configure_webhook_signing()


def test_legacy_path_warns(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="awaithumans.server.core.webhook_key_check"):
        webhook_key_check.configure_webhook_signing()
    assert WEBHOOK_SECRET_ENV in caplog.text


def test_separate_secret_does_not_warn(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(settings, "WEBHOOK_SECRET", secrets.token_urlsafe(32))
    with caplog.at_level(logging.WARNING, logger="awaithumans.server.core.webhook_key_check"):
        webhook_key_check.configure_webhook_signing()
    assert caplog.text == ""


def test_malformed_secret_fails_boot(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "WEBHOOK_SECRET", "not-a-32-byte-key")
    with pytest.raises(webhook_signing.PayloadKeyInvalidError):
        webhook_key_check.configure_webhook_signing()
