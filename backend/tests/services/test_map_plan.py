import asyncio
import json
import logging
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

BACKEND_DIR = os.path.join(os.path.dirname(__file__), "..", "..")
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from llm.base import BaseLLMClient, LLMMessage, LLMResponse, ToolDefinition
from models import Facility, LatLng, MapNavResponse
from services.map_plan import MAP_PLAN_SYSTEM_PROMPT, parse_plan, plan_map_request, select_candidates


class FakeLLMClient(BaseLLMClient):
    def __init__(
        self,
        handler: Callable[[list[LLMMessage], list[ToolDefinition] | None, str | None], LLMResponse] | None = None,
        error: Exception | None = None,
    ) -> None:
        self._handler = handler
        self._error = error
        self.calls: list[dict[str, Any]] = []

    @property
    def model_name(self) -> str:
        return "fake-model"

    async def chat(
        self,
        messages: list[LLMMessage],
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.2,
        stop: list[str] | None = None,
        force_tool: str | None = None,
    ) -> LLMResponse:
        self.calls.append(
            {
                "messages": messages,
                "tools": tools,
                "temperature": temperature,
                "stop": stop,
                "force_tool": force_tool,
            }
        )
        if self._error is not None:
            raise self._error
        assert self._handler is not None
        return self._handler(messages, tools, force_tool)


def _make_facility(
    fid: str | None,
    name: str,
    category: str = "hospital",
    lat: float = 43.659,
    lng: float = -79.3887,
    accepted: list[str] | None = None,
    address: str = "200 Elizabeth St",
) -> dict[str, Any]:
    return {
        "id": fid,
        "name": name,
        "category": category,
        "source_facility_type": "general",
        "accepted_severity": accepted if accepted is not None else ["routine", "moderate", "urgent", "emergent"],
        "address": address,
        "lat": lat,
        "lng": lng,
    }


def _emit_tool_response(args: dict[str, Any] | str, name: str = "emit_map_plan") -> LLMResponse:
    serialized = args if isinstance(args, str) else json.dumps(args)
    return LLMResponse(
        content=None,
        tool_calls=[{"id": "call-1", "name": name, "arguments": serialized}],
        finish_reason="tool_calls",
        model="fake-model",
        usage={"prompt_tokens": 10, "completion_tokens": 5},
    )


def test_red_flag_query_never_calls_model_and_returns_hospitals() -> None:
    facilities = [
        _make_facility("clinic-near", "Near Walk-In", category="ambulatory", lat=43.6535, lng=-79.3835, accepted=["routine", "moderate"]),
        _make_facility("hosp-far", "Far General Hospital", category="hospital", lat=43.75, lng=-79.40, accepted=["emergent"]),
        _make_facility("hosp-near", "Toronto General Hospital", category="hospital", lat=43.659, lng=-79.3887, accepted=["emergent"]),
    ]
    llm = FakeLLMClient(error=AssertionError("model must not be called on red flag"))

    res = asyncio.run(
        plan_map_request(
            "I have crushing chest pain",
            LatLng(lat=43.6532, lng=-79.3832),
            facilities,
            llm,
        )
    )

    assert res.outcome == "red_flag"
    assert res.plan is None
    assert len(res.nearby_hospitals) >= 1
    assert res.nearby_hospitals[0].id == "hosp-near"
    assert len(llm.calls) == 0


def test_red_flag_without_anchor_uses_loaded_hospitals_nearest_downtown() -> None:
    facilities = [
        _make_facility("hosp-far", "North York General", category="hospital", lat=43.80, lng=-79.38, accepted=["emergent"]),
        _make_facility("hosp-dt", "Downtown Hospital", category="hospital", lat=43.659, lng=-79.3887, accepted=["emergent"]),
    ]
    llm = FakeLLMClient(error=AssertionError("model must not be called on red flag"))

    res = asyncio.run(plan_map_request("I can't breathe", None, facilities, llm))

    assert res.outcome == "red_flag"
    assert res.plan is None
    assert len(res.nearby_hospitals) >= 1
    assert res.nearby_hospitals[0].id == "hosp-dt"
    assert len(llm.calls) == 0


