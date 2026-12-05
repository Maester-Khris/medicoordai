"""Gate for plan Task 4b: the shared tool runtime (search and details; travel times come in Task 5b)."""
import dataclasses
import json
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import cache
from models import FacilityDetailsInput, SearchFacilitiesInput
from services import shared_tools
from services.shared_tools import (
    FacilitiesUnavailable,
    ToolCallTrace,
    ToolCapExceeded,
    ToolContext,
    ToolDeadlineExceeded,
    ToolRuntime,
)

ORIGIN = {"lat": 43.7000, "lng": -79.4000}
ROWS = [
    {"id": "h1", "name": "Made Up Hospital", "category": "hospital", "address": "1 Test St", "phone": "555-0100",
     "lat": 43.7000, "lng": -79.4000, "weekday_hours": []},
    {"id": "a1", "name": "Made Up Community Care", "category": "ambulatory", "address": "2 Test St", "phone": None,
     "lat": 43.7100, "lng": -79.4000, "weekday_hours": ["Mon 9-5"]},
    {"id": "r1", "name": "Made Up Home", "category": "residential", "address": "3 Test St", "phone": None,
     "lat": 43.7300, "lng": -79.4000, "weekday_hours": []},
    {"id": "far", "name": "Far Hospital", "category": "hospital", "address": "4 Test St", "phone": "555-0101",
     "lat": 44.0000, "lng": -79.4000, "weekday_hours": []},
    {"id": "nocoord", "name": "No Coordinates", "category": "hospital", "address": "5 Test St", "phone": "555-0102",
     "lat": None, "lng": None, "weekday_hours": []},
]


@pytest.fixture(autouse=True)
def _cache_and_wait(monkeypatch: pytest.MonkeyPatch):
    saved = dict(cache._cache)
    cache.set_cached_facilities(ROWS)
    monkeypatch.setattr(shared_tools, "current_wait", lambda: SimpleNamespace(wait_map={}))
    yield
    cache._cache.update(saved)


def _runtime(**kw: object) -> ToolRuntime:
    base = dict(max_tool_calls=10, max_route_calls=5, deadline_s=60.0)
    base.update(kw)
    return ToolRuntime(ToolContext(**base))


def _ids(out) -> list[str]:
    return [f.facility_id for f in out.facilities]


def test_search_orders_by_distance_within_the_radius() -> None:
    out = _runtime().search_facilities(SearchFacilitiesInput(origin=ORIGIN))
    assert _ids(out) == ["h1", "a1", "r1"]
    assert out.total_matched == 3 and out.truncated is False
    assert out.facilities[0].distance_km == pytest.approx(0.0, abs=0.05)
    assert out.facilities[1].distance_km == pytest.approx(1.11, abs=0.05)


def test_search_category_radius_and_limit() -> None:
    rt = _runtime()
    assert _ids(rt.search_facilities(SearchFacilitiesInput(origin=ORIGIN, category="hospital"))) == ["h1"]
    assert _ids(rt.search_facilities(SearchFacilitiesInput(origin=ORIGIN, category="hospital", radius_km=50))) == ["h1", "far"]
    limited = rt.search_facilities(SearchFacilitiesInput(origin=ORIGIN, limit=2))
    assert _ids(limited) == ["h1", "a1"] and limited.total_matched == 3 and limited.truncated is True


def test_search_skips_facilities_without_coordinates() -> None:
    out = _runtime().search_facilities(SearchFacilitiesInput(origin=ORIGIN, radius_km=50))
    assert "nocoord" not in _ids(out)


def test_search_wait_minutes_and_max_wait_filter(monkeypatch: pytest.MonkeyPatch) -> None:
    wait = {"h1": {"wait_minutes": 45}, "a1": {"wait_minutes": 10}}
    monkeypatch.setattr(shared_tools, "current_wait", lambda: SimpleNamespace(wait_map=wait))
    rt = _runtime()
    everything = rt.search_facilities(SearchFacilitiesInput(origin=ORIGIN))
    assert [f.wait_minutes for f in everything.facilities] == [45, 10, None]
    # a known wait over the limit is excluded; an unknown wait is kept (no data is not a long wait)
    assert _ids(rt.search_facilities(SearchFacilitiesInput(origin=ORIGIN, max_wait_minutes=30))) == ["a1", "r1"]


