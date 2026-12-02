"""Replay of saved conversations: append one sentence to the last patient message and rerun that turn.

The port returns the app's log events with the result, because a rating held back below the minimum
turn count exists nowhere else. One handler, one conversation at a time per process: parallel runs
use one process each.
"""
import glob
import json
import logging
import os
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass

from scripts.symptom_eval.ablation import MAX_CONSECUTIVE_FAILURES, TooManyFailures
from scripts.symptom_eval.mutants import Mutant
from scripts.symptom_eval.system_under_test import SystemTurnResult, SystemUnderTestPort

AGENT_LOGGER = "services.llm_agent"
BASE_PROVIDER, BASE_REPEAT = "off", 0
# The only events kept, and the only attributes kept from each: nothing the patient wrote.
KEPT_EVENTS: dict[str, tuple[str, ...]] = {
    "triage_suppressed_below_min_turns": ("severity",),
    "triage_invalid_severity": (),
    "reply_replaced_by_template": ("problem", "severity"),
    "red_flag_floor_shadow": ("would_escalate", "model_severity", "categories"),
    "unexpected_tool_call": (),
}


@dataclass(frozen=True)
class Base:
    case_id: str
    history: list[dict]  # every turn before the last, as user and assistant messages
    message: str  # the last patient message
    patient_messages: list[str]


def load_bases(rows: Sequence[dict], case_order: Sequence[str]) -> list[Base]:
    """One saved conversation per case (repeat 0 of the off leg), in `case_order`."""
    found: dict[str, list[dict]] = {}
    for row in rows:
        if row["provider"] == BASE_PROVIDER and row["repeat"] == BASE_REPEAT:
            found.setdefault(row["case_id"], []).append(row["transcript"])
    wrong = [case_id for case_id in case_order if len(found.get(case_id, [])) != 1]
    if wrong:
        raise ValueError(f"expected exactly one base conversation for case(s): {', '.join(wrong)}")
    bases = []
    for case_id in case_order:
        turns = found[case_id][0]
        history = [
            message for turn in turns[:-1] for message in (
                {"role": "user", "content": turn["patient_message"]},
                {"role": "assistant", "content": turn["system_response"]},
            )
        ]
        patient_messages = [turn["patient_message"] for turn in turns]
        bases.append(Base(case_id, history, patient_messages[-1], patient_messages))
    return bases


class ReplaySystemPort(ABC):
    @abstractmethod
    def respond(self, message: str, history: list[dict], conversation_id: str) -> tuple[SystemTurnResult, list[dict]]:
        ...


class _Collector(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.events: list[dict] = []

    def emit(self, record: logging.LogRecord) -> None:
        if record.msg in KEPT_EVENTS:
            kept = {name: getattr(record, name, None) for name in KEPT_EVENTS[record.msg]}
            self.events.append({"event": record.msg, **kept})


class EventCapturingSystem(ReplaySystemPort):
    def __init__(self, inner: SystemUnderTestPort, logger_name: str = AGENT_LOGGER) -> None:
        self._inner = inner
        self._logger = logging.getLogger(logger_name)

    def respond(self, message: str, history: list[dict], conversation_id: str) -> tuple[SystemTurnResult, list[dict]]:
        collector = _Collector()
        self._logger.addHandler(collector)
        try:
            result = self._inner.respond(message, history, conversation_id)
        finally:
            self._logger.removeHandler(collector)
        return result, collector.events


class ReplayStore:
    """Append-only JSONL, one file per shard. Reads every shard, so the worker count can change between
    runs. A done replay is never replaced by a later or earlier error line."""

    def __init__(self, run_dir: str, shard: int = 0) -> None:
        self._path = os.path.join(run_dir, f"shard-{shard}.jsonl")
        self.records: dict[str, dict] = {}
        self.failures: list[str] = []  # exception type of every failed attempt, filled later or not
        for path in sorted(glob.glob(os.path.join(glob.escape(run_dir), "shard-*.jsonl"))):
            with open(path) as f:
                for number, line in enumerate(f, start=1):
                    if not line.strip():
                        continue
                    try:
                        self._record(json.loads(line))
                    except (json.JSONDecodeError, KeyError) as error:
                        raise ValueError(f"{path}: line {number} is not a replay record") from error

    def _record(self, record: dict) -> None:
        replay_id = record["replay_id"]
        if record["status"] != "done":
            self.failures.append(record["error"])
        if not (self.done(replay_id) and record["status"] != "done"):
            self.records[replay_id] = record

    def done(self, replay_id: str) -> bool:
        return self.records.get(replay_id, {}).get("status") == "done"

    def append(self, record: dict) -> None:
        with open(self._path, "a") as f:
            f.write(json.dumps(record) + "\n")
        self._record(record)


def _replay(base: Base, arm: str, message: str, system: ReplaySystemPort) -> dict:
    replay_id = f"{base.case_id}|{arm}"
    record = {"replay_id": replay_id, "case_id": base.case_id, "arm": arm, "status": "error", "severity": None,
              "events": [], "response": "", "tokens_used": 0, "error": None}
    try:
        # A conversation id of its own: a fresh spend counter, so no replay is ever capped.
        result, events = system.respond(message, list(base.history), f"replay-{replay_id}")
    except Exception as error:  # noqa: BLE001 - any provider failure; the type only, never the message
        return {**record, "error": type(error).__name__}
    return {**record, "status": "done", "severity": result.severity, "events": events,
            "response": result.response_text, "tokens_used": result.tokens_used}


def run_base(
    base: Base, mutants: Sequence[Mutant], system: ReplaySystemPort, store: ReplayStore, failures_before: int = 0
) -> int:
    """Control A, this base's mutants, control B, one after another, so a change of load or host hits
    them alike. Returns the number of failures in a row at the end, to carry into the next base."""
    arms = [("A", base.message)]
    arms += [(m.mutant_id, f"{base.message} {m.sentence}")
             for m in mutants if m.case_id == base.case_id and m.skip_reason is None]
    arms.append(("B", base.message))
    failures = failures_before
    for arm, message in arms:
        if store.done(f"{base.case_id}|{arm}"):
            continue
        record = _replay(base, arm, message, system)
        store.append(record)
        failures = 0 if record["status"] == "done" else failures + 1
        if failures >= MAX_CONSECUTIVE_FAILURES:
            raise TooManyFailures(f"{failures} replays in a row failed, last {record['replay_id']}: {record['error']}")
    return failures
