"""Chunk 3: the debug trace says what happened to the probe wording, so the reason the model's text is not used can be
read from the logs (in the step 4 run the fixed fallback question went out every time and nobody could say why)."""
import asyncio
import json

import pytest

from llm.base import BaseLLMClient, LLMResponse
from services.llm_agent import LLMAgent
from services.triage_state import SCREEN_QUESTION

PATIENT_1 = "My child has been throwing up and has watery stools for three days."
PATIENT_2 = "It is for my child, who is 2. It is severe and she cannot keep anything down. None of those things."
SCREEN_TURN = f"{SCREEN_QUESTION} Also, please tell me who this is for, how long this has been going on, and how bad it is."
GOOD = "What changes in how she is acting would worry you most?"
BASICS = [
    {"item_id": "u:screen", "status": "answered", "quote": "None of those things"},
    {"item_id": "b:who", "status": "answered", "quote": "for my child, who is 2"},
    {"item_id": "b:duration", "status": "answered", "quote": "three days"},
    {"item_id": "b:severity", "status": "answered", "quote": "It is severe"},
]
TURN_2 = [{"role": "user", "content": PATIENT_1}, {"role": "assistant", "content": SCREEN_TURN}]
WORDS = ("probe_text_used", "probe_not_claimed", "probe_text_empty", "probe_text_rejected")


def _call(name: str, args: dict) -> dict:
    return {"id": name, "name": name, "arguments": json.dumps(args)}


class _Scripted(BaseLLMClient):
    def __init__(self, response: LLMResponse) -> None:
        self._r = response

    @property
    def model_name(self) -> str:
        return "fake"

    async def chat(self, messages, tools=None, temperature=0.2, stop=None, force_tool=None) -> LLMResponse:
        return self._r


@pytest.fixture(autouse=True)
def _enforce(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")
    monkeypatch.delenv("TRIAGE_MAX_FOLLOWUPS", raising=False)


def _trace(content: str | None, asking: str, facts: list[dict] | None = None, history: list[dict] | None = None) -> list[str]:
    report = _call("report_facts", {"complaint_code": "", "facts": BASICS if facts is None else facts, "asking": asking})
    response = LLMResponse(content=content, tool_calls=[report], finish_reason="tool_calls", model="fake", usage={})
    result = asyncio.run(LLMAgent(client=_Scripted(response)).respond(PATIENT_2, TURN_2 if history is None else history))
    assert result["turn_type"] == "followup"
    return result["sufficiency"]["trace"]


def _probe_words(trace: list[str]) -> list[str]:
    return [word for word in trace if word in WORDS]


def test_a_claimed_valid_wording_is_recorded_as_used() -> None:
    assert _probe_words(_trace(GOOD, "m:probe")) == ["probe_text_used"]


def test_an_unclaimed_probe_is_recorded_as_not_claimed() -> None:
    assert _probe_words(_trace(GOOD, "")) == ["probe_not_claimed"]
    assert _probe_words(_trace(GOOD, "b:severity")) == ["probe_not_claimed"]


@pytest.mark.parametrize("content", [None, "", "   "])
def test_a_claimed_probe_with_no_text_is_recorded_as_empty(content) -> None:
    assert _probe_words(_trace(content, "m:probe")) == ["probe_text_empty"]


@pytest.mark.parametrize("content", ["Is she drowsy? Is she drinking?", "ok", "x" * 300 + "?", "no question mark here at all"])
def test_a_claimed_but_unusable_wording_is_recorded_as_rejected(content: str) -> None:
    assert _probe_words(_trace(content, "m:probe")) == ["probe_text_rejected"]


def test_a_followup_that_is_not_the_probe_records_no_probe_word() -> None:
    # the last assistant message is not the screen, so nothing is auto-declined and the screen is still the next item
    other = [{"role": "user", "content": "hello"}, {"role": "assistant", "content": "ok"}]
    assert _probe_words(_trace(GOOD, "m:probe", facts=[], history=other)) == []
