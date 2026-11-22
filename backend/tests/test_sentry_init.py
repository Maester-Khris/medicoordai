import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
import sentry_sdk
from sentry_sdk.integrations.httpx import HttpxIntegration

import observability


def test_init_sentry_leaves_the_httpx_integration_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Geoapify key and the typed address travel in the query string of outbound calls;
    the httpx integration would copy them into breadcrumbs and spans."""
    monkeypatch.setenv("SENTRY_DSN_BACKEND", "https://public@example.invalid/1")
    try:
        observability.init_sentry()
        assert HttpxIntegration.identifier not in sentry_sdk.get_client().integrations
    finally:
        sentry_sdk.get_client().close()
