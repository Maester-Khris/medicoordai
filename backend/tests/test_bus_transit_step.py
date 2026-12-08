"""D5 group 1 gate: a bus time is confirmed only when Geoapify's route has a Transit* step.

Bodies are hand-built to the real response shape seen in the 2026-12-06 live check
(GeoJSON, one leg, steps carrying instruction.type). Coordinates are made up.
"""
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import cache
from llm.retry import RetryBudget
from models import TravelTimesInput
from services import geoapify_limiter, routing, shared_tools, travel_time
from services.recorded_routes import RecordedRouteProvider
from services.routing import RouteFetchOutcome
from services.shared_tools import ToolContext, ToolRuntime

KEY = "test-key-do-not-log"
ORIGIN = {"lat": 43.7000, "lng": -79.4000}
FAC = {"id": "a", "lat": 43.7100, "lng": -79.4000}
LINE = {"type": "LineString", "coordinates": [[-79.40, 43.70], [-79.40, 43.71]]}
FIXTURE = Path(__file__).parent / "fixtures" / "recorded_routes.json"


def _body(step_types: list[object] | None, *, as_instruction: bool = True) -> dict:
    props: dict = {"time": 840, "distance": 2300}
    if step_types is not None:
        steps = [{"instruction": {"type": t}} if as_instruction else {"type": t} for t in step_types]
        props["legs"] = [{"steps": steps}]
    return {"features": [{"properties": props, "geometry": LINE}]}


TRANSIT = _body(["StartAt", "Transit", "TransitTransfer", "DestinationReached"])
WALKING = _body(["StartAt", "Straight", "Left", "DestinationReached"])
OLD_KEYS = {"eta_minutes", "distance_km", "geometry"}


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("GEOAPIFY_API_KEY", KEY)
    monkeypatch.delenv("GEOAPIFY_TRANSIT_CONFIRMED_ENABLED", raising=False)
    geoapify_limiter.reset_for_tests()
    saved = dict(cache._cache)
    cache.set_cached_facilities([
        {"id": i, "name": i, "category": "hospital", "address": "1 St", "phone": "555",
         "lat": 43.7100, "lng": -79.4000, "weekday_hours": []}
        for i in ("a", "fixture-a", "fixture-b")
    ])
    monkeypatch.setattr(shared_tools, "current_wait", lambda: SimpleNamespace(wait_map={}))
    yield
    cache._cache.update(saved)


# -- parse_route -------------------------------------------------------------

def test_transit_body_for_bus_has_transit_step_true() -> None:
    assert routing.parse_route(TRANSIT, mode="bus")["transit_step"] is True


def test_walking_only_body_for_bus_has_transit_step_false_and_same_route_data() -> None:
    parsed = routing.parse_route(WALKING, mode="bus")
    assert parsed["transit_step"] is False
    assert {k: parsed[k] for k in OLD_KEYS} == routing.parse_route(WALKING)


def test_body_without_legs_for_bus_has_transit_step_false() -> None:
    assert routing.parse_route(_body(None), mode="bus")["transit_step"] is False


@pytest.mark.parametrize("mode", ["car", "bike", "walk", None])
def test_other_modes_return_exactly_the_old_keys(mode: str | None) -> None:
    parsed = routing.parse_route(TRANSIT, mode=mode) if mode else routing.parse_route(TRANSIT)
    assert set(parsed) == OLD_KEYS


def test_step_type_without_instruction_is_read() -> None:
    body = _body(["StartAt", "Transit"], as_instruction=False)
    assert routing.parse_route(body, mode="bus")["transit_step"] is True


def test_non_string_and_lowercase_step_types_are_not_transit() -> None:
    body = _body([None, 7, {"x": 1}, "transit", "StartAt"])
    assert routing.parse_route(body, mode="bus")["transit_step"] is False


# -- request parameters --------------------------------------------------------

def _recorder(body: dict):
    seen: list[httpx.QueryParams] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.params)
        return httpx.Response(200, json=body)

    return seen, httpx.MockTransport(handler)


async def _meta(mode: str, transport: httpx.MockTransport) -> list[RouteFetchOutcome]:
    async def no_sleep(_: float) -> None:
        return None

    return await routing.routes_with_meta(
        ORIGIN, [FAC], mode, priority=False,
        retry_budget=RetryBudget(percent=100, floor=5), transport=transport, sleep=no_sleep,
    )


@pytest.mark.asyncio
async def test_bus_requests_carry_instruction_details_on_both_paths() -> None:
    seen, transport = _recorder(TRANSIT)
    await routing.routes_for(ORIGIN, [FAC], "bus", transport=transport)
    await _meta("bus", transport)
    assert len(seen) == 2
    for params in seen:
        assert params["mode"] == "transit" and params["details"] == "instruction_details"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["car", "walk", "bike"])
async def test_other_modes_send_no_details_on_both_paths(mode: str) -> None:
    seen, transport = _recorder(TRANSIT)
    await routing.routes_for(ORIGIN, [FAC], mode, transport=transport)
    await _meta(mode, transport)
    assert len(seen) == 2 and all("details" not in p for p in seen)


@pytest.mark.asyncio
async def test_routes_with_meta_reports_transit_step_for_bus() -> None:
    _, transport = _recorder(WALKING)
    out = await _meta("bus", transport)
    assert out[0].route is not None and out[0].route["transit_step"] is False


