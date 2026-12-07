"""T4 of the model-driven loop, reduced: with the current checklist the only open item after the screen and basics is
the probe, and `asking` can only name the 13 fixed ids, so the model has no real choice of item yet. What it names is
recorded in the trace so the evaluation can show it; the question that goes out is unchanged."""
import asyncio
import json

import pytest

from llm.base import BaseLLMClient, LLMResponse
from services.llm_agent import LLMAgent
from services.triage_state import SCREEN_QUESTION

PATIENT_1 = "My child has been throwing up and has watery stools for three days."
PATIENT_2 = "It is for my child, who is 2. It is severe and she cannot keep anything down. None of those things."
SCREEN_TURN = f"{SCREEN_QUESTION} Also, please tell me who this is for, how long this has been going on, and how bad it is."
TURN_2 = [{"role": "user", "content": PATIENT_1}, {"role": "assistant", "content": SCREEN_TURN}]
PROBE_TEXT = "What changes in how she is acting would worry you most?"
BASICS_FACTS = [
    {"item_id": "u:screen", "status": "answered", "quote": "None of those things"},
    {"item_id": "b:who", "status": "answered", "quote": "for my child, who is 2"},
    {"item_id": "b:duration", "status": "answered", "quote": "three days"},
    {"item_id": "b:severity", "status": "answered", "quote": "It is severe"},
]


class _Scripted(BaseLLMClient):
    def __init__(self, response: LLMResponse) -> None:
        self._r = response

    @property
    def model_name(self) -> str:
        return "fake"

    async def chat(self, messages, tools=None, temperature=0.2, stop=None, force_tool=None) -> LLMResponse:
        return self._r


def _trace(asking: str) -> list[str]:
    call = {"id": "r", "name": "report_facts", "arguments": json.dumps({"complaint_code": "", "facts": BASICS_FACTS, "asking": asking})}
    client = _Scripted(LLMResponse(content=PROBE_TEXT, tool_calls=[call], finish_reason="tool_calls", model="fake", usage={}))
    result = asyncio.run(LLMAgent(client=client).respond(PATIENT_2, TURN_2))
    return result["sufficiency"]["trace"]


@pytest.fixture(autouse=True)
def _enforce(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")


def test_naming_the_open_probe_is_recorded_as_a_chosen_item() -> None:
    assert "model_chose_item:m:probe" in _trace("m:probe")


def test_naming_an_answered_item_is_recorded_as_rejected_for_that_reason() -> None:
    assert "model_item_rejected:answered" in _trace("b:who")


def test_naming_nothing_records_neither_word() -> None:
    trace = _trace("")
    assert not any(w.startswith(("model_chose_item", "model_item_rejected")) for w in trace)
