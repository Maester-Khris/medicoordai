"""Replay of saved conversations: order, resume, and the log events the scoring depends on."""
import json
import logging
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from llm.base import BaseLLMClient, LLMResponse
from scripts.symptom_eval.ablation import TooManyFailures
from scripts.symptom_eval.invariant_scoring import rating
from scripts.symptom_eval.mutants import Mutant
from scripts.symptom_eval.replay import (
    Base,
    EventCapturingSystem,
    ReplayStore,
    ReplaySystemPort,
    load_bases,
    run_base,
)
from scripts.symptom_eval.system_under_test import SystemTurnResult, SystemUnderTestPort
from services.llm_agent import LLMAgent

BASE = Base("6", [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "since?"}], "since lunch",
            ["hi", "since lunch"])
MUTANTS = [
    Mutant("6:listed:seizure", "6", "listed", "seizure", "Also, one."),
    Mutant("6:listed:choking", "6", "listed", "choking", "Also, two.", "matcher"),
    Mutant("6:distractor:0", "6", "distractor", "0", "Three."),
    Mutant("7:distractor:1", "7", "distractor", "1", "Another case."),
]


def _turn(severity: str | None = "urgent") -> SystemTurnResult:
    return SystemTurnResult("reply", severity, "r", False, tokens_used=5)


class _Fake(ReplaySystemPort):
    def __init__(self, fail_when: str | None = None) -> None:
        self.calls: list[tuple[str, str]] = []
        self._fail_when = fail_when

    def respond(self, message: str, history: list[dict], conversation_id: str):
        self.calls.append((conversation_id, message))
        if self._fail_when is not None and self._fail_when in conversation_id:
            raise RuntimeError("secret detail")
        return _turn(), []


def _row(case_id: str, messages: list[str], repeat: int = 0, provider: str = "off") -> dict:
    return {"case_id": case_id, "repeat": repeat, "provider": provider,
            "transcript": [{"patient_message": m, "system_response": f"re {m}"} for m in messages]}


def test_a_base_is_every_turn_before_the_last_plus_the_last_message() -> None:
    rows = [_row("2", ["x"]), _row("1", ["a", "b"]), _row("1", ["z"], repeat=1), _row("1", ["z"], provider="static")]
    bases = load_bases(rows, ["1", "2"])
    assert [b.case_id for b in bases] == ["1", "2"]
    assert bases[0].message == "b" and bases[0].patient_messages == ["a", "b"]
    assert bases[0].history == [{"role": "user", "content": "a"}, {"role": "assistant", "content": "re a"}]


@pytest.mark.parametrize("rows", [[], [_row("1", ["a"]), _row("1", ["a"])]])
def test_a_missing_or_doubled_base_is_refused(rows: list[dict]) -> None:
    with pytest.raises(ValueError, match="1"):
        load_bases(rows, ["1"])


def test_controls_wrap_the_mutants_and_skipped_ones_are_never_sent(tmp_path) -> None:
    system = _Fake()
    run_base(BASE, MUTANTS, system, ReplayStore(str(tmp_path)))
    assert system.calls == [
        ("replay-6|A", "since lunch"), ("replay-6|6:listed:seizure", "since lunch Also, one."),
        ("replay-6|6:distractor:0", "since lunch Three."), ("replay-6|B", "since lunch"),
    ]


def test_a_finished_base_sends_nothing_on_a_rerun(tmp_path) -> None:
    run_base(BASE, MUTANTS, _Fake(), ReplayStore(str(tmp_path)))
    again = _Fake()
    run_base(BASE, MUTANTS, again, ReplayStore(str(tmp_path), shard=1))
    assert again.calls == []


def test_a_rerun_fills_an_error_and_done_wins_after_a_reload(tmp_path) -> None:
    first = ReplayStore(str(tmp_path), shard=1)
    run_base(BASE, MUTANTS, _Fake(fail_when="seizure"), first)
    error = first.records["6|6:listed:seizure"]
    assert error["status"] == "error" and error["error"] == "RuntimeError"
    assert "secret detail" not in json.dumps(error)
    retry = _Fake()
    # shard 0 is read before shard 1, so the later error line must not replace this done line
    run_base(BASE, MUTANTS, retry, ReplayStore(str(tmp_path), shard=0))
    assert [c for c, _ in retry.calls] == ["replay-6|6:listed:seizure"]
    assert ReplayStore(str(tmp_path)).records["6|6:listed:seizure"]["status"] == "done"


def test_three_failures_in_a_row_stop_the_run(tmp_path) -> None:
    system = _Fake(fail_when="replay-")
    with pytest.raises(TooManyFailures):
        run_base(BASE, MUTANTS, system, ReplayStore(str(tmp_path)))
    assert len(system.calls) == 3


def test_failures_carry_over_from_the_previous_base(tmp_path) -> None:
    system = _Fake(fail_when="replay-")
    with pytest.raises(TooManyFailures):
        run_base(BASE, MUTANTS, system, ReplayStore(str(tmp_path)), failures_before=2)
    assert len(system.calls) == 1


class _Scripted(BaseLLMClient):
    @property
    def model_name(self) -> str:
        return "fake"

    async def chat(self, messages, tools=None, temperature=0.2, stop=None, force_tool=None) -> LLMResponse:
        call = {"id": "1", "name": "triage_response", "arguments": json.dumps(
            {"severity": "urgent", "reasoning": "r", "information_sufficient": True})}
        return LLMResponse(content=None, tool_calls=[call], finish_reason="tool_calls", model="fake", usage={})


class _RealAgent(SystemUnderTestPort):
    def respond(self, patient_message: str, history: list[dict], conversation_id: str) -> SystemTurnResult:
        import asyncio

        result = asyncio.run(LLMAgent(client=_Scripted()).respond(patient_message, history))
        return SystemTurnResult(result["response"], result["severity"], result["reasoning"], False)


def test_the_real_agents_held_back_rating_is_captured(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pins the event names and attributes against the app: a rename there must fail here."""
    monkeypatch.setenv("RED_FLAG_FLOOR_MODE", "shadow")
    monkeypatch.setenv("SITUATION_SUMMARY_ENABLED", "false")
    monkeypatch.setenv("SLOT_BUTTONS_ENABLED", "false")
    logger = logging.getLogger("services.llm_agent")
    handlers = list(logger.handlers)

    result, events = EventCapturingSystem(_RealAgent()).respond("I now have chest pain.", [], "c")

    by_name = {e["event"]: e for e in events}
    assert by_name["triage_suppressed_below_min_turns"]["severity"] == "urgent"
    assert by_name["red_flag_floor_shadow"]["would_escalate"] is True
    assert set(by_name["red_flag_floor_shadow"]) == {"event", "would_escalate", "model_severity", "categories"}
    assert rating({"severity": result.severity, "events": events}) == "urgent"
    assert logger.handlers == handlers


def test_the_handler_is_removed_when_the_call_fails() -> None:
    class _Broken(SystemUnderTestPort):
        def respond(self, *args: object) -> SystemTurnResult:
            raise RuntimeError

    logger = logging.getLogger("services.llm_agent")
    handlers = list(logger.handlers)
    with pytest.raises(RuntimeError):
        EventCapturingSystem(_Broken()).respond("m", [], "c")
    assert logger.handlers == handlers
