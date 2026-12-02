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
        self._responses, self.tool_lists, self.seen = list(responses), [], []

    @property
    def model_name(self) -> str:
        return "fake"

    async def chat(self, messages, tools=None, temperature=0.2, stop=None, force_tool=None) -> LLMResponse:
        self.tool_lists.append(tools)
        self.seen.append(messages)
        return self._responses[min(len(self.tool_lists), len(self._responses)) - 1]


@pytest.fixture(autouse=True)
def _buttons_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SLOT_BUTTONS_ENABLED", "true")


def _run(client: _Scripted, history: list[dict] = HISTORY) -> dict:
    return asyncio.run(LLMAgent(client=client).respond("two hours", history))


def test_a_single_question_with_ask_slot_carries_the_question() -> None:
    result = _run(_Scripted(_reply(QUESTION, _call("ask_slot", slot_type="duration"))))
    assert result["turn_type"] == "followup" and result["response"] == QUESTION
    assert result["question"] == build_question("duration").model_dump()


def test_two_question_marks_give_plain_text() -> None:
    result = _run(_Scripted(_reply("Fever? Cough?", _call("ask_slot", slot_type="duration"))))
    assert result["question"] is None and result["response"] == "Fever? Cough?"


@pytest.mark.parametrize("slot", ["yes_no_unsure", "", "bogus"])
def test_an_unknown_or_retired_slot_falls_back_to_typed(slot: str) -> None:
    result = _run(_Scripted(_reply(QUESTION, _call("ask_slot", slot_type=slot))))
    assert result["question"] is None and result["response"] == QUESTION


def test_an_ask_slot_with_no_text_uses_the_generic_line_and_no_question() -> None:
    result = _run(_Scripted(_reply(None, _call("ask_slot", slot_type="duration"))))
    assert result["question"] is None
    assert result["response"] == "Could you tell me more about your symptoms?"


def test_a_question_inside_the_tool_call_is_used_when_the_message_has_no_text() -> None:
    result = _run(_Scripted(_reply(None, _call("ask_slot", slot_type="duration", question=QUESTION))))
    assert result["response"] == QUESTION
    assert result["question"] == build_question("duration").model_dump()


def test_a_question_inside_the_tool_call_replaces_a_message_with_two_question_marks() -> None:
    result = _run(_Scripted(_reply("Fever? Cough?", _call("ask_slot", slot_type="duration", question=QUESTION))))
    assert result["response"] == QUESTION and result["question"] is not None


def test_the_message_text_wins_when_both_hold_one_question() -> None:
    result = _run(_Scripted(_reply(QUESTION, _call("ask_slot", slot_type="duration", question="Is it sharp?"))))
    assert result["response"] == QUESTION and result["question"] is not None


@pytest.mark.parametrize("bad", ["Fever? Cough?", "", "no question mark", "x" * 400 + "?"])
def test_a_bad_tool_question_is_not_turned_into_buttons(bad: str) -> None:
    result = _run(_Scripted(_reply(None, _call("ask_slot", slot_type="duration", question=bad))))
    assert result["question"] is None
    assert result["response"] == "Could you tell me more about your symptoms?"


def test_a_non_string_tool_question_is_ignored() -> None:
    bad = {"id": "1", "name": "ask_slot", "arguments": json.dumps({"slot_type": "duration", "question": ["a?"]})}
    result = _run(_Scripted(_reply(None, bad)))
    assert result["question"] is None


def test_the_tool_question_is_ignored_with_the_flag_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SLOT_BUTTONS_ENABLED", raising=False)
    result = _run(_Scripted(_reply(None, _call("ask_slot", slot_type="duration", question=QUESTION))))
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
    client = _Scripted(_reply(QUESTION, _call("ask_slot", slot_type="duration"), triage), _reply("Go to the clinic."))
    result = _run(client, history)
    assert result["turn_type"] == "triage" and result.get("question") is None


