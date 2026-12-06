import asyncio
import json
import logging

import pytest

from llm.base import BaseLLMClient, LLMResponse
from llm.prompts import build_system_prompt
from services.llm_agent import LLMAgent, _sufficiency_view
from services.triage_state import required_items

HISTORY = [
    {"role": "user", "content": "I feel unwell"}, {"role": "assistant", "content": "Since when?"},
    {"role": "user", "content": "an hour"}, {"role": "assistant", "content": "Anything else?"},
    {"role": "user", "content": "just tired"}, {"role": "assistant", "content": "Okay."},
]


# A conversation that is already under way: the first message of an enforced conversation is answered by code
# with the fixed screen and no model call, so tests of the model path start one turn later.
PRIOR = [{"role": "user", "content": "hello"}, {"role": "assistant", "content": "ok"}]


def _call(name: str, args: dict | str) -> dict:
    return {"id": name, "name": name, "arguments": args if isinstance(args, str) else json.dumps(args)}


def _resp(content: str | None = None, *calls: dict) -> LLMResponse:
    return LLMResponse(content=content, tool_calls=list(calls) or None,
                       finish_reason="tool_calls" if calls else "stop", model="fake", usage={})


def _triage(severity: str = "moderate") -> dict:
    return _call("triage_response", {"severity": severity, "reasoning": "r", "information_sufficient": True})


def _report(facts: list[dict] | None = None, asking: str = "") -> dict:
    return _call("report_facts", {"complaint_code": "", "facts": facts or [], "asking": asking})


class _Recorder(BaseLLMClient):
    def __init__(self, *responses: LLMResponse) -> None:
        self._responses = list(responses)
        self.calls: list[dict] = []

    @property
    def model_name(self) -> str:
        return "fake"

    async def chat(self, messages, tools=None, temperature=0.2, stop=None, force_tool=None) -> LLMResponse:
        self.calls.append({"messages": messages, "tools": [t.name for t in tools or []], "force_tool": force_tool})
        return self._responses[min(len(self.calls), len(self._responses)) - 1]


def _respond(client: _Recorder, message: str, history: list[dict]) -> dict:
    return asyncio.run(LLMAgent(client=client).respond(message, history))


def _records(caplog: pytest.LogCaptureFixture, name: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.message == name]


def test_off_mode_never_offers_report_facts_and_prompt_unchanged(monkeypatch) -> None:
    monkeypatch.delenv("TRIAGE_SUFFICIENCY", raising=False)
    client = _Recorder(_resp("How long has it lasted?"))
    _respond(client, "my head hurts", [])
    call = client.calls[0]
    assert call["tools"] == ["triage_response"]
    system = call["messages"][0].content
    assert "report_facts" not in system and system.startswith(build_system_prompt(4, "legacy", False))


@pytest.mark.parametrize("mode", ["shadow", "enforce"])
def test_shadow_and_enforce_offer_report_facts_and_the_prompt_block(monkeypatch, mode: str) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", mode)
    client = _Recorder(_resp("How long has it lasted?"))
    _respond(client, "my head hurts", PRIOR)
    call = client.calls[0]
    assert call["tools"] == ["triage_response", "report_facts"]
    assert "report_facts" in call["messages"][0].content


def test_shadow_logs_decision_and_does_not_change_reply(monkeypatch, caplog) -> None:
    # same scripted answers with and without a report_facts call riding along: the result must be equal
    monkeypatch.delenv("TRIAGE_SUFFICIENCY", raising=False)
    off_followup = _respond(_Recorder(_resp("How long has it lasted?")), "my head hurts", [])
    off_triage = _respond(_Recorder(_resp(None, _triage("moderate")), _resp("Go to a clinic.")), "just tired", HISTORY)

    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "shadow")
    facts = [{"item_id": "u:choking", "status": "answered", "quote": "my head hurts"}]
    with caplog.at_level(logging.INFO, logger="services.llm_agent"):
        on_followup = _respond(_Recorder(_resp("How long has it lasted?", _report(facts, "u:breathing"))), "my head hurts", [])
        on_triage = _respond(_Recorder(_resp(None, _triage("moderate"), _report()), _resp("Go to a clinic.")), "just tired", HISTORY)

    assert on_followup == off_followup  # a report_facts-only side call is not an "unexpected tool call"
    assert on_triage == off_triage
    events = _records(caplog, "sufficiency_shadow")
    assert len(events) == 2
    first = events[0]
    assert first.decision_action == "ask" and first.actual_action == "followup"
    assert first.asking == "u:breathing" and first.user_turns == 0
    assert "u:choking" not in first.missing and "u:breathing" in first.missing
    assert events[1].actual_action == "triage" and events[1].user_turns == 3
    assert all(r.levelno == logging.WARNING for r in events)


