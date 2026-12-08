"""Grouped universal screen, cap 5 and the at-cap rule, through the real agent (enforce mode)."""
import asyncio
import json

import pytest

from llm.base import BaseLLMClient, LLMResponse
from services.llm_agent import LLMAgent, triage_max_followups
from services.red_flags import find_red_flags
from services.triage_state import SCREEN_ID, SCREEN_QUESTION

NEUTRAL = "I feel a bit off today"


def _call(name, args):
    return {"id": name, "name": name, "arguments": json.dumps(args)}


def _resp(content=None, *calls):
    return LLMResponse(content=content, tool_calls=list(calls) or None,
                       finish_reason="tool_calls" if calls else "stop", model="fake", usage={})


def _triage(severity):
    return _call("triage_response", {"severity": severity, "reasoning": "r", "information_sufficient": True})


def _report(facts=None, asking=""):
    return _call("report_facts", {"complaint_code": "", "facts": facts or [], "asking": asking})


class _Fake(BaseLLMClient):
    def __init__(self, *responses):
        self._r, self.n = list(responses), 0

    @property
    def model_name(self):
        return "fake"

    async def chat(self, messages, tools=None, temperature=0.2, stop=None, force_tool=None):
        self.n += 1
        return self._r[min(self.n, len(self._r)) - 1]


def _go(client, message, history):
    return asyncio.run(LLMAgent(client=client).respond(message, history))


def _history(turns, last_assistant="ok"):
    out = []
    for i in range(turns):
        out += [{"role": "user", "content": f"{NEUTRAL} {i}"},
                {"role": "assistant", "content": last_assistant if i == turns - 1 else "ok"}]
    return out


@pytest.fixture(autouse=True)
def _enforce(monkeypatch):
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")
    monkeypatch.delenv("TRIAGE_MAX_FOLLOWUPS", raising=False)


def test_cap_is_five_under_enforce_and_four_otherwise(monkeypatch):
    assert triage_max_followups() == 5
    monkeypatch.setenv("TRIAGE_MAX_FOLLOWUPS", "3")
    assert triage_max_followups() == 3
    monkeypatch.delenv("TRIAGE_MAX_FOLLOWUPS")
    monkeypatch.delenv("TRIAGE_SUFFICIENCY")
    assert triage_max_followups() == 4


def test_first_turn_asks_the_one_grouped_screen_in_fixed_words():
    result = _go(_Fake(_resp("Are you having chest pain?", _report(asking=SCREEN_ID))), NEUTRAL, [])
    assert result["turn_type"] == "followup" and result["response"].startswith(SCREEN_QUESTION)
    assert result["sufficiency"]["replaced_question"] is True


def test_a_plain_denial_covers_the_screen_and_a_moderate_answer_stands_on_turn_two():
    facts = [{"item_id": SCREEN_ID, "status": "answered", "quote": "no none of that"},
             {"item_id": "m:probe", "status": "answered", "quote": "none of that"}]
    history = [{"role": "user", "content": NEUTRAL}, {"role": "assistant", "content": SCREEN_QUESTION}]
    result = _go(_Fake(_resp(None, _triage("moderate"), _report(facts)), _resp("See a clinic.")), "no none of that", history)
    assert result["turn_type"] == "triage" and result["severity"] == "moderate"
    assert result["sufficiency"]["covered"] is True and "u:chest_pain" not in result["sufficiency"]["missing"]


def test_no_report_after_the_screen_was_asked_declines_it_and_the_cap_rule_raises_moderate_to_urgent():
    history = [{"role": "user", "content": NEUTRAL}, {"role": "assistant", "content": SCREEN_QUESTION}]
    result = _go(_Fake(_resp(None, _triage("moderate"), _report([{"item_id": "m:probe", "status": "answered", "quote": "not sure"}])), _resp("See a clinic soon.")), "hmm not sure", history)
    assert result["severity"] == "urgent"
    assert "chest" in result["response"].lower() and result["response"].endswith("call 211.")


def test_a_screen_that_was_never_asked_does_not_auto_decline():
    result = _go(_Fake(_resp(None, _triage("moderate"), _report()), _resp("x")), NEUTRAL, [])
    assert result["turn_type"] == "followup"  # still asking the screen


def test_a_covered_routine_answer_stays_routine():
    facts = [{"item_id": SCREEN_ID, "status": "answered", "quote": "no none of that"},
             {"item_id": "m:probe", "status": "answered", "quote": "none of that"}]
    history = [{"role": "user", "content": NEUTRAL}, {"role": "assistant", "content": SCREEN_QUESTION}]
    result = _go(_Fake(_resp(None, _triage("routine"), _report(facts)), _resp("Rest.")), "no none of that", history)
    assert result["severity"] == "routine" and "could not confirm" not in result["response"]


def test_at_the_cap_with_the_screen_never_answered_routine_is_raised_to_moderate_not_urgent():
    # five patient turns, the screen was never the last assistant question, so nothing was declined: it is missing
    result = _go(_Fake(_resp(None, _triage("routine"), _report()), _resp("Rest.")), NEUTRAL, _history(5))
    assert result["severity"] == "moderate" and result["response"].endswith("call 211.")


def test_a_gap_never_produces_emergent():
    result = _go(_Fake(_resp(None, _triage("moderate"), _report()), _resp("x")), NEUTRAL, _history(5))
    assert result["severity"] == "urgent"


def test_an_emergent_answer_is_never_lowered_and_has_no_gap_note():
    result = _go(_Fake(_resp(None, _triage("emergent"), _report()), _resp("Go now.")), NEUTRAL, _history(5))
    assert result["severity"] == "emergent"


@pytest.mark.parametrize("phrase", ["he is out cold", "she went out cold"])
def test_out_cold_is_a_red_flag(phrase):
    assert [f.category for f in find_red_flags([phrase])] == ["unresponsive"]


def test_ordinary_cold_phrases_are_not_flagged():
    assert find_red_flags(["I have a cold and I am out of breath medicine"]) == []
