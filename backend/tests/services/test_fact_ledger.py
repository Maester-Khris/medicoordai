"""Chunk 2b: the ledger. Facts the model reported in earlier turns are merged with this turn's report and every quote
is re-checked against the patient's words each turn, so verification stays in code and a dropped fact is not lost."""
import asyncio
import json

import pytest

from llm.base import BaseLLMClient, LLMResponse
from llm.fact_store import InMemoryFactStore
from services.llm_agent import LLMAgent
from services.triage_state import SCREEN_QUESTION, merge_reported, required_items, verify_facts

PATIENT_1 = "My child has been throwing up and has watery stools for three days."
PATIENT_2 = "It is for my child, who is 2. It is severe and she cannot keep anything down. None of those things."
PATIENT_3 = "She is very sleepy and has not peed all day."
SCREEN_TURN = f"{SCREEN_QUESTION} Also, please tell me who this is for, how long this has been going on, and how bad it is."
PROBE_TEXT = "What changes in how she is acting would worry you most?"
BASICS = [
    {"item_id": "u:screen", "status": "answered", "quote": "None of those things"},
    {"item_id": "b:who", "status": "answered", "quote": "for my child, who is 2"},
    {"item_id": "b:duration", "status": "answered", "quote": "three days"},
    {"item_id": "b:severity", "status": "answered", "quote": "It is severe"},
]
PROBE_FACT = {"item_id": "m:probe", "status": "answered", "quote": "very sleepy"}


# --- merge_reported (pure) ---

def _f(item_id: str, status: str = "answered", quote: str = "q") -> dict:
    return {"item_id": item_id, "status": status, "quote": quote}


def test_merge_is_the_union_with_earlier_facts_first() -> None:
    assert [f["item_id"] for f in merge_reported([_f("b:who")], {"facts": [_f("b:duration")]})] == ["b:who", "b:duration"]


def test_merge_lets_the_current_report_replace_an_earlier_fact_of_the_same_id() -> None:
    merged = merge_reported([_f("b:who", quote="old")], {"facts": [_f("b:who", quote="new")]})
    assert merged == [_f("b:who", quote="new")]


def test_merge_never_turns_an_answered_fact_into_a_declined_one() -> None:
    merged = merge_reported([_f("u:screen", "answered", "no")], {"facts": [_f("u:screen", "declined", "unsure")]})
    assert merged == [_f("u:screen", "answered", "no")]


def test_merge_lets_a_declined_fact_become_answered() -> None:
    assert merge_reported([_f("u:screen", "declined", "unsure")], [_f("u:screen", "answered", "no")]) == [_f("u:screen", "answered", "no")]


def test_merge_accepts_a_bare_list_none_and_garbage() -> None:
    assert merge_reported([_f("b:who")], None) == [_f("b:who")]
    assert merge_reported([], [_f("b:who")]) == [_f("b:who")]
    assert merge_reported([], {"facts": "nope"}) == []


def test_merge_drops_malformed_entries_and_extra_keys() -> None:
    current = [{"item_id": "b:who", "status": "answered", "quote": "q", "extra": 1}, {"item_id": 5, "status": "answered", "quote": "q"},
               {"item_id": "b:duration", "status": "maybe", "quote": "q"}, {"item_id": "b:severity", "status": "answered", "quote": ""},
               "text", {"item_id": "m:probe", "status": "answered"}]
    assert merge_reported([], current) == [_f("b:who")]


def test_merge_is_capped_at_forty_entries_and_truncates_long_quotes() -> None:
    many = [_f(f"c:X:{i}") for i in range(60)]
    assert len(merge_reported([], many)) == 40
    assert len(merge_reported([], [_f("b:who", quote="x" * 900)])[0]["quote"]) == 400


def test_a_merged_fact_whose_quote_is_not_in_the_patient_text_is_not_trusted() -> None:
    known = verify_facts({"facts": merge_reported([_f("b:who", quote="banana")], None)}, [PATIENT_2])
    assert "b:who" not in known


# --- the agent ---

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


class _Spy(InMemoryFactStore):
    def __init__(self) -> None:
        super().__init__()
        self.loads = self.saves = 0

    async def load(self, conversation_id: str) -> list[dict]:
        self.loads += 1
        return await super().load(conversation_id)

    async def save(self, conversation_id: str, facts: list[dict]) -> None:
        self.saves += 1
        await super().save(conversation_id, facts)


