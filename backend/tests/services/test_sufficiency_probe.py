"""Step 4 of the A6 follow-up: one model-worded question about this complaint's danger signs, required before the
stop. The code owns whether it was asked and answered; the model only words it. No clinical list is involved."""
import asyncio
import json

import pytest

from llm.base import BaseLLMClient, LLMResponse
from services.llm_agent import LLMAgent
from services.triage_state import (
    PROBE_ID,
    PROBE_QUESTION,
    SCREEN_QUESTION,
    apply_cap_floor,
    auto_decline_probe,
    decide,
    missing_items,
    required_items,
    unconfirmed_items,
    verify_facts,
)

PATIENT_1 = "My child has been throwing up and has watery stools for three days."
PATIENT_2 = "It is for my child, who is 2. It is severe and she cannot keep anything down. None of those things."
PATIENT_3 = "She is very sleepy and has not peed all day."
SCREEN_TURN = f"{SCREEN_QUESTION} Also, please tell me who this is for, how long this has been going on, and how bad it is."
PROBE_TEXT = "What changes in how she is acting would worry you most?"
BASICS_FACTS = [
    {"item_id": "u:screen", "status": "answered", "quote": "None of those things"},
    {"item_id": "b:who", "status": "answered", "quote": "for my child, who is 2"},
    {"item_id": "b:duration", "status": "answered", "quote": "three days"},
    {"item_id": "b:severity", "status": "answered", "quote": "It is severe"},
]


# --- pure state ---

def test_the_probe_is_the_last_required_item_and_a_complaint_item() -> None:
    item = required_items(None)[-1]
    assert (item.item_id, item.source, item.question, item.ctas_level) == (PROBE_ID, "complaint", PROBE_QUESTION, None)
    assert len(required_items(None)) == 12


def test_a_probe_fact_needs_a_quote_from_the_patient() -> None:
    fact = {"item_id": PROBE_ID, "status": "answered", "quote": "very sleepy"}
    assert PROBE_ID in verify_facts([fact], [PATIENT_3])
    assert PROBE_ID not in verify_facts([fact], ["nothing like that"])


def test_the_probe_is_next_only_after_the_screen_and_basics_are_covered() -> None:
    required = required_items(None)
    assert decide(missing_items(required, {}), 1, 5, False).next_item.item_id != PROBE_ID
    known = verify_facts(BASICS_FACTS, [PATIENT_1, PATIENT_2])
    decision = decide(missing_items(required, known), 1, 5, False)
    assert decision.action == "ask" and decision.next_item.item_id == PROBE_ID


def test_an_unanswered_probe_is_declined_by_code_never_answered() -> None:
    required = required_items(None)
    known = auto_decline_probe(verify_facts(BASICS_FACTS, [PATIENT_1, PATIENT_2]), required)
    assert known[PROBE_ID].status == "declined" and known[PROBE_ID].basis == "asked"
    assert decide(missing_items(required, known), 2, 5, False).action == "classify"


def test_auto_decline_probe_keeps_a_verified_answer() -> None:
    required = required_items(None)
    known = verify_facts([*BASICS_FACTS, {"item_id": PROBE_ID, "status": "answered", "quote": "very sleepy"}], [PATIENT_2, PATIENT_3])
    assert auto_decline_probe(known, required)[PROBE_ID].status == "answered"


def test_an_unconfirmed_probe_raises_routine_to_moderate_only() -> None:
    required = required_items(None)
    known = auto_decline_probe(verify_facts(BASICS_FACTS, [PATIENT_1, PATIENT_2]), required)
    unconfirmed = unconfirmed_items(required, known)
    assert [i.item_id for i in unconfirmed] == [PROBE_ID]
    assert apply_cap_floor("routine", unconfirmed) == "moderate"
    assert apply_cap_floor("moderate", unconfirmed) == "moderate"


# --- agent ---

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


def _go(client: _Scripted, message: str, history: list[dict]) -> dict:
    return asyncio.run(LLMAgent(client=client).respond(message, history))