def test_five_health_sentences_return_empty_or_red_flag() -> None:
    # "kid with fever" and "mom fell and hit her head" are known misses of the red-flag regex;
    # the prompt instructs the model to return an empty steps list for any health/symptom request.
    facilities = [_make_facility("hosp-1", "Toronto General Hospital")]
    llm = FakeLLMClient(handler=lambda _m, _t, _f: _emit_tool_response({"steps": []}))

    sentences = [
        "I have crushing chest pain",
        "I can't breathe properly",
        "His face is drooping and speech is slurred",
        "my kid has a fever",
        "mom fell and hit her head",
    ]
    outcomes: list[str] = []
    for sentence in sentences:
        res = asyncio.run(plan_map_request(sentence, None, facilities, llm))
        outcomes.append(res.outcome)
        assert res.outcome in ("red_flag", "empty")
        assert res.plan is None

    assert outcomes[:3] == ["red_flag", "red_flag", "red_flag"]
    assert outcomes[3:] == ["empty", "empty"]


def test_model_exception_returns_unavailable() -> None:
    facilities = [_make_facility("hosp-1", "Toronto General Hospital")]

    for exc in (RuntimeError("boom"), asyncio.TimeoutError()):
        llm = FakeLLMClient(error=exc)
        res = asyncio.run(plan_map_request("show hospitals", None, facilities, llm))
        assert res.outcome == "unavailable"
        assert res.plan is None
        assert res.nearby_hospitals == []


def test_malformed_tool_output_returns_empty() -> None:
    facilities = [_make_facility("hosp-1", "Toronto General Hospital")]
    bad_responses = [
        _emit_tool_response("{not json"),
        _emit_tool_response({"steps": [{"action": "set_category", "category": "hospital"}]}, name="wrong_tool"),
        LLMResponse(content="no tool", tool_calls=None, finish_reason="stop", model="fake", usage={}),
        _emit_tool_response({"steps": [{"action": "rank_by_wait"}]}),
        _emit_tool_response({"steps": [{"action": "center_view", "target": "downtown", "lat": 43.65}]}),
    ]

    for resp in bad_responses:
        llm = FakeLLMClient(handler=lambda _m, _t, _f, r=resp: r)
        res = asyncio.run(plan_map_request("show hospitals", None, facilities, llm))
        assert res.outcome == "empty"
        assert res.plan is None


def test_valid_plan_returns_plan() -> None:
    facilities = [_make_facility("fac-1", "Toronto General Hospital")]
    llm = FakeLLMClient(
        handler=lambda _m, _t, _f: _emit_tool_response(
            {
                "steps": [
                    {"action": "set_category", "category": "hospital"},
                    {"action": "focus_facility", "target": "fac-1"},
                ]
            }
        )
    )

    res = asyncio.run(plan_map_request("focus Toronto General", None, facilities, llm))

    assert res.outcome == "plan"
    assert res.plan is not None
    assert len(res.plan.steps) == 2
    assert llm.calls[0]["force_tool"] == "emit_map_plan"


def test_shared_cases_tagged_server_are_rejected() -> None:
    cases_path = Path(__file__).resolve().parents[3] / "shared" / "mapNavCases.json"
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    server_cases = [c for c in cases if "server" in c["layers"]]
    assert len(server_cases) > 0

    for case in server_cases:
        parsed = parse_plan(
            case["plan"],
            frozenset(case["facility_ids"]),
            has_user_coords=case["origins"]["hasUserCoords"],
            has_anchor=case["origins"]["hasAnchor"],
        )
        if case["expect"] == "ok":
            assert parsed is not None, f"expected ok for case {case['name']}"
        else:
            assert parsed is None, f"expected rejection ({case['expect']}) for case {case['name']}"


def test_logs_contain_no_query_text(caplog: pytest.LogCaptureFixture) -> None:
    facilities = [_make_facility("fac-1", "Toronto General Hospital")]
    llm = FakeLLMClient(
        handler=lambda _m, _t, _f: _emit_tool_response(
            {"steps": [{"action": "set_category", "category": "hospital"}]}
        )
    )

    with caplog.at_level(logging.DEBUG):
        asyncio.run(
            plan_map_request(
                "CANARY_RF_98765 chest pain",
                LatLng(lat=43.6532, lng=-79.3832),
                facilities,
                llm,
            )
        )
        asyncio.run(
            plan_map_request(
                "CANARY_PLAN_12345 open hospitals",
                LatLng(lat=43.6532, lng=-79.3832),
                facilities,
                llm,
            )
        )

    all_log_text = " ".join(
        [rec.getMessage() + " " + repr(rec.__dict__) for rec in caplog.records]
    )
    assert "CANARY_RF_98765" not in all_log_text
    assert "CANARY_PLAN_12345" not in all_log_text
    assert "43.6532" not in all_log_text
    assert "-79.3832" not in all_log_text
    assert "red_flag" in all_log_text
    assert "plan" in all_log_text


