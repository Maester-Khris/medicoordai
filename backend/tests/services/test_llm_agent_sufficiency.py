import asyncio
import json
import logging

import pytest

from llm.base import BaseLLMClient, LLMResponse
from llm.prompts import build_system_prompt
from services.llm_agent import LLMAgent, _sufficiency_view
from services.triage_state import required_items

HISTORY = [
    {"role": "user", "content": "I feel unwell"}, {"role": "assistant", "content": "Since when?"},
    {"role": "user", "content": "an hour"}, {"role": "assistant", "content": "Anything else?"},
    {"role": "user", "content": "just tired"}, {"role": "assistant", "content": "Okay."},
]


def _call(name: str, args: dict | str) -> dict:
    return {"id": name, "name": name, "arguments": args if isinstance(args, str) else json.dumps(args)}


def _resp(content: str | None = None, *calls: dict) -> LLMResponse:
    return LLMResponse(content=content, tool_calls=list(calls) or None,
                       finish_reason="tool_calls" if calls else "stop", model="fake", usage={})


def _triage(severity: str = "moderate") -> dict:
    return _call("triage_response", {"severity": severity, "reasoning": "r", "information_sufficient": True})


def _report(facts: list[dict] | None = None, asking: str = "") -> dict:
    return _call("report_facts", {"complaint_code": "", "facts": facts or [], "asking": asking})


class _Recorder(BaseLLMClient):
    def __init__(self, *responses: LLMResponse) -> None:
        self._responses = list(responses)
        self.calls: list[dict] = []

    @property
    def model_name(self) -> str:
        return "fake"

    async def chat(self, messages, tools=None, temperature=0.2, stop=None, force_tool=None) -> LLMResponse:
        self.calls.append({"messages": messages, "tools": [t.name for t in tools or []], "force_tool": force_tool})
        return self._responses[min(len(self.calls), len(self._responses)) - 1]


def _respond(client: _Recorder, message: str, history: list[dict]) -> dict:
    return asyncio.run(LLMAgent(client=client).respond(message, history))


def _records(caplog: pytest.LogCaptureFixture, name: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.message == name]


def test_off_mode_never_offers_report_facts_and_prompt_unchanged(monkeypatch) -> None:
    monkeypatch.delenv("TRIAGE_SUFFICIENCY", raising=False)
    client = _Recorder(_resp("How long has it lasted?"))
    _respond(client, "my head hurts", [])
    call = client.calls[0]
    assert call["tools"] == ["triage_response"]
    system = call["messages"][0].content
    assert "report_facts" not in system and system.startswith(build_system_prompt(4, "legacy", False))


@pytest.mark.parametrize("mode", ["shadow", "enforce"])
def test_shadow_and_enforce_offer_report_facts_and_the_prompt_block(monkeypatch, mode: str) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", mode)
    client = _Recorder(_resp("How long has it lasted?"))
    _respond(client, "my head hurts", [])
    call = client.calls[0]
    assert call["tools"] == ["triage_response", "report_facts"]
    assert "report_facts" in call["messages"][0].content


def test_shadow_logs_decision_and_does_not_change_reply(monkeypatch, caplog) -> None:
    # same scripted answers with and without a report_facts call riding along: the result must be equal
    monkeypatch.delenv("TRIAGE_SUFFICIENCY", raising=False)
    off_followup = _respond(_Recorder(_resp("How long has it lasted?")), "my head hurts", [])
    off_triage = _respond(_Recorder(_resp(None, _triage("moderate")), _resp("Go to a clinic.")), "just tired", HISTORY)

    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "shadow")
    facts = [{"item_id": "u:choking", "status": "answered", "quote": "my head hurts"}]
    with caplog.at_level(logging.INFO, logger="services.llm_agent"):
        on_followup = _respond(_Recorder(_resp("How long has it lasted?", _report(facts, "u:breathing"))), "my head hurts", [])
        on_triage = _respond(_Recorder(_resp(None, _triage("moderate"), _report()), _resp("Go to a clinic.")), "just tired", HISTORY)

    assert on_followup == off_followup  # a report_facts-only side call is not an "unexpected tool call"
    assert on_triage == off_triage
    events = _records(caplog, "sufficiency_shadow")
    assert len(events) == 2
    first = events[0]
    assert first.decision_action == "ask" and first.actual_action == "followup"
    assert first.asking == "u:breathing" and first.user_turns == 0
    assert "u:choking" not in first.missing and "u:breathing" in first.missing
    assert events[1].actual_action == "triage" and events[1].user_turns == 3
    assert all(r.levelno == logging.WARNING for r in events)


def test_shadow_malformed_report_counts_as_no_report(monkeypatch, caplog) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "shadow")
    client = _Recorder(_resp("How long?", _call("report_facts", "{not json")))
    with caplog.at_level(logging.INFO, logger="services.llm_agent"):
        result = _respond(client, "my head hurts", [])
    assert result["turn_type"] == "followup" and result["response"] == "How long?"
    (event,) = _records(caplog, "sufficiency_shadow")
    assert len(event.missing) == 8


def test_off_mode_logs_nothing(monkeypatch, caplog) -> None:
    monkeypatch.delenv("TRIAGE_SUFFICIENCY", raising=False)
    with caplog.at_level(logging.INFO, logger="services.llm_agent"):
        _respond(_Recorder(_resp("How long?")), "my head hurts", [])
    assert _records(caplog, "sufficiency_shadow") == []


def test_sufficiency_view_verifies_quotes_and_regex() -> None:
    known, required, decision = _sufficiency_view(None, ["hello"], 0, max_followups=4)
    assert known == {} and len(required) == 8 and decision.action == "ask"
    report = {"complaint_code": "", "facts": [{"item_id": "u:choking", "status": "answered", "quote": "not said"}], "asking": ""}
    assert _sufficiency_view(report, ["hello"], 0, max_followups=4)[0] == {}
    known, _, _ = _sufficiency_view(None, ["I have chest pain"], 0, max_followups=4)
    assert set(known) == {"u:chest_pain"}
    _, _, capped = _sufficiency_view(None, ["hello"], 4, max_followups=4)
    assert capped.action == "classify_with_gaps"
    assert tuple(required_items(None)) == required
