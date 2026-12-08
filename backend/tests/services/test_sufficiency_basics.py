"""The basics (who/age, duration and trend, how bad) ride in the screen turn and are skipped when already said."""
import asyncio
import json

import pytest

from llm.base import BaseLLMClient, LLMResponse
from services.llm_agent import LLMAgent
from services.triage_state import SCREEN_QUESTION

PATIENT = "My 4 year old has had loose watery poops and keeps throwing up for three days."


def _call(name, args):
    return {"id": name, "name": name, "arguments": json.dumps(args)}


def _resp(content=None, *calls):
    return LLMResponse(content=content, tool_calls=list(calls) or None,
                       finish_reason="tool_calls" if calls else "stop", model="fake", usage={})


def _triage(severity="moderate"):
    return _call("triage_response", {"severity": severity, "reasoning": "r", "information_sufficient": True})


def _report(facts=None):
    return _call("report_facts", {"clinical_terms": "", "complaint_code": "", "facts": facts or [], "asking": ""})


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


@pytest.fixture(autouse=True)
def _enforce(monkeypatch):
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")
    monkeypatch.delenv("TRIAGE_MAX_FOLLOWUPS", raising=False)


def test_the_first_turn_asks_the_screen_and_every_basic_in_one_message():
    result = _go(_Fake(_resp(None, _triage(), _report())), "hello, I need some advice", [])
    assert result["response"].startswith(SCREEN_QUESTION) and "how long" in result["response"].lower()


def test_the_first_message_asks_every_basic_even_when_the_patient_gave_some():
    # Sent by code with no model call, so nothing is read from the first message yet.
    result = _go(_Fake(), PATIENT, [])
    assert result["response"].startswith(SCREEN_QUESTION) and "how old" in result["response"].lower()


def test_basics_the_patient_already_gave_are_left_out_of_a_later_question():
    facts = [{"item_id": "b:who", "status": "answered", "quote": "4 year old"},
             {"item_id": "b:duration", "status": "answered", "quote": "three days"}]
    prior = [{"role": "user", "content": "hello"}, {"role": "assistant", "content": "ok"}]
    result = _go(_Fake(_resp(None, _triage(), _report(facts))), PATIENT, prior)
    text = result["response"]
    assert text.startswith(SCREEN_QUESTION) and "how bad" in text.lower()
    assert "how old" not in text.lower() and "how long" not in text.lower()


def test_after_the_grouped_question_was_asked_the_reply_covers_it_and_the_answer_stands():
    asked = SCREEN_QUESTION + " Also, please tell me who this is for and how old they are."
    screen = [{"item_id": "u:screen", "status": "answered", "quote": "no"},
              {"item_id": "m:probe", "status": "answered", "quote": "no"}]
    history = [{"role": "user", "content": PATIENT}, {"role": "assistant", "content": asked}]
    result = _go(_Fake(_resp(None, _triage("moderate"), _report(screen)), _resp("See a clinic.")), "no, he is 4", history)
    assert result["turn_type"] == "triage" and result["severity"] == "moderate"


def test_an_unanswered_basic_never_raises_the_severity_at_the_cap():
    asked = SCREEN_QUESTION + " Also, please tell me how long this has been going on."
    screen = [{"item_id": "u:screen", "status": "answered", "quote": "no"},
              {"item_id": "m:probe", "status": "answered", "quote": "no"}]
    history = [{"role": "user", "content": PATIENT}, {"role": "assistant", "content": asked}]
    result = _go(_Fake(_resp(None, _triage("routine"), _report(screen)), _resp("Rest.")), "no", history)
    assert result["severity"] == "routine" and "could not confirm" not in result["response"]
