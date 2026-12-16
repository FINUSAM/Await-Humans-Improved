"""Fixtures shared across the whole test suite."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from awaithumans.server.core.config import settings


@pytest.fixture
def legacy_channel_decisions() -> Iterator[None]:
    """Turn off `DECISIONS_DASHBOARD_ONLY` for one test.

    This fork decides cases only in the dashboard by default. The
    upstream channel behaviour (Slack modals, email magic links,
    sign-in-by-link handoffs, embedded submit) still exists behind the
    setting, and its tests opt in with
    `pytestmark = pytest.mark.usefixtures("legacy_channel_decisions")`.
    """
    original = settings.DECISIONS_DASHBOARD_ONLY
    settings.DECISIONS_DASHBOARD_ONLY = False
    try:
        yield
    finally:
        settings.DECISIONS_DASHBOARD_ONLY = original