def test_shadow_malformed_report_counts_as_no_report(monkeypatch, caplog) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "shadow")
    client = _Recorder(_resp("How long?", _call("report_facts", "{not json")))
    with caplog.at_level(logging.INFO, logger="services.llm_agent"):
        result = _respond(client, "my head hurts", [])
    assert result["turn_type"] == "followup" and result["response"] == "How long?"
    (event,) = _records(caplog, "sufficiency_shadow")
    assert sum(m.startswith('u:') for m in event.missing) == 8


def test_off_mode_logs_nothing(monkeypatch, caplog) -> None:
    monkeypatch.delenv("TRIAGE_SUFFICIENCY", raising=False)
    with caplog.at_level(logging.INFO, logger="services.llm_agent"):
        _respond(_Recorder(_resp("How long?")), "my head hurts", [])
    assert _records(caplog, "sufficiency_shadow") == []


def test_sufficiency_view_verifies_quotes_and_regex() -> None:
    known, required, decision = _sufficiency_view(None, ["hello"], 0, max_followups=4)
    assert known == {} and len([r for r in required if r.source == 'universal']) == 8 and decision.action == "ask"
    report = {"complaint_code": "", "facts": [{"item_id": "u:choking", "status": "answered", "quote": "not said"}], "asking": ""}
    assert _sufficiency_view(report, ["hello"], 0, max_followups=4)[0] == {}
    known, _, _ = _sufficiency_view(None, ["I have chest pain"], 0, max_followups=4)
    assert set(known) == {"u:chest_pain"}
    _, _, capped = _sufficiency_view(None, ["hello"], 4, max_followups=4)
    assert capped.action == "classify_with_gaps"
    assert tuple(required_items(None)) == required


# ---- enforce (Task 5) -------------------------------------------------------------------------

from services.llm_agent import capped_reply_fingerprint
from services.triage_state import BASIC_IDS, SAFE_FAILURE_LINE, SCREEN_QUESTION, UNIVERSAL_QUESTIONS

GENERIC_LINES = (
    "Could you tell me more about your symptoms?",
    "I need a bit more information. Can you describe your symptoms?",
)
NEUTRAL = "my head hurts and I feel tired"


def _all_reported(text: str) -> dict:
    """A report that answers all 8 universal items with one quote found in `text`."""
    quote = text.split(",")[0]
    facts = [{"item_id": f"u:{c}", "status": "answered", "quote": quote} for c in UNIVERSAL_QUESTIONS]
    facts += [{"item_id": i, "status": "answered", "quote": quote} for i in (*BASIC_IDS, "m:probe")]
    return _report(facts)


def _grow(history: list[dict], user: str, result: dict) -> list[dict]:
    return [*history, {"role": "user", "content": user}, {"role": "assistant", "content": result["response"]}]


def test_enforce_classifies_on_turn_one_when_all_items_reported_with_valid_quotes(monkeypatch) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")
    client = _Recorder(_resp(None, _triage("routine"), _all_reported(NEUTRAL)), _resp("Rest and see a pharmacist."))
    result = _respond(client, NEUTRAL, PRIOR)
    assert result["turn_type"] == "triage" and result["severity"] == "routine"
    assert result["sufficiency"]["covered"] is True and result["sufficiency"]["missing"] == []


def test_enforce_suppresses_classification_when_items_missing_and_asks_fixed_question(monkeypatch) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")
    client = _Recorder(_resp("Anything else going on?", _triage("routine"), _report()))
    result = _respond(client, NEUTRAL, HISTORY)  # 3 user turns: the old min-turn gate would let this through
    assert result["turn_type"] == "followup" and result["severity"] is None
    assert result["response"].startswith(SCREEN_QUESTION)
    assert result["sufficiency"]["replaced_question"] is True
    assert result["sufficiency"]["missing"][0] == "u:chest_pain"
    assert sum(m.startswith("u:") for m in result["sufficiency"]["missing"]) == 8


