"""Gate for plan Task 5b: get_travel_times and its confirmed / estimated / unknown labels."""
import dataclasses
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import cache
from models import TravelTimesInput
from services import routing, shared_tools, travel_time
from services.recorded_routes import RecordedRouteProvider
from services.routing import RouteFetchOutcome, RoutingNotConfigured
from services.shared_tools import ToolCapExceeded, ToolContext, ToolRuntime

ORIGIN = {"lat": 43.7000, "lng": -79.4000}
ROWS = [
    {"id": "a", "name": "A", "category": "hospital", "address": "1 St", "phone": "555", "lat": 43.7100, "lng": -79.4000, "weekday_hours": []},
    {"id": "b", "name": "B", "category": "hospital", "address": "2 St", "phone": "555", "lat": 43.7500, "lng": -79.4000, "weekday_hours": []},
    {"id": "nc", "name": "No coords", "category": "hospital", "address": "3 St", "phone": "555", "lat": None, "lng": None, "weekday_hours": []},
]
ROUTE = {"eta_minutes": 12, "distance_km": 3.4, "geometry": [[43.7, -79.4], [43.71, -79.4]]}


@pytest.fixture(autouse=True)
def _cache(monkeypatch: pytest.MonkeyPatch):
    saved = dict(cache._cache)
    cache.set_cached_facilities(ROWS)
    monkeypatch.setattr(shared_tools, "current_wait", lambda: SimpleNamespace(wait_map={}))
    monkeypatch.delenv("GEOAPIFY_TRANSIT_CONFIRMED_ENABLED", raising=False)
    yield
    cache._cache.update(saved)


class FakeProvider:
    def __init__(self, outcomes: list[RouteFetchOutcome] | None = None, raises: Exception | None = None) -> None:
        self.outcomes, self.raises, self.calls = outcomes, raises, []

    async def __call__(self, origin: dict, facilities: list[dict], mode: str) -> list[RouteFetchOutcome]:
        self.calls.append((mode, [f["id"] for f in facilities]))
        if self.raises:
            raise self.raises
        return self.outcomes if self.outcomes is not None else [RouteFetchOutcome(ROUTE, None, None, 1) for _ in facilities]


def _rt(provider=None, **kw: object) -> ToolRuntime:
    base = dict(max_tool_calls=10, max_route_calls=5, deadline_s=60.0, route_provider=provider)
    base.update(kw)
    return ToolRuntime(ToolContext(**base))


def _inp(ids: list[str], mode: str = "car", fallback: bool = True) -> TravelTimesInput:
    return TravelTimesInput(origin=ORIGIN, facility_ids=ids, mode=mode, allow_estimate_fallback=fallback)


@pytest.mark.asyncio
async def test_live_route_is_confirmed_with_source_geoapify_live() -> None:
    out = await _rt(FakeProvider()).get_travel_times(_inp(["a"]))
    r = out.results[0]
    assert (r.status, r.source, r.reason, r.minutes, r.attempts) == ("confirmed", "geoapify_live", "ok", 12, 1)
    assert out.degraded is False and out.mode == "car"


@pytest.mark.asyncio
async def test_recorded_route_is_confirmed_with_source_recorded(tmp_path: Path) -> None:
    path = tmp_path / "r.json"
    path.write_text(json.dumps({"a|car": ROUTE}))
    out = await _rt(RecordedRouteProvider(path)).get_travel_times(_inp(["a"]))
    assert (out.results[0].status, out.results[0].source, out.results[0].minutes) == ("confirmed", "recorded", 12)


@pytest.mark.asyncio
@pytest.mark.parametrize("error_type,reason", [
    ("RateLimited", "rate_limited"), ("Timeout", "provider_timeout"), ("NoRoute", "no_route"), ("HTTPStatus", "provider_error"),
])
async def test_failure_falls_back_to_estimated_with_reason(error_type: str, reason: str) -> None:
    prov = FakeProvider([RouteFetchOutcome(None, 500, error_type, 2)])
    out = await _rt(prov).get_travel_times(_inp(["a"]))
    r = out.results[0]
    assert (r.status, r.source, r.reason, r.attempts) == ("estimated", "haversine_fallback", reason, 2)
    assert r.minutes == max(1, round(travel_time.estimate_minutes(1.11, "car")))
    assert out.degraded is True


@pytest.mark.asyncio
async def test_unconfigured_provider_gives_not_configured_estimate() -> None:
    out = await _rt(FakeProvider(raises=RoutingNotConfigured("no key"))).get_travel_times(_inp(["a"]))
    assert (out.results[0].status, out.results[0].reason) == ("estimated", "not_configured")


@pytest.mark.asyncio
async def test_fallback_off_gives_unknown_with_null_minutes() -> None:
    prov = FakeProvider([RouteFetchOutcome(None, 429, "RateLimited", 1)])
    r = (await _rt(prov).get_travel_times(_inp(["a"], fallback=False))).results[0]
    assert (r.status, r.minutes, r.source, r.reason) == ("unknown", None, "unavailable", "rate_limited")