def test_with_the_flag_off_the_tool_list_is_unchanged_and_ask_slot_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SLOT_BUTTONS_ENABLED")
    client = _Scripted(_reply(QUESTION, _call("ask_slot", slot_type="duration")))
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
    client = _Scripted(_reply(QUESTION, _call("ask_slot", slot_type="duration")))
    result = asyncio.run(LLMAgent(client=client, spend_store=store).respond("hi", HISTORY, conversation_id="c1"))
    assert result["question"] is None and result["response"] == CAPPED_NO_RESULT


def test_ask_slot_is_never_logged_as_an_unexpected_tool_call(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("WARNING"):
        _run(_Scripted(_reply(QUESTION, _call("ask_slot", slot_type="duration"))))
    assert "unexpected_tool_call" not in caplog.text


# ── Fallback by rule, and the model call combined with it (tap-answer spec, section 3) ──────────────────

FEVER = "I'm sorry to hear that. How long has she had the fever?"


def _slot_records(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [getattr(r, "slot_source", "") for r in caplog.records if r.getMessage() == "slot_question"]


@pytest.mark.parametrize(("text", "slot"), [
    (FEVER, "duration"),
    ("Thanks. When did this start?", "onset"),
    ("How bad is the pain right now: mild, moderate, or severe?", "pain_band"),
])
def test_a_text_only_question_gets_buttons_by_rule(text: str, slot: str, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("INFO"):
        result = _run(_Scripted(_reply(text)))
    assert result["response"] == text and result["question"] == build_question(slot).model_dump()
    assert _slot_records(caplog) == ["rule"]


def test_the_rule_wins_when_it_disagrees_with_the_models_slot_and_the_disagreement_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("INFO"):
        result = _run(_Scripted(_reply(FEVER, _call("ask_slot", slot_type="pain_band"))))
    assert result["response"] == FEVER and result["question"] == build_question("duration").model_dump()
    assert _slot_records(caplog) == ["rule"]
    record = next(r for r in caplog.records if r.getMessage() == "slot_disagreement")
    assert (record.model_slot, record.rule_slot) == ("pain_band", "duration")


@pytest.mark.parametrize("question", ["When did the cut happen?", "How long ago did the ankle injury happen?"])
def test_a_question_inside_the_tool_call_typed_duration_but_asking_when_gets_onset_buttons(question: str) -> None:
    result = _run(_Scripted(_reply(None, _call("ask_slot", slot_type="duration", question=question))))
    assert result["response"] == question and result["question"] == build_question("onset").model_dump()


def test_when_the_rule_has_no_opinion_the_models_slot_stands(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("INFO"):
        result = _run(_Scripted(_reply("Does it hurt when you breathe in?", _call("ask_slot", slot_type="pain_band"))))
    assert result["question"] == build_question("pain_band").model_dump()
    assert _slot_records(caplog) == ["model"] and "slot_disagreement" not in caplog.text


def test_a_model_call_that_agrees_with_the_rule_logs_no_disagreement(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("INFO"):
        _run(_Scripted(_reply(FEVER, _call("ask_slot", slot_type="duration"))))
    assert "slot_disagreement" not in caplog.text


@pytest.mark.parametrize("bad_call", [
    _call("ask_slot", slot_type="yes_no_unsure"),
    _call("ask_slot", slot_type="nonsense"),
    {"id": "1", "name": "ask_slot", "arguments": "{not json"},
    {"id": "1", "name": "ask_slot", "arguments": json.dumps({"question": "x?"})},
])
def test_an_unusable_call_falls_back_to_the_rule_without_raising(bad_call: dict, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("INFO"):
        result = _run(_Scripted(_reply(FEVER, bad_call)))
    assert result["response"] == FEVER and result["question"] == build_question("duration").model_dump()
    assert _slot_records(caplog) == ["rule"]


def test_an_unusable_call_with_no_text_is_a_typed_generic_question() -> None:
    result = _run(_Scripted(_reply(None, _call("ask_slot", slot_type="yes_no_unsure"))))
    assert result["question"] is None and result["response"] == "Could you tell me more about your symptoms?"


def test_the_rule_never_runs_with_the_flag_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SLOT_BUTTONS_ENABLED")
    assert _run(_Scripted(_reply(FEVER)))["question"] is None


def test_the_rule_never_runs_on_a_triage_turn() -> None:
    triage = _call("triage_response", severity="urgent", reasoning="r", information_sufficient=True)
    history = [*HISTORY, {"role": "user", "content": "an hour"}, {"role": "assistant", "content": "Any other symptoms?"},
               {"role": "user", "content": "no"}, {"role": "assistant", "content": "Okay."}]
    result = _run(_Scripted(_reply(FEVER, triage), _reply("Go to the clinic.")), history)
    assert result["turn_type"] == "triage" and result.get("question") is None


@pytest.mark.parametrize("text", [
    "How would you describe the pain? Is it mild, moderate, or severe?",
    "How long has she had the fever and been pulling at her ear?",
    "Could you tell me more about your symptoms?",
])
def test_a_two_question_compound_or_generic_text_gets_no_buttons(text: str) -> None:
    assert _run(_Scripted(_reply(text)))["question"] is None


def test_a_reply_with_no_text_and_no_call_is_the_generic_line_without_buttons() -> None:
    result = _run(_Scripted(_reply(None)))
    assert result["question"] is None and result["response"] == "Could you tell me more about your symptoms?"


def test_past_the_cap_the_rule_gives_no_question(monkeypatch: pytest.MonkeyPatch) -> None:
    from llm.spend import InMemorySpendStore

    monkeypatch.setenv("LLM_CONVERSATION_TOKEN_CAP", "1")
    store = InMemorySpendStore()
    asyncio.run(store.add("c1", 5))
    result = asyncio.run(LLMAgent(client=_Scripted(_reply(FEVER)), spend_store=store).respond("hi", HISTORY, conversation_id="c1"))
    assert result["question"] is None and result["response"] == CAPPED_NO_RESULT


def test_a_tapped_worst_ever_text_reaches_the_model_as_plain_user_text() -> None:
    tapped = "It's the worst I've ever had."
    client = _Scripted(_reply("Thank you. Is there any numbness?"))
    asyncio.run(LLMAgent(client=client).respond(tapped, HISTORY))
    last = client.seen[0][-1]
    assert (last.role, last.content) == ("user", tapped)


def test_ask_slot_offers_exactly_the_three_tap_slots_and_describes_them() -> None:
    assert ASK_SLOT.parameters["slot_type"]["enum"] == ["pain_band", "duration", "onset"]
    for word in ("pain", "how long", "start"):
        assert word in ASK_SLOT.description.lower()
    assert "yes, no" not in ASK_SLOT.description.lower()


# ── The compound-question guard also vets the model's own question (tap-answer spec, section 3) ──────────

COMPOUND = "How long has she been having the fever and pulling at her ear?"


def test_a_compound_question_in_the_message_gets_no_buttons_even_with_a_model_call() -> None:
    result = _run(_Scripted(_reply(COMPOUND, _call("ask_slot", slot_type="duration"))))
    assert result["question"] is None and result["response"] == COMPOUND


def test_a_compound_question_inside_the_tool_call_gets_no_buttons() -> None:
    result = _run(_Scripted(_reply(None, _call("ask_slot", slot_type="duration", question=COMPOUND))))
    assert result["question"] is None and result["response"] == "Could you tell me more about your symptoms?"


def test_the_band_list_is_allowed_on_the_model_path() -> None:
    text = "How bad is the pain right now: mild, moderate, or severe?"
    result = _run(_Scripted(_reply(text, _call("ask_slot", slot_type="pain_band"))))
    assert result["question"] == build_question("pain_band").model_dump()


def test_a_model_slot_that_agrees_with_the_rule_keeps_the_model_source(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("INFO"):
        result = _run(_Scripted(_reply("How long has it been bleeding?", _call("ask_slot", slot_type="duration"))))
    assert result["question"] == build_question("duration").model_dump()
    assert _slot_records(caplog) == ["model"]