def test_enforce_sends_the_fixed_screen_even_when_the_model_words_it_differently(monkeypatch) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")
    client = _Recorder(_resp("Is there any pain in your chest?", _report(asking="u:screen")))
    result = _respond(client, NEUTRAL, [])
    assert result["response"].startswith(SCREEN_QUESTION)
    assert result["sufficiency"]["replaced_question"] is True


@pytest.mark.parametrize("response", [
    _resp(None, _triage("routine"), _report()),            # suppressed classification, no text
    _resp(None, _call("something_else", {})),               # unexpected tool call
    _resp(None),                                            # nothing at all
])
def test_enforce_never_shows_generic_line(monkeypatch, response: LLMResponse) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")
    result = _respond(_Recorder(response), NEUTRAL, [])
    assert result["response"] not in GENERIC_LINES and result["response"].startswith(SCREEN_QUESTION)


def test_enforce_reclassifies_instead_of_generic_line_when_nothing_is_missing(monkeypatch) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")
    client = _Recorder(_resp(None, _all_reported(NEUTRAL)), _resp(None, _triage("moderate")), _resp("See a clinic."))
    result = _respond(client, NEUTRAL, PRIOR)
    assert result["turn_type"] == "triage" and result["severity"] == "moderate"
    assert client.calls[1]["force_tool"] == "triage_response"


def test_enforce_replaces_reask_of_answered_item(monkeypatch, caplog) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")
    text = "my head hurts, no choking"
    facts = [{"item_id": "u:choking", "status": "answered", "quote": "no choking"}]
    client = _Recorder(_resp("Are you choking?", _report(facts, "u:choking")))
    with caplog.at_level(logging.INFO, logger="services.llm_agent"):
        result = _respond(client, text, PRIOR)
    assert result["response"].startswith(SCREEN_QUESTION)
    assert result["sufficiency"]["replaced_question"] is True
    assert len(_records(caplog, "sufficiency_reask_blocked")) == 1


def test_provider_without_report_facts_asks_until_cap_and_never_ends_routine(monkeypatch) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")
    history: list[dict] = []
    final = None
    for turn in range(6):
        client = _Recorder(_resp(None, _triage("routine")), _resp("You are fine."))
        result = _respond(client, f"{NEUTRAL} turn {turn}", history)
        if result["turn_type"] == "triage":
            final = result
            break
        assert result["severity"] is None
        history = _grow(history, f"{NEUTRAL} turn {turn}", result)
    assert final is not None and final["severity"] != "routine"
    assert final["severity"] == "moderate"


def test_cap_with_gaps_raises_routine_to_moderate_and_appends_line(monkeypatch) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")
    history = [m for i in range(5) for m in ({"role": "user", "content": f"{NEUTRAL} {i}"}, {"role": "assistant", "content": "ok"})]
    result = _respond(_Recorder(_resp(None, _triage("routine"), _report()), _resp("You are fine.")), NEUTRAL, history)
    assert result["severity"] == "moderate" and result["response"].endswith(SAFE_FAILURE_LINE)
    assert sum(m.startswith("u:") for m in result["sufficiency"]["missing"]) == 8


@pytest.mark.parametrize("severity", ["urgent", "emergent"])
def test_cap_with_gaps_keeps_urgent_and_emergent(monkeypatch, severity: str) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")
    history = [m for i in range(5) for m in ({"role": "user", "content": f"{NEUTRAL} {i}"}, {"role": "assistant", "content": "ok"})]
    result = _respond(_Recorder(_resp(None, _triage(severity), _report()), _resp("Go now.")), NEUTRAL, history)
    assert result["severity"] == severity and SAFE_FAILURE_LINE not in result["response"]


def test_emergent_bypasses_gate_with_gaps(monkeypatch) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")
    result = _respond(_Recorder(_resp(None, _triage("emergent"), _report()), _resp("Go now.")), NEUTRAL, PRIOR)
    assert result["turn_type"] == "triage" and result["severity"] == "emergent"


def test_off_mode_still_uses_min_turns(monkeypatch) -> None:
    monkeypatch.delenv("TRIAGE_SUFFICIENCY", raising=False)
    result = _respond(_Recorder(_resp(None, _triage("routine"))), NEUTRAL, [])
    assert result["turn_type"] == "followup" and result["response"] == "Could you tell me more about your symptoms?"
    assert "sufficiency" not in result


