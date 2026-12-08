"""T3 of the model-driven loop, through the real agent in enforce mode: the model may propose a stop (`enough` in
report_facts, or a triage_response that says the information is sufficient); code accepts it only when the stop gate
does. With the probe the only open item and no proposal, the probe is still asked."""
import asyncio
import json

import pytest

from llm.base import BaseLLMClient, LLMResponse
from llm.tools import REPORT_FACTS
from services.llm_agent import LLMAgent
from services.triage_state import SCREEN_QUESTION

PATIENT_1 = "My child has been throwing up and has watery stools for three days."
PATIENT_2 = "It is for my child, who is 2. It is severe and she cannot keep anything down. None of those things."
SCREEN_TURN = f"{SCREEN_QUESTION} Also, please tell me who this is for, how long this has been going on, and how bad it is."
TURN_2 = [{"role": "user", "content": PATIENT_1}, {"role": "assistant", "content": SCREEN_TURN}]
NO_SCREEN = [{"role": "user", "content": "hello"}, {"role": "assistant", "content": "ok"}]  # the screen was never asked
PROBE_TEXT = "What changes in how she is acting would worry you most?"
BASICS_FACTS = [
    {"item_id": "u:screen", "status": "answered", "quote": "None of those things"},
    {"item_id": "b:who", "status": "answered", "quote": "for my child, who is 2"},
    {"item_id": "b:duration", "status": "answered", "quote": "three days"},
    {"item_id": "b:severity", "status": "answered", "quote": "It is severe"},
]


def _call(name: str, args: dict) -> dict:
    return {"id": name, "name": name, "arguments": json.dumps(args)}


def _resp(content: str | None = None, *calls: dict) -> LLMResponse:
    return LLMResponse(content=content, tool_calls=list(calls) or None,
                       finish_reason="tool_calls" if calls else "stop", model="fake", usage={})


class _Scripted(BaseLLMClient):
    def __init__(self, *responses: LLMResponse) -> None:
        self._r, self.n = list(responses), 0

    @property
    def model_name(self) -> str:
        return "fake"

    async def chat(self, messages, tools=None, temperature=0.2, stop=None, force_tool=None) -> LLMResponse:
        self.n += 1
        return self._r[min(self.n, len(self._r)) - 1]


def _report(facts: list[dict], asking: str = "", enough: bool | None = None) -> dict:
    args: dict = {"complaint_code": "", "facts": facts, "asking": asking}
    if enough is not None:
        args["enough"] = enough
    return _call("report_facts", args)


def _triage(severity: str = "moderate", sufficient: bool = True) -> dict:
    return _call("triage_response", {"severity": severity, "reasoning": "r", "information_sufficient": sufficient})


@pytest.fixture(autouse=True)
def _enforce(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")
    monkeypatch.delenv("TRIAGE_MAX_FOLLOWUPS", raising=False)


def _go(client: _Scripted, history: list[dict] = TURN_2) -> dict:
    return asyncio.run(LLMAgent(client=client).respond(PATIENT_2, history))


def test_report_facts_carries_an_optional_boolean_enough() -> None:
    assert REPORT_FACTS.parameters["enough"]["type"] == "boolean"
    assert "enough" not in REPORT_FACTS.required


def test_a_proposed_stop_with_only_the_probe_open_is_accepted_and_the_probe_is_skipped() -> None:
    client = _Scripted(_resp(None, _report(BASICS_FACTS, enough=True), _triage("moderate")), _resp("See a clinic."))
    result = _go(client)
    assert result["turn_type"] == "triage" and result["severity"] == "moderate"
    trace = result["sufficiency"]["trace"]
    assert "model_proposed_stop" in trace and "stop_accepted" in trace


def test_enough_in_report_facts_alone_is_a_proposal_and_the_classification_is_forced() -> None:
    client = _Scripted(_resp(None, _report(BASICS_FACTS, enough=True)), _resp(None, _triage("moderate")), _resp("See a clinic."))
    result = _go(client)
    assert result["turn_type"] == "triage" and "stop_accepted" in result["sufficiency"]["trace"]


def test_an_accepted_routine_stop_stays_routine_when_only_the_optional_probe_was_skipped() -> None:
    # the model chose to skip the probe; that choice is not an unconfirmed safety item, so no floor and no note
    client = _Scripted(_resp(None, _report(BASICS_FACTS, enough=True), _triage("routine")), _resp("Rest at home."))
    result = _go(client)
    assert result["severity"] == "routine" and "could not confirm" not in result["response"].lower()


def test_an_accepted_routine_stop_with_a_declined_screen_is_still_raised_with_the_note() -> None:
    declined = [{"item_id": "u:screen", "status": "declined", "quote": "None of those things"}, *BASICS_FACTS[1:]]
    client = _Scripted(_resp(None, _report(declined, enough=True), _triage("routine")), _resp("Rest at home."))
    result = _go(client)
    assert result["severity"] == "moderate" and "could not confirm" in result["response"].lower()


def test_a_proposed_stop_with_the_screen_never_asked_is_rejected_and_the_screen_is_asked() -> None:
    client = _Scripted(_resp(None, _report([], enough=True), _triage("routine")), _resp("x"))
    result = _go(client, NO_SCREEN)
    assert result["turn_type"] == "followup" and result["response"].startswith(SCREEN_QUESTION)
    assert "stop_rejected:screen_open" in result["sufficiency"]["trace"]


def test_no_proposal_with_only_the_probe_open_still_asks_the_probe() -> None:
    client = _Scripted(_resp(PROBE_TEXT, _report(BASICS_FACTS, "m:probe")))
    result = _go(client)
    assert result["turn_type"] == "followup" and result["response"] == PROBE_TEXT
    trace = result["sufficiency"]["trace"]
    assert "model_continued" in trace and "model_proposed_stop" not in trace


def test_enough_false_overrides_a_triage_call_so_the_probe_is_asked() -> None:
    client = _Scripted(_resp(PROBE_TEXT, _report(BASICS_FACTS, "m:probe", enough=False), _triage("moderate")))
    result = _go(client)
    assert result["turn_type"] == "followup" and "model_proposed_stop" not in result["sufficiency"]["trace"]


def test_a_triage_call_that_says_the_information_is_not_sufficient_is_not_a_proposal() -> None:
    client = _Scripted(_resp(PROBE_TEXT, _report(BASICS_FACTS, "m:probe"), _triage("moderate", sufficient=False)))
    result = _go(client)
    assert result["turn_type"] == "followup" and "model_proposed_stop" not in result["sufficiency"]["trace"]


def test_an_emergent_classification_is_never_held_even_with_the_screen_open() -> None:
    client = _Scripted(_resp(None, _report([]), _triage("emergent")), _resp("Call 911 now."))
    assert _go(client, NO_SCREEN)["severity"] == "emergent"
