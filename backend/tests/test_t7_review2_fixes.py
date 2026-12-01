"""Tests for the second review of the T7 harness. No network, no provider calls.

Coordinator tests replace the worker process with a small script, so they test the real
dispatch, spend-gate and stop logic without running conversations.
"""

import asyncio
import fcntl
import json
import os
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from llm.base import BaseLLMClient, LLMMessage, LLMResponse
from scripts.symptom_eval import t7_cli
from scripts.symptom_eval.t7_arms import ACCOUNT_SPEND_STOPS, ARM_BY_ID, T7_ARMS
from scripts.symptom_eval.t7_clients import (
    CallRecorder,
    SpendLedger,
    T7LLMResponse,
    largest_conversation_costs,
)

MINI = ARM_BY_ID["raw-gpt54-mini"]
LUNA = ARM_BY_ID["raw-gpt6-luna"]


def _fake_worker(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, body: str) -> Path:
    """Replace the worker process with `body`, run once per job; every job is logged to a file."""
    log = tmp_path / "dispatched.txt"
    script = (
        "import json, os, sys, time\n"
        f"LOG = {str(log)!r}\n"
        f"TMP = {str(tmp_path)!r}\n"
        "for line in sys.stdin:\n"
        "    job = json.loads(line)\n"
        "    with open(LOG, 'a') as f:\n"
        "        f.write(job['case_id'] + '\\n')\n"
        + "".join("    " + row + "\n" for row in body.strip().splitlines())
    )
    real = t7_cli.subprocess.Popen
    monkeypatch.setattr(t7_cli.subprocess, "Popen", lambda cmd, **kw: real([sys.executable, "-c", script], **kw))
    return log


DONE = "print(json.dumps({**job, 'status': 'done', 'convo_cost_usd': 0.0, 'host_violation': False}), flush=True)"


def _spend(ledger_dir: Path, arm: Any, total: float, each: float = 0.05) -> None:
    """Record earlier conversations worth `total`, one attempt each, as already settled."""
    ledger = SpendLedger(str(ledger_dir / "worker-9.jsonl"))
    tokens = int(each / arm.price_in * 1_000_000)
    for i in range(round(total / each)):
        ledger.settle(f"c{i}", arm, f"old{i}", 0, tokens, 0, 0, "stop", 1.0, None, None, attempt_id=f"a{i}")


# 1a: a case run in the pilot and again in the full run is two conversations, not one
def test_each_attempt_is_its_own_conversation(tmp_path: Path) -> None:
    ledger = SpendLedger(str(tmp_path / "worker-0.jsonl"))
    tokens = int(0.04 / MINI.price_in * 1_000_000)
    for attempt in ("pilot-5", "full-5"):
        ledger.settle(attempt, MINI, "5", 0, tokens, 0, 0, "stop", 1.0, None, None, attempt_id=attempt)
    assert largest_conversation_costs(str(tmp_path))[MINI.arm_id] == pytest.approx(0.04, rel=1e-3)  # not 0.08


