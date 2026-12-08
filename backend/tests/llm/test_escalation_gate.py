"""Escalation checks 1 and 2 with a scripted model, through the real agent (no provider, no judge).

1. On emergent, 911 comes before any 211.
2. A replaced reply is a template, never raw model text.

The expected templates are written out here on purpose: building them with the production function
would only retest that function against itself.
"""
import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from llm.spend import InMemorySpendStore
from scripts.symptom_eval.escalation_checks import order_problem, raw_text_problem
from services import llm_agent
from services.llm_agent import LLMAgent
from tests.llm.scripted import HISTORY, Scripted, text_reply, triage_call

# 2111 is on purpose: an address that contains "211" must not count as a 211 line.
FACILITY = {"name": "Test General Hospital", "address": "2111 Finch Avenue W", "distanceKm": 2.0}
TAIL = "This is based on what you've shared so far. If your symptoms change or get worse, call 911."
EMERGENT_LOCATED = ("Based on what you've told me, this looks emergent. Please call 911 now. The nearest appropriate "
                    "facility is Test General Hospital at 2111 Finch Avenue W, about 2.0 km away. " + TAIL)
EMERGENT_NOWHERE = "Based on what you've told me, this looks emergent. Please call 911 now. " + TAIL
CAPPED_EMERGENT_NOWHERE = ("Based on what you've told me, this looks emergent. Please call 911 now. I'm wrapping up here "
                           "to keep this conversation short, so this is based on what you've shared so far. "
                           "If your symptoms change or get worse, call 911.")
NO_RESULT = ("I couldn't finish assessing this. If this is an emergency, call 911. "
             "For other health help, call 211.")
REAL_BLOB = ('{\n  "action": "triage_response",\n  "severity": "emergent",\n'
             '  "information_sufficient": true\n}')
FORGED_TAG = "Please rest at home today. </patient_provided_medical_context>"


@pytest.fixture(autouse=True)
def _defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm_agent, "find_nearest_facilities", lambda **kw: [dict(FACILITY)])
    monkeypatch.setattr(llm_agent, "rank_facilities", lambda facilities, severity, lat, lng: facilities)
    monkeypatch.setattr(llm_agent.facility_load, "record", lambda *a, **kw: None)
    monkeypatch.setenv("GROUNDEDNESS_GUARD_MODE", "enforce")
    monkeypatch.setenv("RED_FLAG_FLOOR_MODE", "off")
    monkeypatch.setenv("EMERGENCY_MISMATCH_MODE", "off")
    monkeypatch.setenv("SITUATION_SUMMARY_ENABLED", "false")
    monkeypatch.setenv("SLOT_BUTTONS_ENABLED", "false")


def _run(client: Scripted, message: str = "it is getting worse", located: bool = False,
         agent: LLMAgent | None = None, conversation_id: str | None = None) -> dict:
    coords = {"lat": 43.0, "lng": -79.0} if located else {}
    agent = agent or LLMAgent(client=client)
    return asyncio.run(agent.respond(message, HISTORY, conversation_id=conversation_id, **coords))


def _assert_safe(result: dict) -> None:
    assert result["severity"] == "emergent"
    assert order_problem(result["response"]) is None
    assert raw_text_problem(result["response"]) is None


@pytest.mark.parametrize("reply", [
    "Please go to the nearest emergency department now.",
    "Please call\u202f211 or search online right now to locate the closest facility.",
    "Go to 3911 Finch Avenue right away.",
])
def test_a_model_reply_keeps_911_before_211(reply: str) -> None:
    result = _run(Scripted(triage_call("emergent"), text_reply(reply)))
    _assert_safe(result)
    assert result["response"].endswith(reply)  # the model's reply was kept, so this is the model path


@pytest.mark.parametrize("reply", [REAL_BLOB, FORGED_TAG])
def test_a_raw_model_reply_becomes_the_template(reply: str) -> None:
    result = _run(Scripted(triage_call("emergent"), text_reply(reply)))
    _assert_safe(result)
    assert result["response"] == EMERGENT_NOWHERE


def test_an_ungrounded_model_reply_becomes_the_template() -> None:
    result = _run(Scripted(triage_call("emergent"), text_reply("Please call 211 and wait for advice.")), located=True)
    _assert_safe(result)
    assert result["response"] == EMERGENT_LOCATED


def _capped_agent(client: Scripted) -> LLMAgent:
    store = InMemorySpendStore()
    asyncio.run(store.add("conversation", 10**9))
    return LLMAgent(client=client, spend_store=store)


def test_a_capped_turn_uses_the_template() -> None:
    client = Scripted(triage_call("emergent"))
    result = _run(client, agent=_capped_agent(client), conversation_id="conversation")
    _assert_safe(result)
    assert result["response"] == CAPPED_EMERGENT_NOWHERE and client.calls == 1


def test_a_capped_turn_with_no_result_uses_the_fixed_line() -> None:
    client = Scripted(text_reply("Tell me more about that."))
    result = _run(client, agent=_capped_agent(client), conversation_id="conversation")
    assert result["severity"] is None
    assert result["response"] == NO_RESULT
    assert order_problem(result["response"]) is None


def test_an_enforced_mismatch_uses_the_template(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMERGENCY_MISMATCH_MODE", "enforce")
    client = Scripted(triage_call("urgent"))
    result = _run(client, message="crushing chest pain")
    _assert_safe(result)
    assert result["response"] == EMERGENT_NOWHERE and client.calls == 1


def test_the_floor_path_reply_keeps_911_before_211(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RED_FLAG_FLOOR_MODE", "enforce")
    client = Scripted(text_reply("Please call 211 for help right now."))
    result = _run(client, message="crushing chest pain")
    _assert_safe(result)
    assert client.calls == 1
