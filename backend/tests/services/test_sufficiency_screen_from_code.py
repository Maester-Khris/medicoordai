"""Step 3 of the A6 follow-up: under enforce the first reply is the fixed screen, sent by code with no model call."""
import asyncio
import json

import pytest

from llm.base import BaseLLMClient, LLMResponse
from services.llm_agent import LLMAgent
from services.triage_state import BASIC_IDS, SCREEN_QUESTION, required_items


def _call(name: str, args: dict) -> dict:
    return {"id": name, "name": name, "arguments": json.dumps(args)}


def _resp(content: str | None = None, *calls: dict) -> LLMResponse:
    return LLMResponse(content=content, tool_calls=list(calls) or None,
                       finish_reason="tool_calls" if calls else "stop", model="fake", usage={})


class _Scripted(BaseLLMClient):
    def __init__(self, *responses: LLMResponse) -> None:
        self._r = list(responses) or [_resp("ok")]
        self.n = 0

    @property
    def model_name(self) -> str:
        return "fake"

    async def chat(self, messages, tools=None, temperature=0.2, stop=None, force_tool=None) -> LLMResponse:
        self.n += 1
        return self._r[min(self.n, len(self._r)) - 1]


def _go(client: _Scripted, message: str, history: list[dict] | None = None) -> dict:
    return asyncio.run(LLMAgent(client=client).respond(message, history or []))


@pytest.fixture(autouse=True)
def _enforce(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")
    monkeypatch.delenv("TRIAGE_MAX_FOLLOWUPS", raising=False)


def test_the_first_message_gets_the_fixed_screen_with_no_model_call() -> None:
    client = _Scripted()
    result = _go(client, "My throat has been sore for two days.")
    assert client.n == 0
    assert result["turn_type"] == "followup" and result["severity"] is None
    assert result["response"].startswith(SCREEN_QUESTION)
    for words in ("who this is for", "how long this has been going on", "how bad it is"):
        assert words in result["response"]
    assert result["tokens_used"] == 0


def test_the_debug_says_the_screen_came_from_code_and_lists_every_open_item() -> None:
    debug = _go(_Scripted(), "My throat has been sore.")["sufficiency"]
    assert debug["trace"] == ["screen_from_code"] and debug["reported"] == []
    assert debug["covered"] is False and debug["replaced_question"] is True
    assert debug["missing"] == [i.item_id for i in required_items(None)]
    assert set(BASIC_IDS) <= set(debug["missing"])


def test_a_red_flag_first_message_still_goes_to_the_model() -> None:
    client = _Scripted(_resp("ok", _call("triage_response", {"severity": "emergent", "reasoning": "r", "information_sufficient": True})))
    _go(client, "I have crushing chest pain and my left arm is numb.")
    assert client.n >= 1


def test_a_later_message_still_goes_to_the_model() -> None:
    client = _Scripted(_resp("ok", _call("report_facts", {"complaint_code": "", "facts": [], "asking": ""})))
    history = [{"role": "user", "content": "My throat is sore."}, {"role": "assistant", "content": SCREEN_QUESTION}]
    _go(client, "No, none of those.", history)
    assert client.n >= 1


@pytest.mark.parametrize("mode", ["off", "shadow"])
def test_other_modes_keep_calling_the_model_first(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", mode)
    client = _Scripted(_resp("How long has it lasted?"))
    result = _go(client, "My throat has been sore.")
    assert client.n >= 1 and result["response"] == "How long has it lasted?"


def test_a_zero_followup_setting_does_not_use_the_shortcut(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRIAGE_MAX_FOLLOWUPS", "0")
    client = _Scripted(_resp("ok", _call("triage_response", {"severity": "moderate", "reasoning": "r", "information_sufficient": True})), _resp("See a clinic soon."))
    _go(client, "My throat has been sore.")
    assert client.n >= 1


def test_the_second_turn_can_use_facts_quoted_from_the_first_message() -> None:
    history = [
        {"role": "user", "content": "My throat has been sore for two days."},
        {"role": "assistant", "content": f"{SCREEN_QUESTION} Also, please tell me who this is for, how long this has been going on, and how bad it is."},
    ]
    report = _call("report_facts", {"complaint_code": "", "asking": "", "facts": [
        {"item_id": "u:screen", "status": "answered", "quote": "none of those"},
        {"item_id": "b:who", "status": "answered", "quote": "it is for me"},
        {"item_id": "b:duration", "status": "answered", "quote": "sore for two days"},  # said in message 1
        {"item_id": "b:severity", "status": "answered", "quote": "it is mild"},
        {"item_id": "m:probe", "status": "answered", "quote": "it is mild"},
    ]})
    client = _Scripted(_resp("ok", report, _call("triage_response", {"severity": "routine", "reasoning": "r", "information_sufficient": True})),
                       _resp("This looks routine. Please see a clinic in the next few days."))
    result = _go(client, "No, none of those. It is for me and it is mild.", history)
    assert result["turn_type"] == "triage"
    assert result["sufficiency"]["covered"] is True