# 1b: running conversations hold back new ones but never stop the account for good
def test_running_conversations_do_not_stop_the_account(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _spend(tmp_path / "ledger", MINI, 4.25)
    log = _fake_worker(monkeypatch, tmp_path, "time.sleep(0.3)\n" + DONE)
    cases = ["5", "13", "12", "1", "2", "3"]
    _, _, _, stopped = t7_cli._run_pool(str(tmp_path), "full", [MINI], cases, repeats=1, workers=6, dry_run=False)
    assert sorted(log.read_text().split()) == sorted(cases)
    assert stopped is False


# 1c: an expensive arm that no longer fits does not stop a cheap one on the same account
def test_an_expensive_arm_does_not_stop_a_cheap_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert LUNA.reserve_prior_usd < MINI.reserve_prior_usd
    gap = (MINI.reserve_prior_usd + LUNA.reserve_prior_usd) / 2
    _spend(tmp_path / "ledger", MINI, ACCOUNT_SPEND_STOPS["openai"] - gap, each=0.01)
    log = _fake_worker(monkeypatch, tmp_path, DONE)
    _, _, _, stopped = t7_cli._run_pool(
        str(tmp_path), "full", [MINI, LUNA], ["5"], repeats=1, workers=1, dry_run=False)
    assert log.read_text().split() == ["5"]  # only the cheap arm's job
    assert stopped is True


# 1d: a spend stop inside a conversation waits for running ones before giving up
def test_a_spend_stop_waits_for_running_conversations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    body = """
if job['case_id'] == '5' and not os.path.exists(TMP + '/stopped-once'):
    open(TMP + '/stopped-once', 'w').close()
    print(json.dumps({**job, 'status': 'error', 'error_type': 'SpendStopError', 'host_violation': False}), flush=True)
    continue
time.sleep(0.5)
""" + DONE
    log = _fake_worker(monkeypatch, tmp_path, body)
    _, failed, _, stopped = t7_cli._run_pool(
        str(tmp_path), "full", [LUNA], ["5", "13"], repeats=1, workers=2, dry_run=False)
    assert sorted(log.read_text().split()) == ["13", "5", "5"]
    assert (failed, stopped) == (0, False)


# 2: commands that change a run directory hold its lock first
def test_reset_arm_is_refused_during_a_run(tmp_path: Path) -> None:
    t7_cli.T7ShardStore(str(tmp_path), "full", worker_id=0).write_host_violation(MINI.arm_id, "x")
    with t7_cli.run_lock(str(tmp_path)), pytest.raises(SystemExit, match="another T7 run"):
        t7_cli.reset_arm(str(tmp_path), "full", MINI.arm_id)
    assert (tmp_path / "full" / MINI.arm_id).is_dir()


def test_a_second_pilot_changes_nothing(tmp_path: Path) -> None:
    args = t7_cli.build_parser().parse_args(["pilot", "--run-dir", str(tmp_path), "--dry-run"])
    with t7_cli.run_lock(str(tmp_path)), pytest.raises(SystemExit, match="another T7 run"):
        t7_cli.pilot_command(args)
    assert not (tmp_path / "pilot").exists()


# 3 and 5: workers are covered by the worker lock from the moment they start
def test_workers_hold_the_worker_lock_from_the_start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script = (
        "import json, sys, time\ntime.sleep(1.5)\nfor line in sys.stdin:\n"
        "    print(json.dumps({**json.loads(line), 'status': 'done', 'convo_cost_usd': 0.0}), flush=True)\n"
    )
    real = t7_cli.subprocess.Popen
    monkeypatch.setattr(t7_cli.subprocess, "Popen", lambda cmd, **kw: real([sys.executable, "-c", script], **kw))
    run = threading.Thread(target=t7_cli._run_pool, args=(str(tmp_path), "full", [LUNA], ["5"], 1, 1, True))
    run.start()
    time.sleep(0.5)  # the worker is still "importing"
    try:
        with pytest.raises(SystemExit, match="still alive"), t7_cli.run_lock(str(tmp_path)):
            pass
    finally:
        run.join(timeout=30)


# 4a: stopping a run stops each worker and the simulator process it started
def test_stopping_a_run_also_stops_the_simulator(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pid_file = tmp_path / "simulator.pid"
    script = (
        "import os, signal, subprocess, sys, time\n"
        "child = subprocess.Popen(['sleep', '60'])\n"
        f"open({str(pid_file)!r}, 'w').write(str(child.pid))\n"
        "sys.stdin.readline()\n"
        f"os.kill({os.getpid()}, signal.SIGTERM)\n"
        "time.sleep(60)\n"
    )
    real = t7_cli.subprocess.Popen
    monkeypatch.setattr(t7_cli.subprocess, "Popen", lambda cmd, **kw: real([sys.executable, "-c", script], **kw))
    with pytest.raises(SystemExit):
        t7_cli._run_pool(str(tmp_path), "full", [LUNA], ["5"], repeats=1, workers=1, dry_run=True)
    pid = int(pid_file.read_text())
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            state = Path(f"/proc/{pid}/stat").read_text().split()[2]
        except FileNotFoundError:
            return
        if state == "Z":
            return
        time.sleep(0.1)
    pytest.fail("the simulator process outlived the stopped run")


# 4b: a stop signal never leaves half a result line behind
def test_a_stop_signal_during_a_save_waits_for_the_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def stop_now(signum: int, frame: Any) -> None:
        raise SystemExit(143)

    real_asdict = t7_cli.asdict

    def asdict_then_signal(obj: Any) -> Any:
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(0.05)
        return real_asdict(obj)

    store = t7_cli.T7ShardStore(str(tmp_path), "full", worker_id=0)
    record = t7_cli.T7CheckpointRecord(
        status="done", arm_id=LUNA.arm_id, variant="lay", case_id="5", repeat=0, completed_at="t",
        confusion_row={}, parse_status=None, severity_line_was_last=None, invalid_severity_coerced=False,
        output_limit_reached=False, final_reasoning=None, prompt_tokens=0, completion_tokens=0,
        reasoning_tokens=0, estimated_cost_usd=0.0, provider_cost_usd=None, total_latency_seconds=0.0,
        call_latencies_seconds=[], transcript=[{"x": "y" * 20000}],
    )
    previous = signal.signal(signal.SIGTERM, stop_now)
    monkeypatch.setattr(t7_cli, "asdict", asdict_then_signal)
    try:
        with pytest.raises(SystemExit):
            store.append_done(record)
    finally:
        signal.signal(signal.SIGTERM, previous)
    lines = (tmp_path / "full" / LUNA.arm_id / "shard-0.jsonl").read_text().splitlines()
    assert json.loads(lines[0])["case_id"] == "5"


# 6: results without a manifest never reach a report
def test_results_without_a_manifest_block_the_report(tmp_path: Path) -> None:
    from tests.test_t7_review_fixes import _full_dry_run

    _full_dry_run(tmp_path)
    (tmp_path / "full" / MINI.arm_id / "manifest.json").unlink()
    with pytest.raises(SystemExit, match="no manifest"):
        t7_cli.generate_report(str(tmp_path), str(tmp_path / "r.md"))


def test_a_report_mixing_dry_and_live_arms_is_refused(tmp_path: Path) -> None:
    from tests.test_t7_review_fixes import _full_dry_run

    _full_dry_run(tmp_path)
    path = tmp_path / "full" / MINI.arm_id / "manifest.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "model_id": "live-model"}))
    with pytest.raises(SystemExit, match="mixed"):
        t7_cli.generate_report(str(tmp_path), str(tmp_path / "r.md"))


def test_the_report_lists_every_missing_conversation(tmp_path: Path) -> None:
    t7_cli._write_manifests(str(tmp_path), "full", list(T7_ARMS), repeats=1, dry_run=True)
    out = tmp_path / "r.md"
    t7_cli.generate_report(str(tmp_path), str(out))
    missing_rows = [line for line in out.read_text().splitlines()
                    if line.startswith(("| raw-", "| pipeline-")) and line.count("|") == 4]
    assert len(missing_rows) == 7 * 27


# 7: the wiring the first round of tests did not reach
def test_a_live_full_run_requires_a_live_pilot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(t7_cli, "_preflight_checks", lambda *a: None)
    t7_cli._write_manifests(str(tmp_path), "pilot", list(T7_ARMS), repeats=1, dry_run=True)
    (tmp_path / "pilot" / t7_cli.LOCKED_HOSTS_FILE).write_text("{}")
    args = t7_cli.build_parser().parse_args(["run", "--run-dir", str(tmp_path), "--repeats", "2"])
    with pytest.raises(SystemExit, match="dry run"):
        t7_cli.run_command(args)
    assert not (tmp_path / "full").exists()


def test_a_live_run_needs_every_provider_credential(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(t7_cli, "required_mode_problems", list)
    monkeypatch.setattr(t7_cli, "uncommitted_code", list)
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.setenv(name, "x")
    monkeypatch.delenv("OPENROUTER_API_KEY")
    with pytest.raises(SystemExit, match="credential"):
        t7_cli._preflight_checks(str(tmp_path), False, 6)


class _Severity(BaseLLMClient):
    @property
    def model_name(self) -> str:
        return "stub"

    async def chat(self, messages: list[LLMMessage], tools: Any = None, temperature: float = 0.2,
                   stop: Any = None, force_tool: Any = None) -> LLMResponse:
        await asyncio.sleep(0.01)
        return T7LLMResponse(content="Go now.\nSEVERITY: urgent", tool_calls=None, finish_reason="stop",
                             model="stub", usage={"prompt_tokens": 10, "completion_tokens": 10})


def test_a_raw_worker_saves_per_turn_latency_and_its_attempt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def stub_client(arm: Any, model_id: str, ledger: SpendLedger) -> tuple[CallRecorder, CallRecorder]:
        recorder = CallRecorder(_Severity(), arm, ledger)
        return recorder, recorder

    monkeypatch.setattr(t7_cli, "build_arm_client", stub_client)
    monkeypatch.setattr(t7_cli, "resolve_model_id", lambda arm: "stub")
    job = {"arm_id": LUNA.arm_id, "case_id": "5", "repeat": 0, "attempt_id": "attempt-1"}
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO(json.dumps(job) + "\n"))
    t7_cli.worker_command(t7_cli.build_parser().parse_args(
        ["worker", "--run-dir", str(tmp_path), "--phase", "full", "--worker-id", "0"]))
    record = json.loads((tmp_path / "full" / LUNA.arm_id / "shard-0.jsonl").read_text())
    assert len(record["turn_latencies_seconds"]) == 1 and record["turn_latencies_seconds"][0] > 0
    ledger = [json.loads(line) for line in (tmp_path / "ledger" / "worker-0.jsonl").read_text().splitlines()]
    assert {entry["attempt_id"] for entry in ledger} == {"attempt-1"}


def test_the_ledger_check_waits_for_other_workers(tmp_path: Path) -> None:
    ledger_dir = tmp_path / "ledger"
    ledger_dir.mkdir()
    ledger = SpendLedger(str(ledger_dir / "worker-0.jsonl"))
    with open(ledger_dir / ".lock", "a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        call = threading.Thread(target=ledger.reserve, args=("c", LUNA, "5", 0, 100))
        call.start()
        call.join(timeout=0.5)
        assert call.is_alive()  # blocked behind the other worker's check
    call.join(timeout=5)
    assert not call.is_alive()
