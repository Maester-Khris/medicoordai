"""Gate for plan Task 1 (types chunk): shared/types.ts declares the tool contracts.

Kept apart from the Python contract tests on purpose: it imports nothing from the backend, so this
chunk can be built and gated on its own.
"""
import re
from pathlib import Path

import pytest

TYPES_TS = Path(__file__).resolve().parents[2] / "shared" / "types.ts"

LITERALS = {
    "VerificationStatus": {"verified", "unverified"},
    "UnverifiedReason": {"missing_contact_and_hours"},
    "TravelTimeStatus": {"confirmed", "estimated", "unknown"},
    "TravelTimeSource": {"geoapify_live", "recorded", "haversine_fallback", "unavailable"},
    "TravelTimeReason": {
        "ok", "rate_limited", "provider_error", "provider_timeout", "no_route",
        "missing_coords", "mode_unverified", "no_transit_step", "not_configured", "cap_exceeded", "deadline_exceeded",
    },
}


def _ts_members(name: str) -> set[str]:
    text = TYPES_TS.read_text()
    match = re.search(rf"export type {name}\s*=\s*((?:[^\n]*\n?)(?:\s*\|[^\n]*\n?)*)", text)
    assert match, f"{name} is missing from shared/types.ts"
    return set(re.findall(r'"([a-z_]+)"', match.group(1)))


@pytest.mark.parametrize("name", sorted(LITERALS))
def test_typescript_literals_match_the_pinned_set(name: str) -> None:
    assert _ts_members(name) == LITERALS[name]


def test_typescript_declares_the_tool_shapes() -> None:
    text = TYPES_TS.read_text()
    for name in (
        "ToolLatLng", "SearchFacilitiesInput", "FacilitySearchHit", "SearchFacilitiesOutput", "FacilityDetailsInput",
        "FacilityDetail", "FacilityDetailsOutput", "TravelTimesInput", "TravelTimeResult", "TravelTimesOutput",
    ):
        assert re.search(rf"export (?:interface|type) {name}\b", text), f"{name} missing from shared/types.ts"


def test_existing_declarations_are_not_removed() -> None:
    text = TYPES_TS.read_text()
    for name in ("MemoryProfileSite", "MemoryProfileResponse", "BusyResponse", "ChatSessionState", "MapNavStep"):
        assert re.search(rf"export (?:interface|type) {name}\b", text), f"{name} was removed from shared/types.ts"
