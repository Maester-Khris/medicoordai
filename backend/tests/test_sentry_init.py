import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
import sentry_sdk
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sentry_sdk.integrations.httpx import HttpxIntegration
from sentry_sdk.transport import Transport

import observability

SECRET_TEXT = "ZZMARKER 12 Example Street, crushing chest pain"


class _Body(BaseModel):
    content: str


def test_init_sentry_leaves_the_httpx_integration_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Geoapify key and the typed address travel in the query string of outbound calls;
    the httpx integration would copy them into breadcrumbs and spans."""
    monkeypatch.setenv("SENTRY_DSN_BACKEND", "https://public@example.invalid/1")
    try:
        observability.init_sentry()
        assert HttpxIntegration.identifier not in sentry_sdk.get_client().integrations
    finally:
        sentry_sdk.get_client().close()


@pytest.fixture()
def sent_events(monkeypatch: pytest.MonkeyPatch):
    """The app's own Sentry settings, with a transport that keeps events in memory: nothing is sent."""
    sent: list[dict] = []

    class Capture(Transport):
        def capture_envelope(self, envelope) -> None:
            for item in envelope.items:
                if item.payload.json is not None:
                    sent.append(item.payload.json)

    real_init = sentry_sdk.init
    monkeypatch.setattr(sentry_sdk, "init", lambda **options: real_init(**options, transport=Capture))
    monkeypatch.setenv("SENTRY_DSN_BACKEND", "http://public@localhost:1/1")
    monkeypatch.setenv("SENTRY_TRACES_SAMPLE_RATE", "1.0")
    observability.init_sentry()
    yield sent
    sentry_sdk.get_client().close()


def _exercise_the_app() -> None:
    app = FastAPI()

    @app.post("/warn")
    async def warn(body: _Body) -> dict:
        sentry_sdk.capture_message("something went wrong", level="warning")
        return {}

    @app.post("/boom")
    async def boom(body: _Body) -> dict:
        typed = body.content  # a local variable holding what the visitor typed
        raise RuntimeError(f"failed after reading {len(typed)} characters")

    @app.get("/nearby")
    async def nearby(lat: float, lng: float, radius_m: int) -> dict:
        sentry_sdk.capture_message("slow query", level="warning")
        return {}

    client = TestClient(app, raise_server_exceptions=False)
    for path in ("/warn", "/boom"):
        client.post(path, json={"content": SECRET_TEXT})
    client.get("/nearby?lat=43.6532111&lng=-79.3832222&radius_m=2000")
    sentry_sdk.flush()


def test_no_event_carries_what_the_visitor_typed(sent_events: list[dict]) -> None:
    _exercise_the_app()
    dumped = json.dumps(sent_events, default=str)
    assert "something went wrong" in dumped and "RuntimeError" in dumped  # the reports still arrive
    assert "ZZMARKER" not in dumped


def test_no_event_carries_coordinates_but_other_parameters_stay(sent_events: list[dict]) -> None:
    _exercise_the_app()
    dumped = json.dumps(sent_events, default=str)
    assert "slow query" in dumped and "radius_m=2000" in dumped
    assert any(e.get("type") == "transaction" for e in sent_events)
    assert "43.6532111" not in dumped and "79.3832222" not in dumped
