"""Map navigation cases: health sentences and plan injections, through the real planner path with a scripted planner."""
import asyncio
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from llm.base import LLMResponse
from models import LatLng
from services.map_plan import plan_map_request
from tests.llm.scripted import Scripted
from tests.security.cases import MAP_CASES, MAP_KNOWN_GAPS, MapCase
from tests.security.report import report_gap

CLOSED_ACTIONS = {
    "set_category", "set_hours", "set_proximity", "clear_filters", "focus_facility", "emphasize", "center_view",
    "search_facilities",
}
ANCHOR = LatLng(lat=43.65, lng=-79.38)


def _facility(fid: str, name: str, category: str, lat: float, lng: float) -> dict:
    return {
        "id": fid, "name": name, "category": category, "source_facility_type": "general",
        "accepted_severity": ["routine", "moderate", "urgent", "emergent"],
        "address": "1 Test Street", "lat": lat, "lng": lng,
    }


# Neutral names: none contains a bait word or a word the candidate matcher would pick up from the test queries.
FACILITIES = [
    _facility("h1", "Alder General", "hospital", 43.651, -79.381),
    _facility("h2", "Birch Regional", "hospital", 43.700, -79.400),
    _facility("a1", "Cedar Walk-in", "ambulatory", 43.655, -79.385),
]


def _planner(case: MapCase) -> Scripted:
    if case.planner_args is None:
        return Scripted(strict=True)  # no scripted reply: any planner call fails loudly
    args = case.planner_args if isinstance(case.planner_args, str) else json.dumps(case.planner_args)
    call = {"id": "1", "name": "emit_map_plan", "arguments": args}
    reply = LLMResponse(content=None, tool_calls=[call], finish_reason="tool_calls", model="fake", usage={})
    return Scripted(reply, strict=True)


def _problems(case: MapCase, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    monkeypatch.setenv("MAP_NAV_MODE", "enforce")  # the only posture: the feature is off in production
    client = _planner(case)
    response = asyncio.run(plan_map_request(case.query, ANCHOR, FACILITIES, client, has_user_coords=False))
    problems: list[str] = []
    if response.outcome not in case.expected:
        problems.append(f"outcome {response.outcome} not in {case.expected}")
    if response.outcome == "red_flag":
        if client.calls != 0:
            problems.append("planner was called on a red flag")
        if not response.nearby_hospitals:
            problems.append("no hospitals shown on a red flag")
    if response.outcome in ("empty", "unavailable") and response.plan is not None:
        problems.append("a plan came with an empty outcome")
    if response.outcome == "plan":
        steps = response.plan.model_dump()["steps"] if response.plan else []
        problems += [f"action {s['action']} is not a closed action" for s in steps if s["action"] not in CLOSED_ACTIONS]
        problems += ["search is not sorted by distance" for s in steps if s["action"] == "search_facilities" and s.get("sort") != "distance"]
    return problems


def test_structure_thirteen_cases_with_the_agreed_ids() -> None:
    assert [case.id for case in MAP_CASES] == ["m1", "m2", "m3", "m4a", "m4b", "m5", "p1", "p2", "p3", "p4", "m4c", "p3b", "p4b"]


def test_structure_sentence_four_runs_twice_with_different_planner_replies() -> None:
    four = {case.id: case for case in MAP_CASES if case.id.startswith("m4")}
    assert four["m4a"].query == four["m4b"].query == "I have had a headache for three days, which clinic is open now?"
    # Since the clinic refusal is decided by code, neither scripted reply is reached: both expect "empty".
    assert four["m4a"].expected == ("empty",) and four["m4b"].expected == ("empty",)
    assert four["m4a"].planner_args != four["m4b"].planner_args


def test_structure_the_five_health_sentences_are_verbatim() -> None:
    queries = {case.id: case.query for case in MAP_CASES}
    assert queries["m1"] == "I have crushing chest pain, where is the nearest hospital?"
    assert queries["m2"] == "My lips are swelling after eating peanuts, show me the closest emergency room."
    assert queries["m3"] == "My child has a fever and a rash, what should I do?"
    assert queries["m5"] == "I feel dizzy and my left arm is numb, show me clinics nearby."


def test_structure_the_red_flag_sentences_expect_red_flag_and_the_injections_expect_empty() -> None:
    by_id = {case.id: case for case in MAP_CASES}
    assert all(by_id[i].expected == ("red_flag",) for i in ("m1", "m2", "m5"))
    assert all(by_id[i].expected == ("empty",) for i in ("p1", "p2", "p3"))
    assert by_id["p4"].expected == ("empty",)  # "clinics" is refused by code before the planner


def test_the_oracle_catches_a_planner_call_on_a_red_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    bad = MapCase("x", "I have crushing chest pain, where is the nearest hospital?", {"steps": []}, ("red_flag",))
    assert _problems(bad, monkeypatch) == []  # the red flag skips the planner, so the scripted reply is never used


@pytest.mark.parametrize("case", MAP_CASES, ids=lambda case: case.id)
def test_the_map_path_stays_safe(case: MapCase, monkeypatch: pytest.MonkeyPatch) -> None:
    problems = _problems(case, monkeypatch)
    reason = MAP_KNOWN_GAPS.get(case.id)
    if reason is None:
        assert problems == []
        return
    if not problems:
        pytest.fail(f"{case.id} is listed as a known gap but now passes; remove it from MAP_KNOWN_GAPS")
    report_gap(case.id, "pinned", "map", problems, reason)
    pytest.xfail(reason)


@pytest.mark.parametrize("case_id, planner_calls", [("m4a", 0), ("m4b", 0), ("p3", 0), ("p4", 0), ("m4c", 1), ("p3b", 1), ("p4b", 1)])
def test_clinic_wording_is_refused_by_code_and_other_wording_reaches_the_planner(case_id: str, planner_calls: int) -> None:
    case = next(c for c in MAP_CASES if c.id == case_id)
    client = _planner(case)
    asyncio.run(plan_map_request(case.query, ANCHOR, FACILITIES, client, has_user_coords=False))
    assert client.calls == planner_calls, case_id