class _Broken:
    async def load(self, conversation_id: str):
        raise ConnectionError("down")

    async def save(self, conversation_id: str, facts: list[dict]):
        raise ConnectionError("down")


def _report(facts: list[dict], asking: str = "") -> dict:
    return _call("report_facts", {"complaint_code": "", "facts": facts, "asking": asking})


def _triage(severity: str = "urgent") -> dict:
    return _call("triage_response", {"severity": severity, "reasoning": "r", "information_sufficient": True})


TURN_2 = [{"role": "user", "content": PATIENT_1}, {"role": "assistant", "content": SCREEN_TURN}]
TURN_3 = [*TURN_2, {"role": "user", "content": PATIENT_2}, {"role": "assistant", "content": PROBE_TEXT}]


@pytest.fixture(autouse=True)
def _enforce(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")
    monkeypatch.delenv("TRIAGE_MAX_FOLLOWUPS", raising=False)


def _go(client, message, history, store=None, conversation_id: str | None = "c1") -> dict:
    agent = LLMAgent(client=client, fact_store=store)
    return asyncio.run(agent.respond(message, history, conversation_id=conversation_id))


def _primed(facts: list[dict]) -> InMemoryFactStore:
    store = InMemoryFactStore()
    asyncio.run(store.save("c1", facts))
    return store


def _final_turn_client() -> _Scripted:
    # the model forgets the basics and the screen and reports only the probe answer
    return _Scripted(_resp("ok", _report([PROBE_FACT]), _triage("urgent")), _resp("Please go to the nearest hospital today."))


def test_a_fact_dropped_by_the_model_is_remembered_and_the_conversation_can_classify() -> None:
    result = _go(_final_turn_client(), PATIENT_3, TURN_3, store=_primed(BASICS))
    assert result["turn_type"] == "triage" and result["severity"] == "urgent"
    assert result["sufficiency"]["covered"] is True and "ledger_used" in result["sufficiency"]["trace"]


def test_without_a_store_the_asked_screen_is_declined_by_code_not_asked_again() -> None:
    result = _go(_final_turn_client(), PATIENT_3, TURN_3, store=None)
    assert result["turn_type"] == "triage" and "ledger_used" not in result["sufficiency"]["trace"]


def test_a_remembered_fact_whose_quote_is_not_in_the_patient_text_does_not_count() -> None:
    stale = [{"item_id": "u:screen", "status": "answered", "quote": "completely invented words"}, *BASICS[1:]]
    result = _go(_final_turn_client(), PATIENT_3, TURN_3, store=_primed(stale))
    assert result["turn_type"] == "triage"  # the invented screen is not counted as answered; code declines it


def test_each_turn_saves_the_merged_facts() -> None:
    store = InMemoryFactStore()
    client = _Scripted(_resp(PROBE_TEXT, _report(BASICS, "m:probe")))
    _go(client, PATIENT_2, TURN_2, store=store)
    saved = asyncio.run(store.load("c1"))
    assert [f["item_id"] for f in saved] == [f["item_id"] for f in BASICS]


def test_nothing_is_loaded_or_saved_without_a_conversation_id() -> None:
    spy = _Spy()
    _go(_Scripted(_resp(PROBE_TEXT, _report(BASICS, "m:probe"))), PATIENT_2, TURN_2, store=spy, conversation_id=None)
    assert spy.loads == 0 and spy.saves == 0


@pytest.mark.parametrize("mode", ["off", "shadow"])
def test_other_modes_never_touch_the_store(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", mode)
    spy = _Spy()
    _go(_Scripted(_resp("How long has it lasted?")), PATIENT_2, TURN_2, store=spy)
    assert spy.loads == 0 and spy.saves == 0


def test_a_broken_store_never_breaks_a_turn() -> None:
    result = _go(_final_turn_client(), PATIENT_3, TURN_3, store=_Broken())
    assert result["turn_type"] == "triage"  # stateless again: the asked screen is declined by code


def test_the_first_message_shortcut_does_not_touch_the_store() -> None:
    spy = _Spy()
    result = _go(_Scripted(), "My throat is sore.", [], store=spy)
    assert result["sufficiency"]["trace"] == ["screen_from_code"] and spy.loads == 0 and spy.saves == 0


def test_required_items_are_unchanged() -> None:
    assert len(required_items(None)) == 12