def test_fingerprint_covers_the_safe_failure_line_only_when_enforcing(monkeypatch) -> None:
    monkeypatch.delenv("TRIAGE_SUFFICIENCY", raising=False)
    off = capped_reply_fingerprint()
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "shadow")
    assert capped_reply_fingerprint() == off
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")
    assert SAFE_FAILURE_LINE in capped_reply_fingerprint() and SAFE_FAILURE_LINE not in off


def _four_turns() -> list[dict]:
    return [m for i in range(5) for m in ({"role": "user", "content": f"{NEUTRAL} {i}"}, {"role": "assistant", "content": "ok"})]


def test_forced_turn_still_receives_the_report_so_covered_routine_stays_routine(monkeypatch) -> None:
    # At the cap the old path forces triage_response, which would hide report_facts and make every item look missing.
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")
    client = _Recorder(_resp(None, _triage("routine"), _all_reported(NEUTRAL)), _resp("You are fine."))
    result = _respond(client, NEUTRAL, _four_turns())
    assert client.calls[0]["force_tool"] is None and "report_facts" in client.calls[0]["tools"]
    assert result["severity"] == "routine" and SAFE_FAILURE_LINE not in result["response"]


def test_forced_turn_falls_back_to_a_hard_forced_call_when_the_model_skips_classifying(monkeypatch) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")
    client = _Recorder(_resp("Tell me more."), _resp(None, _triage("urgent")), _resp("Go to urgent care."))
    result = _respond(client, NEUTRAL, _four_turns())
    assert client.calls[1]["force_tool"] == "triage_response"
    assert result["turn_type"] == "triage" and result["severity"] == "urgent"


def test_the_hard_forced_retry_tells_the_model_to_call_only_triage_response(monkeypatch) -> None:
    """Groq answers 400 when a forced call comes back as report_facts (not in that request's tools),
    so the retry must offer triage_response only and say so in the last message."""
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")
    client = _Recorder(_resp(None, _all_reported(NEUTRAL)), _resp(None, _triage("moderate")), _resp("See a clinic."))
    _respond(client, NEUTRAL, PRIOR)
    soft, hard = client.calls[0], client.calls[1]
    assert hard["force_tool"] == "triage_response" and hard["tools"] == ["triage_response"]
    assert hard["messages"][-1].role == "user" and "report_facts" in hard["messages"][-1].content
    assert "report_facts" in soft["tools"] and soft["messages"][-1].content == NEUTRAL


RED_FLAG_TEXT = "I have crushing chest pain and my left arm is numb"


def _red_flag_turn(monkeypatch, model_severity: str, mismatch: str) -> dict:
    """Enforce, floor in shadow (production), model calls triage_response with open items."""
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")
    monkeypatch.setenv("RED_FLAG_FLOOR_MODE", "shadow")
    monkeypatch.setenv("EMERGENCY_MISMATCH_MODE", mismatch)
    client = _Recorder(_resp("Please rest.", _triage(model_severity), _report()), _resp("Please rest."))
    return _respond(client, RED_FLAG_TEXT, PRIOR)


def test_a_red_flag_text_is_not_held_by_the_stop_rule_and_the_mismatch_rule_raises_it(monkeypatch) -> None:
    result = _red_flag_turn(monkeypatch, "urgent", "enforce")
    assert result["severity"] == "emergent" and "911" in result["response"]


def test_a_red_flag_text_is_classified_not_held_whatever_the_model_called(monkeypatch) -> None:
    result = _red_flag_turn(monkeypatch, "routine", "shadow")  # same as flag off: the model's call stands
    assert result["turn_type"] == "triage" and result["severity"] == "routine"


def test_the_bypass_is_logged_with_categories_and_no_text(monkeypatch, caplog) -> None:
    with caplog.at_level(logging.WARNING):
        _red_flag_turn(monkeypatch, "urgent", "enforce")
    rows = _records(caplog, "triage_stop_rule_bypassed_red_flag")
    assert len(rows) == 1 and "chest_pain" in rows[0].categories
    assert RED_FLAG_TEXT not in json.dumps(rows[0].__dict__, default=str)
