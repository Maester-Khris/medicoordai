import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

import pytest

from llm.base import BaseLLMClient, LLMResponse
from llm.tools import ALL_TOOLS, ASK_SLOT
from services.llm_agent import CAPPED_NO_RESULT, LLMAgent
from services.slots import build_question

QUESTION = "Does it hurt when you breathe in?"
HISTORY = [{"role": "user", "content": "my chest hurts"}, {"role": "assistant", "content": "Since when?"}]


def _call(name: str, **args: str) -> dict:
    return {"id": "1", "name": name, "arguments": json.dumps(args)}


def _reply(content: str | None, *calls: dict) -> LLMResponse:
    return LLMResponse(content=content, tool_calls=list(calls) or None, finish_reason="stop", model="fake",
                       usage={"prompt_tokens": 10, "completion_tokens": 5})


class _Scripted(BaseLLMClient):
    def __init__(self, *responses: LLMResponse) -> None:
        self._responses, self.tool_lists = list(responses), []

    @property
    def model_name(self) -> str:
        return "fake"

    async def chat(self, messages, tools=None, temperature=0.2, stop=None, force_tool=None) -> LLMResponse:
        self.tool_lists.append(tools)
        return self._responses[min(len(self.tool_lists), len(self._responses)) - 1]


@pytest.fixture(autouse=True)
def _buttons_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SLOT_BUTTONS_ENABLED", "true")


def _run(client: _Scripted, history: list[dict] = HISTORY) -> dict:
    return asyncio.run(LLMAgent(client=client).respond("two hours", history))


def test_a_single_question_with_ask_slot_carries_the_question() -> None:
    result = _run(_Scripted(_reply(QUESTION, _call("ask_slot", slot_type="yes_no_unsure"))))
    assert result["turn_type"] == "followup" and result["response"] == QUESTION
    assert result["question"] == build_question("yes_no_unsure").model_dump()


def test_two_question_marks_give_plain_text() -> None:
    result = _run(_Scripted(_reply("Fever? Cough?", _call("ask_slot", slot_type="yes_no_unsure"))))
    assert result["question"] is None and result["response"] == "Fever? Cough?"


@pytest.mark.parametrize("slot", ["pain_band", "", "bogus"])
def test_an_unknown_or_reserved_slot_falls_back_to_typed(slot: str) -> None:
    result = _run(_Scripted(_reply(QUESTION, _call("ask_slot", slot_type=slot))))
    assert result["question"] is None and result["response"] == QUESTION


def test_an_ask_slot_with_no_text_uses_the_generic_line_and_no_question() -> None:
    result = _run(_Scripted(_reply(None, _call("ask_slot", slot_type="yes_no_unsure"))))
    assert result["question"] is None
    assert result["response"] == "Could you tell me more about your symptoms?"


def test_a_question_inside_the_tool_call_is_used_when_the_message_has_no_text() -> None:
    result = _run(_Scripted(_reply(None, _call("ask_slot", slot_type="yes_no_unsure", question=QUESTION))))
    assert result["response"] == QUESTION
    assert result["question"] == build_question("yes_no_unsure").model_dump()


def test_a_question_inside_the_tool_call_replaces_a_message_with_two_question_marks() -> None:
    result = _run(_Scripted(_reply("Fever? Cough?", _call("ask_slot", slot_type="yes_no_unsure", question=QUESTION))))
    assert result["response"] == QUESTION and result["question"] is not None


def test_the_message_text_wins_when_both_hold_one_question() -> None:
    result = _run(_Scripted(_reply(QUESTION, _call("ask_slot", slot_type="yes_no_unsure", question="Is it sharp?"))))
    assert result["response"] == QUESTION and result["question"] is not None


@pytest.mark.parametrize("bad", ["Fever? Cough?", "", "no question mark", "x" * 400 + "?"])
def test_a_bad_tool_question_is_not_turned_into_buttons(bad: str) -> None:
    result = _run(_Scripted(_reply(None, _call("ask_slot", slot_type="yes_no_unsure", question=bad))))
    assert result["question"] is None
    assert result["response"] == "Could you tell me more about your symptoms?"


def test_a_non_string_tool_question_is_ignored() -> None:
    bad = {"id": "1", "name": "ask_slot", "arguments": json.dumps({"slot_type": "yes_no_unsure", "question": ["a?"]})}
    result = _run(_Scripted(_reply(None, bad)))
    assert result["question"] is None


def test_the_tool_question_is_ignored_with_the_flag_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SLOT_BUTTONS_ENABLED", raising=False)
    result = _run(_Scripted(_reply(None, _call("ask_slot", slot_type="yes_no_unsure", question=QUESTION))))
    assert result["question"] is None and result["response"] != QUESTION


def test_ask_slot_declares_a_question_parameter() -> None:
    assert "question" in ASK_SLOT.parameters and "slot_type" in ASK_SLOT.required


def test_malformed_ask_slot_arguments_fall_back_to_typed() -> None:
    bad = {"id": "1", "name": "ask_slot", "arguments": "{not json"}
    result = _run(_Scripted(_reply(QUESTION, bad)))
    assert result["question"] is None and result["response"] == QUESTION


def test_triage_response_wins_over_ask_slot_in_the_same_turn() -> None:
    triage = _call("triage_response", severity="urgent", reasoning="r", information_sufficient=True)
    history = [*HISTORY, {"role": "user", "content": "an hour"}, {"role": "assistant", "content": "Any other symptoms?"},
               {"role": "user", "content": "no"}, {"role": "assistant", "content": "Okay."}]
    client = _Scripted(_reply(QUESTION, _call("ask_slot", slot_type="yes_no_unsure"), triage), _reply("Go to the clinic."))
    result = _run(client, history)
    assert result["turn_type"] == "triage" and result.get("question") is None


def test_with_the_flag_off_the_tool_list_is_unchanged_and_ask_slot_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SLOT_BUTTONS_ENABLED")
    client = _Scripted(_reply(QUESTION, _call("ask_slot", slot_type="yes_no_unsure")))
    result = _run(client)
    assert client.tool_lists[0] == ALL_TOOLS and ASK_SLOT not in client.tool_lists[0]
    assert result["question"] is None and result["response"] == QUESTION


def test_with_the_flag_on_the_model_is_offered_ask_slot() -> None:
    client = _Scripted(_reply(QUESTION))
    _run(client)
    assert client.tool_lists[0] == [*ALL_TOOLS, ASK_SLOT]


def test_past_the_cap_there_is_no_question(monkeypatch: pytest.MonkeyPatch) -> None:
    from llm.spend import InMemorySpendStore

    monkeypatch.setenv("LLM_CONVERSATION_TOKEN_CAP", "1")
    store = InMemorySpendStore()
    asyncio.run(store.add("c1", 5))
    client = _Scripted(_reply(QUESTION, _call("ask_slot", slot_type="yes_no_unsure")))
    result = asyncio.run(LLMAgent(client=client, spend_store=store).respond("hi", HISTORY, conversation_id="c1"))
    assert result["question"] is None and result["response"] == CAPPED_NO_RESULT


def test_ask_slot_is_never_logged_as_an_unexpected_tool_call(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("WARNING"):
        _run(_Scripted(_reply(QUESTION, _call("ask_slot", slot_type="yes_no_unsure"))))
    assert "unexpected_tool_call" not in caplog.text