def test_after_the_basics_the_model_worded_probe_goes_out_and_nothing_is_classified() -> None:
    client = _Scripted(_resp(PROBE_TEXT, _report(BASICS_FACTS, PROBE_ID)))
    result = _go(client, PATIENT_2, TURN_2)
    assert result["turn_type"] == "followup" and result["severity"] is None
    assert result["response"] == PROBE_TEXT
    assert result["sufficiency"]["missing"] == [PROBE_ID]


@pytest.mark.parametrize("text", [
    "Is she drowsy? Is she drinking? Anything else?",   # two questions
    "ok", "",                                           # not a question
    "x" * 300 + "?",                                    # too long
    '{"arguments": {"severity": "routine"}}',           # a tool-call blob
])
def test_a_bad_model_probe_is_replaced_by_the_fixed_question(text: str) -> None:
    result = _go(_Scripted(_resp(text, _report(BASICS_FACTS, PROBE_ID))), PATIENT_2, TURN_2)
    assert result["response"] == PROBE_QUESTION


def test_a_probe_the_model_did_not_claim_is_worded_by_one_extra_call() -> None:
    client = _Scripted(_resp(None, _report(BASICS_FACTS, "")), _resp(PROBE_TEXT))
    result = _go(client, PATIENT_2, TURN_2)
    assert client.n == 2 and result["response"] == PROBE_TEXT
    assert "probe_not_claimed" in result["sufficiency"]["trace"] and "probe_worded_by_call" in result["sufficiency"]["trace"]


def test_an_unusable_extra_call_falls_back_to_the_fixed_question() -> None:
    client = _Scripted(_resp(None, _report(BASICS_FACTS, "")), _resp("Is she drowsy? Is she drinking?"))
    result = _go(client, PATIENT_2, TURN_2)
    assert client.n == 2 and result["response"] == PROBE_QUESTION
    assert "probe_worded_by_call" not in result["sufficiency"]["trace"]


def test_a_usable_model_probe_costs_no_extra_call() -> None:
    client = _Scripted(_resp(PROBE_TEXT, _report(BASICS_FACTS, PROBE_ID)))
    _go(client, PATIENT_2, TURN_2)
    assert client.n == 1


def test_a_quoted_answer_to_the_probe_lets_the_conversation_classify() -> None:
    facts = [*BASICS_FACTS, {"item_id": PROBE_ID, "status": "answered", "quote": "very sleepy"}]
    client = _Scripted(_resp("ok", _report(facts), _triage("urgent")), _resp("Please go to the nearest hospital today."))
    result = _go(client, PATIENT_3, TURN_3)
    assert result["turn_type"] == "triage" and result["severity"] == "urgent"
    assert result["sufficiency"]["covered"] is True


def test_an_unanswered_probe_is_not_asked_twice_and_a_routine_result_is_raised() -> None:
    client = _Scripted(_resp("ok", _report(BASICS_FACTS), _triage("routine")), _resp("This looks routine."))
    result = _go(client, "I don't know", TURN_3)
    assert result["turn_type"] == "triage" and result["severity"] == "moderate"
    assert "I could not confirm" in result["response"]


def test_an_emergent_answer_to_the_probe_is_never_held() -> None:
    client = _Scripted(_resp("ok", _report(BASICS_FACTS), _triage("emergent")), _resp("Call 911 now."))
    result = _go(client, "She is not waking up", TURN_3)
    assert result["severity"] == "emergent"


def test_the_prompt_tells_the_model_how_to_word_the_probe() -> None:
    from llm.prompts import build_system_prompt
    prompt = build_system_prompt(sufficiency=True)
    assert PROBE_ID in prompt and "one question" in prompt.lower()


def test_a_screen_asked_earlier_is_not_asked_again_after_the_probe() -> None:
    # the model never reported the screen; the probe came in between, so the screen was not the last question
    facts = [f for f in BASICS_FACTS if f["item_id"] != "u:screen"]
    client = _Scripted(_resp(None, _triage("moderate"), _report(facts)), _resp("See a clinic soon."))
    result = _go(client, PATIENT_3, TURN_3)
    assert result["turn_type"] == "triage"
    assert not any(item.startswith("u:") for item in result["sufficiency"]["missing"])