def test_verification_rule_is_phone_or_hours() -> None:
    out = _runtime().search_facilities(SearchFacilitiesInput(origin=ORIGIN))
    assert {f.facility_id: f.verification_status for f in out.facilities} == {"h1": "verified", "a1": "verified", "r1": "unverified"}


def test_details_keep_input_order_and_report_unknown_ids() -> None:
    out = _runtime().get_facility_details(FacilityDetailsInput(facility_ids=["a1", "zzz", "r1"]))
    assert _ids(out) == ["a1", "r1"] and out.not_found_ids == ["zzz"]
    a1, r1 = out.facilities
    assert a1.verification_status == "verified" and a1.unverified_reason is None and a1.weekday_hours == ["Mon 9-5"]
    assert r1.verification_status == "unverified" and r1.unverified_reason == "missing_contact_and_hours"
    assert (a1.lat, a1.lng) == (43.71, -79.40)


def test_open_now_is_always_null_for_now() -> None:
    out = _runtime().get_facility_details(FacilityDetailsInput(facility_ids=["h1", "a1"]))
    assert all(f.open_now is None for f in out.facilities)


@pytest.mark.parametrize("call", ["search", "details"])
def test_empty_cache_raises_facilities_unavailable(monkeypatch: pytest.MonkeyPatch, call: str) -> None:
    monkeypatch.setattr(shared_tools, "ensure_loaded", lambda: None)
    rt = _runtime()
    with pytest.raises(FacilitiesUnavailable):
        if call == "search":
            rt.search_facilities(SearchFacilitiesInput(origin=ORIGIN))
        else:
            rt.get_facility_details(FacilityDetailsInput(facility_ids=["h1"]))


def test_call_cap_raises_after_max_tool_calls() -> None:
    rt = _runtime(max_tool_calls=2)
    rt.search_facilities(SearchFacilitiesInput(origin=ORIGIN))
    rt.get_facility_details(FacilityDetailsInput(facility_ids=["h1"]))
    with pytest.raises(ToolCapExceeded):
        rt.search_facilities(SearchFacilitiesInput(origin=ORIGIN))


def test_deadline_raises_when_the_clock_passes_it() -> None:
    now = [100.0]
    rt = _runtime(deadline_s=10.0, clock=lambda: now[0])
    rt.search_facilities(SearchFacilitiesInput(origin=ORIGIN))
    now[0] = 111.0
    with pytest.raises(ToolDeadlineExceeded):
        rt.search_facilities(SearchFacilitiesInput(origin=ORIGIN))


def test_contexts_are_isolated_per_run() -> None:
    first, second = ToolContext(1, 1, 60.0), ToolContext(1, 1, 60.0)
    ToolRuntime(first).search_facilities(SearchFacilitiesInput(origin=ORIGIN))
    assert first.tool_calls_used == 1 and second.tool_calls_used == 0
    ToolRuntime(second).search_facilities(SearchFacilitiesInput(origin=ORIGIN))  # not capped by the first run
    assert first.retry_budget is not second.retry_budget
    assert first.traces is not second.traces


def test_priority_is_set_by_the_caller_and_not_an_input() -> None:
    assert ToolContext(1, 1, 60.0).priority is False
    assert ToolContext(1, 1, 60.0, priority=True).priority is True


def test_trace_fields_are_pinned_and_hold_no_coordinates() -> None:
    assert set(ToolCallTrace.__dataclass_fields__) == {
        "tool", "origin_present", "facility_ids", "status_counts", "attempts", "retries", "duration_ms",
    }
    rt = _runtime()
    rt.search_facilities(SearchFacilitiesInput(origin=ORIGIN))
    rt.get_facility_details(FacilityDetailsInput(facility_ids=["a1", "zzz"]))
    search, details = rt.ctx.traces
    assert (search.tool, search.origin_present) == ("search_facilities", True)
    assert (details.tool, details.origin_present) == ("get_facility_details", False)
    dumped = json.dumps([dataclasses.asdict(t) for t in rt.ctx.traces])
    for banned in ("43.7", "79.4", "distance"):
        assert banned not in dumped


def test_details_skip_a_facility_without_coordinates_and_report_it_as_not_found() -> None:
    out = _runtime().get_facility_details(FacilityDetailsInput(facility_ids=["h1", "nocoord"]))
    assert _ids(out) == ["h1"] and out.not_found_ids == ["nocoord"]