# --- select_candidates: a typed facility name picks at most 8 candidates, generic words never match ---

def _named_facilities() -> list[dict[str, Any]]:
    return [
        _make_facility("f-sinai", "Mount Sinai Hospital"),
        _make_facility("f-sick", "Hospital for Sick Children"),
        _make_facility("f-tgh", "Toronto General Hospital"),
        _make_facility("f-hotel", "H\u00f4tel-Dieu Community Health Centre"),
        _make_facility("f-generic", "Community Health Centre"),
    ]


@pytest.mark.parametrize("query", ["hospitals within 3 km", "nearest pharmacy", "clear filters", "show open now"])
def test_select_candidates_empty_when_query_names_no_facility(query: str) -> None:
    assert select_candidates(query, _named_facilities()) == []


def test_select_candidates_finds_typed_name_ignoring_case_punctuation_and_accents() -> None:
    assert [c["id"] for c in select_candidates("Show MOUNT, Sinai!", _named_facilities())] == ["f-sinai"]
    assert [c["id"] for c in select_candidates("focus hotel dieu", _named_facilities())] == ["f-hotel"]


def test_select_candidates_returns_index_entries() -> None:
    entry = select_candidates("mount sinai", _named_facilities())[0]
    assert entry == {"id": "f-sinai", "name": "Mount Sinai Hospital", "category": "hospital", "address": "200 Elizabeth St"}


@pytest.mark.parametrize("query", ["hospital", "health centre", "community care services", "the hospital of the city"])
def test_select_candidates_generic_words_alone_match_nothing(query: str) -> None:
    assert select_candidates(query, _named_facilities()) == []


def test_select_candidates_requires_half_of_distinctive_words() -> None:
    facilities = [_make_facility("f-3", "Alpha Beta Gamma Hospital")]
    assert select_candidates("alpha", facilities) == []
    assert [c["id"] for c in select_candidates("alpha beta", facilities)] == ["f-3"]
    two_words = [_make_facility("f-2", "Alpha Beta Clinic")]
    assert [c["id"] for c in select_candidates("alpha", two_words)] == ["f-2"]


def test_select_candidates_orders_by_matched_words_then_name_then_id() -> None:
    facilities = [
        _make_facility("f-b", "Beta Centre"),
        _make_facility("f-a2", "Alpha Beta Clinic"),
        _make_facility("f-a1", "Alpha Beta Clinic"),
        _make_facility("f-a", "Alpha Clinic"),
    ]
    got = [c["id"] for c in select_candidates("alpha beta", facilities)]
    assert got == ["f-a1", "f-a2", "f-a", "f-b"]


def test_select_candidates_caps_at_limit() -> None:
    facilities = [_make_facility(f"f-{i:02d}", f"Maple Clinic {i}") for i in range(12)]
    assert len(select_candidates("maple", facilities)) == 8
    assert len(select_candidates("maple", facilities, limit=3)) == 3


def test_select_candidates_skips_entries_without_id_or_distinctive_words() -> None:
    model_without_id = Facility(
        name="Maple Clinic", category="ambulatory", source_facility_type="clinic",
        accepted_severity=["routine"], address="10 Queen St", lat=43.65, lng=-79.38, id=None,
    )
    facilities = [
        _make_facility(None, "Maple Dict None Id"),
        _make_facility("", "Maple Dict Empty Id"),
        _make_facility("f-only-generic", "Community Health Centre"),
        model_without_id,
        _make_facility("f-ok", "Maple Clinic"),
    ]
    assert [c["id"] for c in select_candidates("maple community health centre", facilities)] == ["f-ok"]


# --- plan_map_request sends candidates only, and logs why the model call failed ---

def _user_payload(llm: FakeLLMClient) -> dict[str, Any]:
    return json.loads(llm.calls[0]["messages"][1].content)


def _plan_llm() -> FakeLLMClient:
    return FakeLLMClient(handler=lambda _m, _t, _f: _emit_tool_response({"steps": [{"action": "set_category", "category": "hospital"}]}))


