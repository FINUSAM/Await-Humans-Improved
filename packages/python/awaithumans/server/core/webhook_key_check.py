"""Boot-time configuration of the webhook-signing key.

`utils/webhook_signing.py` reads its keys from `os.environ` (it must
stay importable in callback receivers that don't install the
`[server]` extra). The server, however, also accepts config from a
`.env` file via `Settings`. This module bridges the two: it copies the
relevant Settings values into the process environment, validates them,
and warns when the server is still on the legacy path where webhook
receivers have to hold PAYLOAD_KEY.
"""

from __future__ import annotations

import logging
import os

from awaithumans.server.core.config import settings
from awaithumans.utils import webhook_signing
from awaithumans.utils.constants import (
    PAYLOAD_KEY_ENV,
    WEBHOOK_SECRET_ENV,
    WEBHOOK_SECRET_PREVIOUS_ENV,
)

logger = logging.getLogger("awaithumans.server.core.webhook_key_check")


def configure_webhook_signing() -> None:
    """Sync Settings → os.environ, validate, and flag the legacy path.

    Raises RuntimeError when WEBHOOK_SECRET reuses PAYLOAD_KEY (that
    defeats the separation), and the webhook_signing key errors when a
    configured value is malformed.
    """
    for env_name, value in (
        (WEBHOOK_SECRET_ENV, settings.WEBHOOK_SECRET),
        (WEBHOOK_SECRET_PREVIOUS_ENV, settings.WEBHOOK_SECRET_PREVIOUS),
        (PAYLOAD_KEY_ENV, settings.PAYLOAD_KEY),
    ):
        if value and not os.environ.get(env_name):
            os.environ[env_name] = value

    secret = os.environ.get(WEBHOOK_SECRET_ENV)
    payload_key = os.environ.get(PAYLOAD_KEY_ENV)
    if secret and secret == payload_key:
        raise RuntimeError(
            f"{WEBHOOK_SECRET_ENV} must differ from {PAYLOAD_KEY_ENV}. Webhook "
            "receivers hold the webhook secret; reusing PAYLOAD_KEY would let "
            "them forge dashboard sessions. Generate a fresh one with: "
            "python -c 'import secrets; print(secrets.token_urlsafe(32))'"
        )

    webhook_signing.reset_cache()
    webhook_signing.validate_configuration()

    if webhook_signing.active_root_env() == PAYLOAD_KEY_ENV:
        logger.warning(
            "%s is not set — outbound webhooks are signed with a key derived "
            "from %s, so every webhook receiver must hold %s (which also signs "
            "dashboard sessions). Set %s to a separate value and give receivers "
            "that instead.",
            WEBHOOK_SECRET_ENV,
            PAYLOAD_KEY_ENV,
            PAYLOAD_KEY_ENV,
            WEBHOOK_SECRET_ENV,
        )
