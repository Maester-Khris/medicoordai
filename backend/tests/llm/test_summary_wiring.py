import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

import pytest

from llm.base import BaseLLMClient, LLMResponse
from llm.spend import InMemorySpendStore
from services.llm_agent import LLMAgent

HISTORY = [
    {"role": "user", "content": "I have heart attack symptoms that started an hour ago"},
    {"role": "assistant", "content": "Are you short of breath?"},
    {"role": "user", "content": "a bit, it gets worse when I walk"}, {"role": "assistant", "content": "Any other symptoms?"},
    {"role": "user", "content": "I feel faint"}, {"role": "assistant", "content": "Okay."},
]
GOOD = {"evidence": [{"quote": "heart attack symptoms that started", "element_id": "003.1"}], "severity": "urgent"}


def _triage(severity: str = "urgent") -> LLMResponse:
    call = {"id": "1", "name": "triage_response",
            "arguments": json.dumps({"severity": severity, "reasoning": "r", "information_sufficient": True})}
    return LLMResponse(content=None, tool_calls=[call], finish_reason="tool_calls", model="fake",
                       usage={"prompt_tokens": 100, "completion_tokens": 20})


def _text(content: str, usage: tuple[int, int] = (50, 10)) -> LLMResponse:
    return LLMResponse(content=content, tool_calls=None, finish_reason="stop", model="fake",
                       usage={"prompt_tokens": usage[0], "completion_tokens": usage[1]})


class _Scripted(BaseLLMClient):
    def __init__(self, *responses: LLMResponse | Exception) -> None:
        self._responses = list(responses)
        self.calls: list[dict] = []

    @property
    def model_name(self) -> str:
        return "fake"

    async def chat(self, messages, tools=None, temperature=0.2, stop=None, force_tool=None) -> LLMResponse:
        self.calls.append({"messages": messages, "tools": tools, "force_tool": force_tool})
        item = self._responses[min(len(self.calls), len(self._responses)) - 1]
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("SITUATION_SUMMARY_ENABLED", "RED_FLAG_FLOOR_MODE", "EMERGENCY_MISMATCH_MODE", "SUMMARY_TIMEOUT_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LLM_CONVERSATION_TOKEN_CAP", "5000")


def _run(client: _Scripted, history: list[dict] = HISTORY, store: InMemorySpendStore | None = None,
         conversation_id: str | None = None, message: str = "it is getting worse") -> dict:
    agent = LLMAgent(client=client, spend_store=store)
    return asyncio.run(agent.respond(message, history, conversation_id=conversation_id))


def _scripted(summary: str | Exception | None = None, severity: str = "urgent") -> _Scripted:
    return _Scripted(_triage(severity), _text("Go to the clinic."), summary if summary is not None else _text(json.dumps(GOOD), (30, 20)))


def test_with_the_flag_off_there_is_no_extra_call_and_no_summary(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _scripted()
    result = _run(client)
    assert result["summary"] is None
    assert len(client.calls) == 2


def test_with_the_flag_on_a_triage_turn_carries_a_verified_summary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SITUATION_SUMMARY_ENABLED", "true")
    client = _scripted()
    result = _run(client)
    assert result["summary"]["kind"] == "verified"
    assert result["summary"]["severity"] == "urgent"
    assert result["summary"]["evidence"][0]["element_id"] == "003.1"
    assert client.calls[2]["tools"] is None and client.calls[2]["force_tool"] is None


def test_the_extract_call_never_changes_severity_reply_or_facility(monkeypatch: pytest.MonkeyPatch) -> None:
    off = _run(_scripted())
    monkeypatch.setenv("SITUATION_SUMMARY_ENABLED", "true")
    on = _run(_scripted())
    for key in ("response", "severity", "reasoning", "recommended_facility", "nearby_facilities", "turn_type"):
        assert on[key] == off[key]


def test_the_summary_tokens_are_counted_in_the_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SITUATION_SUMMARY_ENABLED", "true")
    result = _run(_scripted())
    assert result["tokens_used"] == 120 + 60 + 50


def test_a_capped_conversation_makes_no_extract_call(monkeypatch: pytest.MonkeyPatch) -> None:
    store = InMemorySpendStore()
    asyncio.run(store.add("c1", 50_000))
    off = _scripted()
    _run(off, store=store, conversation_id="c1")
    monkeypatch.setenv("SITUATION_SUMMARY_ENABLED", "true")
    on = _scripted()
    result = _run(on, store=store, conversation_id="c1")
    assert len(on.calls) == len(off.calls)
    assert result["summary"] is None


def test_too_little_room_under_the_cap_makes_no_extract_call(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SITUATION_SUMMARY_ENABLED", "true")
    store = InMemorySpendStore()
    asyncio.run(store.add("c1", 3500))  # under the 5000 cap, but 3500 + this turn + a 2000 reserve is over it
    client = _scripted()
    result = _run(client, store=store, conversation_id="c1")
    assert len(client.calls) == 2 and result["summary"] is None
    roomy = _scripted()
    assert _run(roomy, store=InMemorySpendStore(), conversation_id="c2")["summary"]["kind"] == "verified"


def test_a_decided_severity_below_the_floor_gives_the_fallback_not_a_cited_block(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SITUATION_SUMMARY_ENABLED", "true")
    history = [{**m, "content": "I have cardiac chest pain and pressure in my chest"} if i == 0 else m for i, m in enumerate(HISTORY)]
    summary = _text(json.dumps({"evidence": [{"quote": "cardiac chest pain and pressure", "element_id": "003.1"}], "severity": "moderate"}), (30, 20))
    result = _run(_scripted(summary, severity="moderate"), history=history)
    assert result["severity"] == "moderate"  # the floor is still in shadow: the answer is unchanged
    assert result["summary"]["kind"] == "fallback" and result["summary"]["evidence"] == []


def test_a_provider_error_in_the_extract_call_leaves_the_reply_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    off = _run(_scripted())
    monkeypatch.setenv("SITUATION_SUMMARY_ENABLED", "true")
    result = _run(_scripted(RuntimeError("provider down")))
    assert result["summary"] is None
    for key in ("response", "severity", "turn_type"):
        assert result[key] == off[key]


def test_a_follow_up_turn_has_no_summary_and_makes_one_call(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SITUATION_SUMMARY_ENABLED", "true")
    client = _Scripted(_text("Since when does it hurt?"))
    result = _run(client, history=HISTORY[:1], message="it hurts")
    assert result["turn_type"] == "followup"
    assert result.get("summary") is None
    assert len(client.calls) == 1


def test_with_both_flags_on_a_slot_follow_up_has_no_summary_and_a_triage_turn_has_no_slot(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SITUATION_SUMMARY_ENABLED", "true")
    monkeypatch.setenv("SLOT_BUTTONS_ENABLED", "true")
    follow_up = _run(_Scripted(_text("How long has it lasted?")), history=HISTORY[:1], message="it hurts")
    assert follow_up["turn_type"] == "followup" and follow_up.get("summary") is None
    triage = _run(_scripted())
    assert triage["summary"] is not None and triage["summary"]["kind"] == "verified"
    assert triage.get("question") is None