def test_payload_carries_only_candidates() -> None:
    facilities = _named_facilities()

    no_name = _plan_llm()
    asyncio.run(plan_map_request("hospitals within 3 km", None, facilities, no_name))
    payload = _user_payload(no_name)
    assert payload["candidates"] == []
    assert "facilities" not in payload

    typed = _plan_llm()
    asyncio.run(plan_map_request("show mount sinai", None, facilities, typed))
    assert [c["id"] for c in _user_payload(typed)["candidates"]] == ["f-sinai"]


def test_model_can_reference_a_candidate_id() -> None:
    llm = FakeLLMClient(handler=lambda _m, _t, _f: _emit_tool_response({"steps": [{"action": "focus_facility", "target": "f-sinai"}]}))
    res = asyncio.run(plan_map_request("show mount sinai", None, _named_facilities(), llm))
    assert res.outcome == "plan"


def test_model_cannot_reference_a_non_candidate_id() -> None:
    llm = FakeLLMClient(handler=lambda _m, _t, _f: _emit_tool_response({"steps": [{"action": "focus_facility", "target": "f-tgh"}]}))
    res = asyncio.run(plan_map_request("show mount sinai", None, _named_facilities(), llm))
    assert res.outcome == "empty"
    assert res.plan is None


class _StatusError(Exception):
    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


def test_unavailable_logs_reason_without_message_or_query(caplog: pytest.LogCaptureFixture) -> None:
    error = _StatusError("SECRET_ORG_MESSAGE_424242 request too large", 413)
    with caplog.at_level(logging.DEBUG):
        res = asyncio.run(plan_map_request("CANARY_QUERY_777 hospitals", None, _named_facilities(), FakeLLMClient(error=error)))
        asyncio.run(plan_map_request("hospitals", None, _named_facilities(), FakeLLMClient(error=RuntimeError("boom"))))

    assert res.outcome == "unavailable"
    records = [r for r in caplog.records if r.getMessage() == "map_plan_outcome" and getattr(r, "outcome", "") == "unavailable"]
    assert [getattr(r, "reason", None) for r in records] == ["_StatusError", "RuntimeError"]
    assert [getattr(r, "status_code", None) for r in records] == [413, None]
    all_text = " ".join(r.getMessage() + " " + repr(r.__dict__) for r in caplog.records)
    assert "SECRET_ORG_MESSAGE_424242" not in all_text
    assert "CANARY_QUERY_777" not in all_text


# --- payload budget contract tests against the demo seed ---

def _load_seed_facilities() -> list[dict[str, Any]]:
    env_path = os.environ.get("FACILITIES_SEED_PATH")
    seed_path = (
        Path(env_path)
        if env_path
        else Path(__file__).resolve().parents[3] / "artifacts" / "demo-seed" / "facilities_clean.json"
    )
    if not seed_path.is_file():
        pytest.skip("demo seed not available: set FACILITIES_SEED_PATH")
    records = json.loads(seed_path.read_text(encoding="utf-8"))
    facilities: list[dict[str, Any]] = []
    for rec in records:
        item: dict[str, Any] = {
            "id": rec["facility_id"],
            "name": rec["facility_name"],
            "category": rec["category"],
            "address": rec["address"],
        }
        for optional_key in ("lat", "lng", "accepted_severity"):
            if optional_key in rec:
                item[optional_key] = rec[optional_key]
        facilities.append(item)
    return facilities


def _run_plan_and_measure(query: str, facilities: list[dict[str, Any]]) -> tuple[int, dict[str, Any]]:
    llm = _plan_llm()
    asyncio.run(plan_map_request(query, None, facilities, llm))
    total = sum(len(m.content) for m in llm.calls[0]["messages"])
    return total, _user_payload(llm)


def test_payload_budget_no_match_on_full_seed() -> None:
    facilities = _load_seed_facilities()
    assert len(facilities) > 100
    total, _ = _run_plan_and_measure("hospitals within 3 km", facilities)
    assert total < 4000, f"payload was {total} chars"


def test_payload_budget_eight_long_names() -> None:
    facilities = _load_seed_facilities()
    longest = sorted(facilities, key=lambda f: len(f["name"]), reverse=True)[:8]
    query = " and ".join(f["name"] for f in longest)
    total, payload = _run_plan_and_measure(query, facilities)
    n = len(payload["candidates"])
    assert n <= 8, f"payload was {total} chars with {n} candidates"
    assert total < 8000, f"payload was {total} chars with {n} candidates"


