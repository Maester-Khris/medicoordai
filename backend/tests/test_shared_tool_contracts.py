"""Gate for plan Task 1: shared tool contracts, flags, and TypeScript parity."""
import os
import re
import sys
from pathlib import Path
from typing import get_args

import pytest
from pydantic import ValidationError

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import config
import models
from models import (
    FacilityDetail,
    FacilityDetailsInput,
    FacilitySearchHit,
    SearchFacilitiesInput,
    TravelTimeResult,
    TravelTimesInput,
)

ORIGIN = {"lat": 43.7000, "lng": -79.4000}
TYPES_TS = Path(__file__).resolve().parents[2] / "shared" / "types.ts"

LITERALS = {
    "VerificationStatus": {"verified", "unverified"},
    "UnverifiedReason": {"missing_contact_and_hours"},
    "TravelTimeStatus": {"confirmed", "estimated", "unknown"},
    "TravelTimeSource": {"geoapify_live", "recorded", "haversine_fallback", "unavailable"},
    "TravelTimeReason": {
        "ok", "rate_limited", "provider_error", "provider_timeout", "no_route",
        "missing_coords", "mode_unverified", "not_configured", "cap_exceeded", "deadline_exceeded",
    },
}


def test_search_input_defaults_and_bounds() -> None:
    inp = SearchFacilitiesInput(origin=ORIGIN)
    assert (inp.category, inp.radius_km, inp.limit, inp.sort) == ("all", 10, 10, "distance")
    assert inp.max_wait_minutes is None
    for bad in ({"radius_km": 0}, {"radius_km": 51}, {"limit": 0}, {"limit": 51}):
        with pytest.raises(ValidationError):
            SearchFacilitiesInput(origin=ORIGIN, **bad)


def test_exact_field_sets_pin_the_contract() -> None:
    assert set(SearchFacilitiesInput.model_fields) == {
        "origin", "category", "radius_km", "max_wait_minutes", "sort", "limit",
    }
    assert set(TravelTimesInput.model_fields) == {"origin", "facility_ids", "mode", "allow_estimate_fallback"}
    hit = {"facility_id", "name", "category", "address", "phone", "distance_km", "wait_minutes", "verification_status"}
    assert set(FacilitySearchHit.model_fields) == hit
    assert set(FacilityDetail.model_fields) == hit | {"lat", "lng", "weekday_hours", "open_now", "unverified_reason"}


def test_inputs_forbid_extra_fields() -> None:
    with pytest.raises(ValidationError):
        TravelTimesInput(origin=ORIGIN, facility_ids=["a"], mode="car", severity="emergent")
    with pytest.raises(ValidationError):
        SearchFacilitiesInput(origin=ORIGIN, open_now=True)


def test_facility_ids_must_be_unique_and_bounded() -> None:
    FacilityDetailsInput(facility_ids=[str(i) for i in range(10)])
    with pytest.raises(ValidationError):
        FacilityDetailsInput(facility_ids=[])
    with pytest.raises(ValidationError):
        FacilityDetailsInput(facility_ids=[str(i) for i in range(11)])
    with pytest.raises(ValidationError):
        FacilityDetailsInput(facility_ids=["a", "a"])
    TravelTimesInput(origin=ORIGIN, facility_ids=[str(i) for i in range(5)], mode="walk")
    with pytest.raises(ValidationError):
        TravelTimesInput(origin=ORIGIN, facility_ids=[str(i) for i in range(6)], mode="walk")
    with pytest.raises(ValidationError):
        TravelTimesInput(origin=ORIGIN, facility_ids=["a", "a"], mode="walk")


def test_travel_mode_and_fallback_default() -> None:
    assert TravelTimesInput(origin=ORIGIN, facility_ids=["a"], mode="bus").allow_estimate_fallback is True
    with pytest.raises(ValidationError):
        TravelTimesInput(origin=ORIGIN, facility_ids=["a"], mode="drive")


def test_origin_bounds() -> None:
    with pytest.raises(ValidationError):
        SearchFacilitiesInput(origin={"lat": 91, "lng": 0})
    with pytest.raises(ValidationError):
        SearchFacilitiesInput(origin={"lat": 0, "lng": 181})


def _result(**kw: object) -> TravelTimeResult:
    base = dict(facility_id="a", minutes=12, status="estimated", source="haversine_fallback", reason="rate_limited", attempts=1)
    base.update(kw)
    return TravelTimeResult(**base)


def test_unknown_result_has_null_minutes_and_only_unknown_does() -> None:
    assert _result(status="unknown", minutes=None, source="unavailable", reason="missing_coords").minutes is None
    with pytest.raises(ValidationError):
        _result(status="unknown", minutes=0, source="unavailable", reason="missing_coords")
    with pytest.raises(ValidationError):
        _result(status="estimated", minutes=None)
    with pytest.raises(ValidationError):
        _result(status="confirmed", minutes=None, source="geoapify_live", reason="ok")


@pytest.mark.parametrize("flag,fn", [
    ("SHARED_TOOLS_ENABLED", config.shared_tools_enabled),
    ("GEOAPIFY_TRANSIT_CONFIRMED_ENABLED", config.geoapify_transit_confirmed),
])
def test_flags_default_off_and_parse(monkeypatch: pytest.MonkeyPatch, flag: str, fn) -> None:
    monkeypatch.delenv(flag, raising=False)
    assert fn() is False
    monkeypatch.setenv(flag, "true")
    assert fn() is True
    monkeypatch.setenv(flag, "1")
    assert fn() is True
    monkeypatch.setenv(flag, "no")
    assert fn() is False


def _ts_members(name: str) -> set[str]:
    text = TYPES_TS.read_text()
    match = re.search(rf"export type {name}\s*=\s*((?:[^\n]*\n?)(?:\s*\|[^\n]*\n?)*)", text)
    assert match, f"{name} is missing from shared/types.ts"
    return set(re.findall(r'"([a-z_]+)"', match.group(1)))


@pytest.mark.parametrize("name", sorted(LITERALS))
def test_python_literals_are_pinned(name: str) -> None:
    assert set(get_args(getattr(models, name))) == LITERALS[name]


@pytest.mark.parametrize("name", sorted(LITERALS))
def test_typescript_literals_match_the_pinned_set(name: str) -> None:
    assert _ts_members(name) == LITERALS[name]


def test_typescript_declares_the_tool_shapes() -> None:
    text = TYPES_TS.read_text()
    for name in (
        "SearchFacilitiesInput", "FacilitySearchHit", "SearchFacilitiesOutput", "FacilityDetailsInput",
        "FacilityDetail", "FacilityDetailsOutput", "TravelTimesInput", "TravelTimeResult", "TravelTimesOutput",
    ):
        assert re.search(rf"export (?:interface|type) {name}\b", text), f"{name} missing from shared/types.ts"
