"""D5 group 2 gate (spec section 6, option A): /routes treats a walking-only bus route as no route."""
import logging
import os
import sys
from functools import partial
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from middleware.auth import get_actor
from observability import _registry
from routers import routes
from services import geoapify_limiter, routing, travel_time

KEY = "test-key-do-not-log"
ORIGIN = {"lat": 43.7000, "lng": -79.4000}
TRANSIT_FAC = {"id": "t", "lat": 43.7100, "lng": -79.4000}
WALK_FAC = {"id": "w", "lat": 43.7200, "lng": -79.4000}
LINE = {"type": "LineString", "coordinates": [[-79.40, 43.70], [-79.40, 43.71]]}
OLD_KEYS = {"facility_id", "eta_minutes", "distance_km", "geometry"}


def _body(step_types: list[str]) -> dict:
    steps = [{"instruction": {"type": t}} for t in step_types]
    return {"features": [{"properties": {"time": 840, "distance": 2300, "legs": [{"steps": steps}]}, "geometry": LINE}]}


TRANSIT = _body(["StartAt", "Transit", "DestinationReached"])
WALKING = _body(["StartAt", "Straight", "DestinationReached"])


def _handler(request: httpx.Request) -> httpx.Response:
    # Facility "w" (lat 43.72) gets the walking-only answer, every other facility a transit one.
    return httpx.Response(200, json=WALKING if "43.72" in request.url.params["waypoints"] else TRANSIT)


TRANSPORT = httpx.MockTransport(_handler)


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("GEOAPIFY_API_KEY", KEY)
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.delenv("GEOAPIFY_RATE_PER_SECOND", raising=False)
    geoapify_limiter.reset_for_tests()
    travel_time.clear()
    yield
    geoapify_limiter.reset_for_tests()
    travel_time.clear()


def _no_route_count() -> float:
    return _registry.get_sample_value(
        "routing_call_duration_seconds_count", {"mode": "bus", "outcome": "no_route"}
    ) or 0.0


@pytest.mark.asyncio
async def test_walking_only_bus_route_is_no_route_and_others_are_kept(caplog: pytest.LogCaptureFixture) -> None:
    before = _no_route_count()
    with caplog.at_level(logging.WARNING):
        out = await routing.routes_for(ORIGIN, [TRANSIT_FAC, WALK_FAC], "bus", transport=TRANSPORT)
    by = {r["facility_id"]: r for r in out}
    assert by["w"] == {"facility_id": "w", **routing.NO_ROUTE}
    assert by["t"]["eta_minutes"] == 14 and by["t"]["geometry"]
    assert all(set(r) == OLD_KEYS for r in out)  # transit_step never leaves routing
    assert _no_route_count() == before + 1
    failures = [r for r in caplog.records if r.getMessage() == "routing_candidate_failed"]
    assert [getattr(r, "error_type", None) for r in failures] == ["NoTransitStep"]
    text = caplog.text + " ".join(str(vars(r)) for r in caplog.records)
    assert KEY not in text and "43.72" not in text and "-79.4" not in text


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["car", "walk"])
async def test_other_modes_are_unchanged_by_the_check(mode: str) -> None:
    out = await routing.routes_for(ORIGIN, [WALK_FAC], mode, transport=TRANSPORT)
    assert out[0]["eta_minutes"] == 14 and set(out[0]) == OLD_KEYS


class _Guest:
    id = "3f2b1c9e-8a47-4d1e-9c55-0a1b2c3d4e5f"
    email = None
    is_guest = True


def _post(facility_ids: list[str]) -> httpx.Response:
    app = FastAPI()
    app.dependency_overrides[get_actor] = lambda: _Guest()
    app.include_router(routes.router)
    real = routing.routes_for
    with patch.object(routes, "get_cached_facilities", return_value=([TRANSIT_FAC, WALK_FAC], '"e"')), \
         patch.object(routes, "check_rate_limit", return_value=None), \
         patch.object(routes.routing, "routes_for", partial(real, transport=TRANSPORT)):
        return TestClient(app).post("/routes", json={"origin": ORIGIN, "facility_ids": facility_ids, "mode": "bus"})


@pytest.mark.parametrize("flag", [None, "true"])
def test_post_routes_bus_all_walking_only_is_502(monkeypatch: pytest.MonkeyPatch, flag: str | None) -> None:
    if flag:
        monkeypatch.setenv("GEOAPIFY_TRANSIT_CONFIRMED_ENABLED", flag)
    else:
        monkeypatch.delenv("GEOAPIFY_TRANSIT_CONFIRMED_ENABLED", raising=False)
    resp = _post(["w"])
    assert resp.status_code == 502 and resp.json()["detail"] == "No route found"


def test_post_routes_bus_keeps_the_transit_route_and_never_remembers_the_walk_time() -> None:
    resp = _post(["t", "w"])
    assert resp.status_code == 200
    body = resp.json()
    assert body["fastest_facility_id"] == "t"
    routes_by = {r["facility_id"]: r for r in body["routes"]}
    assert routes_by["w"]["eta_minutes"] is None
    assert all("transit_step" not in r for r in body["routes"])
    remembered = {key[1] for key in travel_time._cache}  # keys are (cell, facility_id, mode)
    assert "w" not in remembered and "t" in remembered
