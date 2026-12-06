"""Step 1 (observability) and step 2 (no question in a classified reply) of the A6 follow-up."""
import asyncio
import json

import pytest

from llm.base import BaseLLMClient, LLMResponse
from services.llm_agent import LLMAgent, capped_reply
from services.triage_state import SCREEN_QUESTION


def _call(name: str, args: dict) -> dict:
    return {"id": name, "name": name, "arguments": json.dumps(args)}


def _resp(content: str | None = None, *calls: dict) -> LLMResponse:
    return LLMResponse(content=content, tool_calls=list(calls) or None,
                       finish_reason="tool_calls" if calls else "stop", model="fake", usage={})


class _Scripted(BaseLLMClient):
    def __init__(self, *responses: LLMResponse) -> None:
        self._r = list(responses)
        self.n = 0

    @property
    def model_name(self) -> str:
        return "fake"

    async def chat(self, messages, tools=None, temperature=0.2, stop=None, force_tool=None) -> LLMResponse:
        self.n += 1
        return self._r[min(self.n, len(self._r)) - 1]


PATIENT = "No, none of those. It is for me, I am 34. It started two days ago and it is mild, I can eat."
HISTORY = [
    {"role": "user", "content": "My throat is sore."},
    {"role": "assistant", "content": f"{SCREEN_QUESTION} Also, please tell me who this is for."},
]
COVERING = [
    {"item_id": "u:screen", "status": "answered", "quote": "none of those"},
    {"item_id": "b:who", "status": "answered", "quote": "It is for me, I am 34"},
    {"item_id": "b:duration", "status": "answered", "quote": "two days ago"},
    {"item_id": "b:severity", "status": "answered", "quote": "it is mild"},
    {"item_id": "m:probe", "status": "answered", "quote": "I can eat"},
]


def _report(facts: list[dict]) -> dict:
    return _call("report_facts", {"complaint_code": "", "facts": facts, "asking": ""})


def _triage(severity: str = "moderate") -> dict:
    return _call("triage_response", {"severity": severity, "reasoning": "r", "information_sufficient": True})


@pytest.fixture(autouse=True)
def _enforce(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")
    monkeypatch.delenv("TRIAGE_MAX_FOLLOWUPS", raising=False)


def _respond(client: _Scripted, message: str = PATIENT, history: list[dict] | None = None) -> dict:
    return asyncio.run(LLMAgent(client=client).respond(message, HISTORY if history is None else history))


# --- step 1: the debug field says what was reported and how the turn went ---

def test_debug_lists_reported_ids_and_statuses_but_no_quotes() -> None:
    result = _respond(_Scripted(_resp("ok", _report(COVERING), _triage()), _resp("Please see a clinic soon.")))
    debug = result["sufficiency"]
    assert debug["reported"] == [{"item_id": f["item_id"], "status": "answered"} for f in COVERING]
    assert "none of those" not in json.dumps(debug)


def test_debug_trace_names_the_path_of_a_followup_turn() -> None:
    # the model reports facts only (no classification), so the code asks and the turn forces nothing yet
    result = _respond(_Scripted(_resp("ok", _report([]))), message="I feel ill", history=[{"role": "user", "content": "hello"}, {"role": "assistant", "content": "ok"}])
    assert result["turn_type"] != "triage"
    trace = result["sufficiency"]["trace"]
    assert "report_facts" in trace and "no_classification" in trace


def test_debug_trace_marks_a_classification_after_a_forced_call() -> None:
    client = _Scripted(_resp("ok", _report(COVERING)), _resp("ok", _triage()), _resp("Please see a clinic soon."))
    result = _respond(client)
    assert result["turn_type"] == "triage"
    assert "forced_call" in result["sufficiency"]["trace"]


def test_a_malformed_report_still_gives_an_empty_reported_list() -> None:
    bad = _call("report_facts", {"facts": "not a list", "asking": ""})
    result = _respond(_Scripted(_resp("ok", bad)), message="I feel ill", history=[{"role": "user", "content": "hello"}, {"role": "assistant", "content": "ok"}])
    assert result["sufficiency"]["reported"] == []


# --- step 2: a classified reply is never a question ---

def test_a_classified_reply_that_asks_a_question_is_replaced_by_the_template() -> None:
    asking = "Can you describe what the throat feels like and any other symptoms?"
    result = _respond(_Scripted(_resp("ok", _report(COVERING), _triage()), _resp(asking)))
    assert result["turn_type"] == "triage"
    assert "?" not in result["response"]
    assert result["response"] == capped_reply("moderate", None, capped=False)


def test_a_classified_reply_that_echoes_the_screen_is_replaced_by_the_template() -> None:
    echoed = f"{SCREEN_QUESTION} Also, can you describe the pain?"
    result = _respond(_Scripted(_resp("ok", _report(COVERING), _triage()), _resp(echoed)))
    assert SCREEN_QUESTION not in result["response"]


def test_a_normal_classified_reply_is_kept() -> None:
    text = "This looks moderate. Please see a clinic in the next day or two."
    result = _respond(_Scripted(_resp("ok", _report(COVERING), _triage()), _resp(text)))
    assert result["response"] == text


def test_with_the_flag_off_a_question_in_the_reply_is_not_touched(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "off")
    asking = "Can you describe what the throat feels like?"
    result = asyncio.run(LLMAgent(client=_Scripted(_resp("ok", _triage()), _resp(asking))).respond(
        "My throat is sore for two days, mild, I am 34", [
            {"role": "user", "content": "hi"}, {"role": "assistant", "content": "ok"},
            {"role": "user", "content": "x"}, {"role": "assistant", "content": "ok"},
            {"role": "user", "content": "y"}, {"role": "assistant", "content": "ok"}]))
    assert result["response"] == asking