# -- labels (shared tools) -----------------------------------------------------

class FakeProvider:
    def __init__(self, outcome: RouteFetchOutcome) -> None:
        self.outcome, self.calls = outcome, 0

    async def __call__(self, origin: dict, facilities: list[dict], mode: str) -> list[RouteFetchOutcome]:
        self.calls += 1
        return [self.outcome for _ in facilities]


def _route(**extra: object) -> dict:
    return {"eta_minutes": 14, "distance_km": 2.3, "geometry": [[43.70, -79.40], [43.71, -79.40]], **extra}


async def _label(outcome: RouteFetchOutcome, mode: str = "bus", fallback: bool = True, fid: str = "a"):
    rt = ToolRuntime(ToolContext(max_tool_calls=10, max_route_calls=5, deadline_s=60.0,
                                 route_provider=FakeProvider(outcome)))
    inp = TravelTimesInput(origin=ORIGIN, facility_ids=[fid], mode=mode, allow_estimate_fallback=fallback)
    return (await rt.get_travel_times(inp)).results[0]


def _straight_line_bus_minutes() -> int:
    return max(1, round(travel_time.estimate_minutes(1.11, "bus")))


@pytest.fixture
def flag_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEOAPIFY_TRANSIT_CONFIRMED_ENABLED", "true")


@pytest.mark.asyncio
async def test_bus_with_transit_step_is_confirmed(flag_on: None) -> None:
    r = await _label(RouteFetchOutcome(_route(transit_step=True), None, None, 1))
    assert (r.status, r.source, r.reason, r.minutes) == ("confirmed", "geoapify_live", "ok", 14)


@pytest.mark.asyncio
@pytest.mark.parametrize("extra", [{"transit_step": False}, {}], ids=["false", "missing"])
async def test_bus_without_transit_step_is_estimated_never_the_walking_minutes(flag_on: None, extra: dict) -> None:
    r = await _label(RouteFetchOutcome(_route(**extra), None, None, 1))
    assert (r.status, r.source, r.reason) == ("estimated", "haversine_fallback", "no_transit_step")
    assert r.minutes == _straight_line_bus_minutes() and r.minutes != 14


@pytest.mark.asyncio
async def test_bus_without_transit_step_and_no_fallback_is_unknown(flag_on: None) -> None:
    r = await _label(RouteFetchOutcome(_route(transit_step=False), None, None, 1), fallback=False)
    assert (r.status, r.minutes, r.source, r.reason) == ("unknown", None, "unavailable", "no_transit_step")


@pytest.mark.asyncio
async def test_flag_off_bus_stays_mode_unverified_with_no_provider_call() -> None:
    prov = FakeProvider(RouteFetchOutcome(_route(transit_step=True), None, None, 1))
    rt = ToolRuntime(ToolContext(max_tool_calls=10, max_route_calls=5, deadline_s=60.0, route_provider=prov))
    inp = TravelTimesInput(origin=ORIGIN, facility_ids=["a"], mode="bus", allow_estimate_fallback=True)
    r = (await rt.get_travel_times(inp)).results[0]
    assert prov.calls == 0 and (r.status, r.reason) == ("estimated", "mode_unverified")


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["bus", "car"])
async def test_http_400_maps_to_no_route(flag_on: None, mode: str) -> None:
    r = await _label(RouteFetchOutcome(None, 400, "HTTPStatus", 1), mode=mode)
    assert (r.status, r.reason) == ("estimated", "no_route")


@pytest.mark.asyncio
@pytest.mark.parametrize("status,error_type,reason", [
    (500, "HTTPStatus", "provider_error"), (429, "RateLimited", "rate_limited"), (None, "Timeout", "provider_timeout"),
])
async def test_other_failures_keep_their_reasons(flag_on: None, status: int | None, error_type: str, reason: str) -> None:
    r = await _label(RouteFetchOutcome(None, status, error_type, 2), mode="bus")
    assert (r.status, r.reason) == ("estimated", reason)


@pytest.mark.asyncio
async def test_car_route_without_transit_step_is_still_confirmed() -> None:
    r = await _label(RouteFetchOutcome(_route(), None, None, 1), mode="car")
    assert (r.status, r.reason, r.minutes) == ("confirmed", "ok", 14)


# -- recorded fixtures ---------------------------------------------------------

async def _recorded(fid: str):
    rt = ToolRuntime(ToolContext(max_tool_calls=10, max_route_calls=5, deadline_s=60.0,
                                 route_provider=RecordedRouteProvider(FIXTURE)))
    inp = TravelTimesInput(origin=ORIGIN, facility_ids=[fid], mode="bus", allow_estimate_fallback=True)
    return (await rt.get_travel_times(inp)).results[0]


@pytest.mark.asyncio
async def test_recorded_bus_route_with_transit_step_replays_as_confirmed(flag_on: None) -> None:
    r = await _recorded("fixture-a")
    assert (r.status, r.source, r.reason) == ("confirmed", "recorded", "ok")


@pytest.mark.asyncio
async def test_recorded_bus_route_without_the_key_is_estimated(flag_on: None) -> None:
    r = await _recorded("fixture-b")
    assert (r.status, r.reason) == ("estimated", "no_transit_step")