def test_prompt_tells_model_to_use_the_candidate_id_for_a_named_facility() -> None:
    assert "names a candidate" in MAP_PLAN_SYSTEM_PROMPT
    assert "focus_facility" in MAP_PLAN_SYSTEM_PROMPT.split("names a candidate")[1].split("\n")[0]


_USER_ORIGIN_PLAN = {"steps": [{"action": "search_facilities", "category": "hospital", "open_now": False, "origin": "user", "radius_km": 3, "sort": "distance", "limit": 5}]}


def test_origin_user_is_dropped_unless_the_caller_has_gps() -> None:
    facilities = [_make_facility("hosp-1", "Toronto General Hospital")]

    def run(**kwargs: Any) -> str:
        llm = FakeLLMClient(handler=lambda _m, _t, _f: _emit_tool_response(_USER_ORIGIN_PLAN))
        return asyncio.run(plan_map_request("hospitals within 3 km", None, facilities, llm, **kwargs)).outcome

    assert run() == "empty"  # the safe default: no GPS unless the caller says so
    assert run(has_user_coords=False) == "empty"
    assert run(has_user_coords=True) == "plan"


def test_payload_tells_the_model_whether_gps_exists() -> None:
    facilities = [_make_facility("hosp-1", "Toronto General Hospital")]
    for flag in (False, True):
        llm = FakeLLMClient(handler=lambda _m, _t, _f: _emit_tool_response(_USER_ORIGIN_PLAN))
        asyncio.run(plan_map_request("hospitals", None, facilities, llm, has_user_coords=flag))
        payload = json.loads(llm.calls[0]["messages"][1].content)
        assert payload["has_user_coords"] is flag


def test_unsupported_place_types_are_empty_without_a_model_call() -> None:
    facilities = [_make_facility("hosp-1", "Toronto General Hospital")]
    for query in ("nearest pharmacy", "Where is a DENTIST open now", "closest drugstore please", "pharmacies within 2 km"):
        llm = FakeLLMClient(error=AssertionError("model must not be called for an unsupported place type"))
        res = asyncio.run(plan_map_request(query, None, facilities, llm))
        assert res.outcome == "empty", query
        assert res.plan is None
        assert llm.calls == []


def test_supported_queries_still_reach_the_model() -> None:
    facilities = [_make_facility("hosp-1", "Toronto General Hospital")]
    for query in ("show hospitals", "Mount Sinai Hospital", "community health centres near me"):
        llm = FakeLLMClient(handler=lambda _m, _t, _f: _emit_tool_response({"steps": [{"action": "set_category", "category": "hospital"}]}))
        asyncio.run(plan_map_request(query, None, facilities, llm))
        assert len(llm.calls) == 1, query


def test_prompt_says_place_searches_are_not_clinical_advice() -> None:
    # Seen live: "nearest clinic" got an empty plan because the model read rule 3 as clinical advice. Rule 3 must carve
    # out requests for a KIND of place, and the prompt must not map "clinic" to ambulatory (the data has no walk-in type).
    rule3 = MAP_PLAN_SYSTEM_PROMPT.split("3. ")[1].split("\n4. ")[0]
    assert "place search" in rule3 and "not clinical advice" in rule3, "rule 3 must exempt searches for a kind of place"
    assert "community health centre" in rule3 and "family health team" in rule3
    assert "clinic" not in MAP_PLAN_SYSTEM_PROMPT.lower().replace("clinical", ""), "the prompt must not map clinic to a category"


_KIND_FACILITIES = [
    _make_facility("hosp-1", "Toronto General Hospital"),
    _make_facility("np-1", "Davenport Perth Nurse Practitioner Led Clinic", category="ambulatory"),
]
_NO_MODEL = "model must not be called when the code decides"


@pytest.mark.parametrize(
    "query",
    ["nearest clinic", "clinics", "nearest walk-in clinic", "walking clinics near me", "urgent care", "WALK IN", "walk-in-clinic", "urgent-care", "walkin clinic", "walk-in clinics within 5 km", "walk-ins near me"],
)
def test_kinds_the_data_lacks_are_refused_by_code_with_a_reason(query: str) -> None:
    llm = FakeLLMClient(error=AssertionError(_NO_MODEL))
    res = asyncio.run(plan_map_request(query, None, _KIND_FACILITIES, llm))
    assert res.outcome == "empty" and res.plan is None and res.nearby_hospitals == []
    assert res.reason == "kind_not_in_data"
    assert llm.calls == []


