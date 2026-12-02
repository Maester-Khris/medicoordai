import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from models import GeocodeResult
from routers import geocode as geocode_router
from services.geocode import GeocodeFailure

TEXT = "77 Secret Lane"
RESULT = GeocodeResult(lat=43.6525, lng=-79.3841, label="100 Queen St W, Toronto, ON")


@pytest.fixture(autouse=True)
def enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOOKUP_ENABLED", "true")


@pytest.fixture()
def deps():
    with patch.object(geocode_router.geocode_service, "geocode", new=AsyncMock(return_value=(RESULT, False))) as svc, \
         patch.object(geocode_router, "check_rate_limit", return_value=None) as limit, \
         patch.object(geocode_router.lookup_events, "record") as record:
        yield svc, limit, record


def client() -> TestClient:
    app = FastAPI()
    app.include_router(geocode_router.router)
    return TestClient(app)


def post(text: str = TEXT):
    return client().post("/geocode", json={"text": text})


def test_flag_off_gives_404_disabled_and_no_service_call(deps, monkeypatch: pytest.MonkeyPatch) -> None:
    svc, limit, record = deps
    monkeypatch.setenv("LOOKUP_ENABLED", "false")
    res = post()
    assert res.status_code == 404 and res.json() == {"code": "disabled"}
    svc.assert_not_called()
    limit.assert_not_called()
    record.assert_not_called()


@pytest.mark.parametrize("text", ["", "x" * 121])
def test_invalid_text_gives_422(deps, text: str) -> None:
    assert post(text).status_code == 422
    deps[0].assert_not_called()


def test_punctuation_only_text_gives_422_and_records_nothing(deps) -> None:
    svc, _, record = deps
    svc.side_effect = ValueError("empty")
    assert post("?!.").status_code == 422
    record.assert_not_called()


def test_over_limit_gives_429_busy_with_retry_after_no_service_call_and_no_event(deps) -> None:
    svc, limit, record = deps
    limit.return_value = 37
    res = post()
    assert res.status_code == 429
    assert res.json() == {"code": "busy", "retry_after": 37}
    assert res.headers["Retry-After"] == "37"
    svc.assert_not_called()
    # A blocked request must not cost a database write, or a flood past the limit loads Postgres.
    record.assert_not_called()


def test_rate_limit_is_checked_by_ip_only_in_the_lookup_bucket(deps) -> None:
    _, limit, _ = deps
    post()
    args, kwargs = limit.call_args
    assert args[0] is None and kwargs == {"bucket": "lookup"}


def test_success_returns_the_body_and_records_resolved(deps) -> None:
    _, _, record = deps
    res = post()
    assert res.status_code == 200
    assert res.json() == {"lat": 43.6525, "lng": -79.3841, "label": "100 Queen St W, Toronto, ON"}
    assert record.call_args.args[1] == "resolved"


def test_cache_hit_records_cache_hit(deps) -> None:
    svc, _, record = deps
    svc.return_value = (RESULT, True)
    assert post().status_code == 200
    assert record.call_args.args[1] == "cache_hit"


@pytest.mark.parametrize("code,status,outcome", [
    ("not_found", 404, "not_found"),
    ("daily_cap", 429, "daily_cap"),
    ("unavailable", 503, None),
])
def test_each_failure_maps_to_its_status_and_outcome(deps, code: str, status: int, outcome: str | None) -> None:
    svc, _, record = deps
    svc.side_effect = GeocodeFailure(code)
    res = post()
    assert res.status_code == status and res.json() == {"code": code}
    if outcome is None:
        record.assert_not_called()
    else:
        assert record.call_args.args[1] == outcome


def test_no_actor_or_guest_header_is_required(deps) -> None:
    assert client().post("/geocode", json={"text": TEXT}).status_code == 200


def test_query_text_never_reaches_record_or_logs(deps, caplog: pytest.LogCaptureFixture) -> None:
    _, _, record = deps
    caplog.set_level("DEBUG")
    post()
    assert TEXT.lower() not in caplog.text.lower()
    for call in record.call_args_list:
        assert TEXT not in " ".join(str(a) for a in (*call.args, *call.kwargs.values()))