@pytest.mark.asyncio
async def test_missing_coordinates_and_unknown_ids_are_unknown_not_zero() -> None:
    prov = FakeProvider()
    out = await _rt(prov).get_travel_times(_inp(["a", "nc", "zzz"]))
    by = {r.facility_id: r for r in out.results}
    assert [r.facility_id for r in out.results] == ["a", "nc", "zzz"]
    for fid in ("nc", "zzz"):
        assert (by[fid].status, by[fid].minutes, by[fid].reason, by[fid].source) == ("unknown", None, "missing_coords", "unavailable")
    assert prov.calls == [("car", ["a"])]  # one provider call, only for facilities that can be routed
    assert out.degraded is True


@pytest.mark.asyncio
async def test_bus_with_transit_flag_off_makes_no_provider_call_and_is_estimated_mode_unverified() -> None:
    prov = FakeProvider()
    r = (await _rt(prov).get_travel_times(_inp(["a"], mode="bus"))).results[0]
    assert prov.calls == []
    assert (r.status, r.reason, r.source, r.attempts) == ("estimated", "mode_unverified", "haversine_fallback", 0)


@pytest.mark.asyncio
async def test_bus_with_transit_flag_off_and_no_fallback_is_unknown() -> None:
    r = (await _rt(FakeProvider()).get_travel_times(_inp(["a"], mode="bus", fallback=False))).results[0]
    assert (r.status, r.minutes, r.reason) == ("unknown", None, "mode_unverified")


@pytest.mark.asyncio
async def test_bus_with_transit_flag_on_is_confirmed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEOAPIFY_TRANSIT_CONFIRMED_ENABLED", "true")
    # D5: a bus route is confirmed only when it carries a Transit* step.
    prov = FakeProvider([RouteFetchOutcome({**ROUTE, "transit_step": True}, None, None, 1)])
    r = (await _rt(prov).get_travel_times(_inp(["a"], mode="bus"))).results[0]
    assert prov.calls == [("bus", ["a"])] and (r.status, r.source) == ("confirmed", "geoapify_live")


@pytest.mark.asyncio
async def test_recall_cache_is_never_read(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: object, **k: object):
        raise AssertionError("the H3 cache must not be read by the tools")

    monkeypatch.setattr(travel_time, "recall", boom)
    out = await _rt(FakeProvider([RouteFetchOutcome(None, None, "Timeout", 1)])).get_travel_times(_inp(["a"]))
    assert out.results[0].status == "estimated"


@pytest.mark.asyncio
async def test_estimated_minutes_is_at_least_one() -> None:
    cache.set_cached_facilities([{**ROWS[0], "lat": 43.70001, "lng": -79.40001}])
    r = (await _rt(FakeProvider([RouteFetchOutcome(None, None, "NoRoute", 1)])).get_travel_times(_inp(["a"]))).results[0]
    assert r.minutes == 1


@pytest.mark.asyncio
async def test_route_call_cap_stops_provider_calls() -> None:
    prov = FakeProvider()
    rt = _rt(prov, max_route_calls=1)
    await rt.get_travel_times(_inp(["a"]))
    with pytest.raises(ToolCapExceeded):
        await rt.get_travel_times(_inp(["b"]))
    assert len(prov.calls) == 1


@pytest.mark.asyncio
async def test_default_provider_gets_priority_and_budget_from_the_context_only(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict = {}

    async def fake(origin, facilities, mode, *, priority, retry_budget, **kw):
        seen.update(priority=priority, budget=retry_budget)
        return [RouteFetchOutcome(ROUTE, None, None, 1) for _ in facilities]

    monkeypatch.setattr(routing, "routes_with_meta", fake)
    rt = _rt(None, priority=True)
    await rt.get_travel_times(_inp(["a"]))
    assert seen["priority"] is True and seen["budget"] is rt.ctx.retry_budget
    assert "severity" not in TravelTimesInput.model_fields and "priority" not in TravelTimesInput.model_fields


@pytest.mark.asyncio
async def test_trace_for_travel_times_has_no_distances_or_minutes() -> None:
    rt = _rt(FakeProvider([RouteFetchOutcome(None, 429, "RateLimited", 2)]))
    await rt.get_travel_times(_inp(["a"]))
    t = rt.ctx.traces[-1]
    assert (t.tool, t.origin_present, t.facility_ids, t.attempts, t.retries) == ("get_travel_times", True, ("a",), 2, 1)
    assert t.status_counts == {"estimated": 1}
    dumped = json.dumps(dataclasses.asdict(t))
    for banned in ("43.7", "79.4", "distance", "minutes"):
        assert banned not in dumped


@pytest.mark.asyncio
async def test_a_provider_that_returns_too_few_outcomes_gives_provider_error_for_the_rest() -> None:
    prov = FakeProvider([RouteFetchOutcome(ROUTE, None, None, 1)])
    out = await _rt(prov).get_travel_times(_inp(["a", "b"]))
    first, second = out.results
    assert first.status == "confirmed"
    assert (second.status, second.reason) == ("estimated", "provider_error")