@pytest.mark.parametrize(
    "query",
    ["urgent care hospital", "walk-in hospital", "mental health clinic", "addiction clinic", "hospitals within 5 km", "community health centres", "ambulatory care", "nearest nurse practitioner led clinic", "nurse practitioner clinic", "family doctor clinic", "walk-in clinic in Toronto General"],
)
def test_other_place_words_or_a_named_facility_still_reach_the_model(query: str) -> None:
    llm = FakeLLMClient(handler=lambda _m, _t, _f: _emit_tool_response({"steps": [{"action": "set_category", "category": "hospital"}]}))
    res = asyncio.run(plan_map_request(query, None, _KIND_FACILITIES, llm))
    assert len(llm.calls) == 1, query
    assert res.reason is None


def test_red_flag_text_with_clinic_is_still_red_flag() -> None:
    llm = FakeLLMClient(error=AssertionError(_NO_MODEL))
    res = asyncio.run(plan_map_request("crushing chest pain, nearest walk-in clinic", None, _KIND_FACILITIES, llm))
    assert res.outcome == "red_flag" and res.reason is None


def test_unsupported_place_carries_its_reason() -> None:
    llm = FakeLLMClient(error=AssertionError(_NO_MODEL))
    res = asyncio.run(plan_map_request("nearest pharmacy", None, _KIND_FACILITIES, llm))
    assert res.outcome == "empty" and res.reason == "unsupported_place"


def test_an_empty_plan_from_the_model_has_no_reason() -> None:
    llm = FakeLLMClient(handler=lambda _m, _t, _f: _emit_tool_response({"steps": []}))
    res = asyncio.run(plan_map_request("show me something nice", None, _KIND_FACILITIES, llm))
    assert res.outcome == "empty" and res.reason is None


@pytest.mark.parametrize("outcome", ["plan", "red_flag", "unavailable"])
def test_reason_is_only_allowed_on_an_empty_outcome(outcome: str) -> None:
    with pytest.raises(ValidationError):
        MapNavResponse(outcome=outcome, reason="kind_not_in_data")
    assert MapNavResponse(outcome="empty", reason="kind_not_in_data").reason == "kind_not_in_data"


def test_kind_refusal_is_logged_with_its_reason(caplog: pytest.LogCaptureFixture) -> None:
    llm = FakeLLMClient(error=AssertionError(_NO_MODEL))
    with caplog.at_level(logging.INFO):
        asyncio.run(plan_map_request("nearest clinic", None, _KIND_FACILITIES, llm))
    assert any(getattr(r, "reason", None) == "kind_not_in_data" for r in caplog.records)


def _search_step(**over: Any) -> dict[str, Any]:
    step: dict[str, Any] = {"action": "search_facilities", "category": "ambulatory", "open_now": True, "origin": "anchor", "radius_km": 10, "sort": "distance", "limit": 5}
    step.update(over)
    return step


def test_missing_search_radius_or_limit_gets_the_defaults_instead_of_rejecting_the_plan() -> None:
    # Seen live: "community health centres open now" (the original live query was a walk-in one, now refused) sometimes came back with radius_km null, and the whole plan was thrown away.
    facilities = [_make_facility("hosp-1", "Toronto General Hospital")]
    for over in ({"radius_km": None}, {"limit": None}, {"radius_km": None, "limit": None}):
        llm = FakeLLMClient(handler=lambda _m, _t, _f, o=over: _emit_tool_response({"steps": [_search_step(**o)]}))
        res = asyncio.run(plan_map_request("community health centres open now", LatLng(lat=43.65, lng=-79.38), facilities, llm))
        assert res.outcome == "plan", over
        assert res.plan is not None
        step = res.plan.steps[0]
        assert step.radius_km == 10 and step.limit == 5


def test_parse_plan_itself_stays_strict_about_a_null_radius() -> None:
    assert parse_plan({"steps": [_search_step(radius_km=None)]}, frozenset(), has_user_coords=False, has_anchor=True) is None


def test_other_invalid_search_values_are_still_rejected() -> None:
    for over in ({"radius_km": 0}, {"radius_km": "ten"}, {"radius_km": 500}, {"limit": 0}, {"limit": True}):
        assert parse_plan({"steps": [_search_step(**over)]}, frozenset(), has_user_coords=False, has_anchor=True) is None, over


def test_prompt_tells_the_model_the_radius_is_a_number() -> None:
    assert "radius_km" in MAP_PLAN_SYSTEM_PROMPT and "never null" in MAP_PLAN_SYSTEM_PROMPT
