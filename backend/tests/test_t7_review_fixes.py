"""One test per finding of the second review of the T7 harness. No network, no provider calls."""

import asyncio
import io
import json
import os
import signal
import subprocess
import sys
from dataclasses import replace

import pytest

from llm.base import BaseLLMClient, LLMMessage, LLMResponse
from scripts.symptom_eval import t7_cli, t7_clients
from scripts.symptom_eval.claude_cli_client import ClaudeCliClient
from scripts.symptom_eval.system_under_test import SystemTurnResult, SystemUnderTestPort
from scripts.symptom_eval.t7_arms import ACCOUNT_SPEND_STOPS, ARM_BY_ID, T7_ARMS
from scripts.symptom_eval.t7_clients import (
    CallRecorder,
    RecordingSystemAdapter,
    SpendLedger,
    SpendStopError,
    T7LLMResponse,
    compute_account_spend,
    load_ledger_entries,
)

MINI = ARM_BY_ID["raw-gpt54-mini"]


class _Reply(BaseLLMClient):
    def __init__(self, cost: float | None = None) -> None:
        self.calls = 0
        self._cost = cost

    @property
    def model_name(self) -> str:
        return "stub"

    async def chat(self, messages, tools=None, temperature=0.2, stop=None, force_tool=None) -> LLMResponse:
        self.calls += 1
        return T7LLMResponse(content="ok", tool_calls=None, finish_reason="stop", model="stub",
                             usage={"prompt_tokens": 10, "completion_tokens": 10}, provider_cost_usd=self._cost)


def _fill_openai_to(ledger: SpendLedger, usd: float) -> None:
    """One earlier reserve that brings OpenAI spend to `usd`, its worst-case output included."""
    tokens = int((usd - MINI.max_output_tokens * MINI.price_out / 1_000_000) / MINI.price_in * 1_000_000)
    ledger.reserve("old", MINI, "x", 0, tokens)


def _call(recorder: CallRecorder) -> None:
    asyncio.run(recorder.chat([LLMMessage("user", "hello")]))


# 1: the simulator stays on the subscription
def test_the_simulator_never_sees_anthropic_api_settings(monkeypatch) -> None:
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"):
        monkeypatch.setenv(name, "x")
    seen: dict = {}

    def runner(cmd, **kwargs):
        seen.update(kwargs)
        return subprocess.CompletedProcess(cmd, 0, stdout="it hurts", stderr="")

    asyncio.run(ClaudeCliClient(runner=runner).chat([LLMMessage("user", "hi")]))
    assert seen["env"] is not None
    assert not [name for name in seen["env"] if name.startswith("ANTHROPIC_")]
    assert "PATH" in seen["env"]


# 3: no call is sent past a spend stop, whatever the coordinator allowed
def test_a_call_that_would_pass_the_spend_stop_is_not_sent(tmp_path) -> None:
    ledger = SpendLedger(str(tmp_path / "worker-0.jsonl"))
    _fill_openai_to(ledger, ACCOUNT_SPEND_STOPS["openai"] - 0.01)
    inner = _Reply()
    with pytest.raises(SpendStopError):
        _call(CallRecorder(inner, MINI, SpendLedger(str(tmp_path / "worker-1.jsonl"))))
    assert inner.calls == 0
    assert compute_account_spend(str(tmp_path))["openai"] <= ACCOUNT_SPEND_STOPS["openai"]


def test_conversation_costs_are_read_back_from_the_ledger_for_a_resume(tmp_path) -> None:
    ledger = SpendLedger(str(tmp_path / "worker-0.jsonl"))
    first = ledger.reserve("a", MINI, "5", 0, 1000)
    second = ledger.reserve("b", MINI, "5", 0, 1000)
    assert t7_clients.largest_conversation_costs(str(tmp_path))[MINI.arm_id] == pytest.approx(first + second)


# 4: the higher of the list price and the provider's own figure counts
def test_a_higher_provider_cost_counts_against_the_stop(tmp_path) -> None:
    recorder = CallRecorder(_Reply(cost=0.5), ARM_BY_ID["raw-gpt-oss"], SpendLedger(str(tmp_path / "worker-0.jsonl")))
    _call(recorder)
    assert compute_account_spend(str(tmp_path))["openrouter"] == pytest.approx(0.5)
    assert recorder.conversation_summary()["estimated_cost_usd"] == pytest.approx(0.5)


# 2: a host violation stops further dispatch for that arm, also on resume
def test_an_arm_with_a_host_violation_gets_no_jobs(tmp_path) -> None:
    arm = ARM_BY_ID["raw-mistral-large"]
    t7_cli.T7ShardStore(str(tmp_path), "full", worker_id=0).write_host_violation(arm.arm_id, "wrong host")
    done, _, total, _ = t7_cli._run_pool(str(tmp_path), "full", [arm], ["5"], repeats=1, workers=1, dry_run=True)
    assert (done, total) == (0, 1)


def test_a_new_host_violation_pauses_the_arm(tmp_path, monkeypatch) -> None:
    script = (
        "import sys,json\n"
        "for line in sys.stdin:\n"
        "    j=json.loads(line); print(json.dumps({**j,'status':'error','error_type':'HostMismatchError','host_violation':True}),flush=True)\n"
    )
    real = subprocess.Popen
    monkeypatch.setattr(t7_cli.subprocess, "Popen", lambda cmd, **kw: real([sys.executable, "-c", script], **kw))
    arm = ARM_BY_ID["raw-deepseek-flash"]
    _, failed, total, _ = t7_cli._run_pool(str(tmp_path), "full", [arm], ["5", "13", "12"], repeats=1, workers=1, dry_run=True)
    assert (failed, total) == (1, 3)


# 5: one run at a time, and no orphans
def test_a_second_run_on_the_same_directory_is_refused(tmp_path) -> None:
    with t7_cli.run_lock(str(tmp_path)), pytest.raises(SystemExit), t7_cli.run_lock(str(tmp_path)):
        pass


def test_a_run_is_refused_while_an_old_worker_is_alive(tmp_path) -> None:
    held = t7_cli.hold_worker_lock(str(tmp_path))
    try:
        with pytest.raises(SystemExit), t7_cli.run_lock(str(tmp_path)):
            pass
    finally:
        held.close()


def test_sigterm_stops_the_workers(tmp_path, monkeypatch) -> None:
    started: list[subprocess.Popen] = []
    real = subprocess.Popen

    def sleepy(cmd, **kwargs):
        proc = real([sys.executable, "-c", f"import os,signal,time,sys; sys.stdin.readline(); os.kill({os.getpid()}, signal.SIGTERM); time.sleep(60)"], **kwargs)
        started.append(proc)
        return proc

    monkeypatch.setattr(t7_cli.subprocess, "Popen", sleepy)
    before = signal.getsignal(signal.SIGTERM)
    with pytest.raises(SystemExit):
        t7_cli._run_pool(str(tmp_path), "full", [T7_ARMS[0]], ["5"], repeats=1, workers=1, dry_run=True)
    started[0].wait(timeout=10)
    assert started[0].returncode == -signal.SIGTERM  # stopped, not left to finish its 60 s sleep
    assert signal.getsignal(signal.SIGTERM) == before


# 6: a dry-run pilot never unlocks a live run
def test_a_dry_run_pilot_does_not_unlock_a_live_run(tmp_path) -> None:
    t7_cli._write_manifests(str(tmp_path), "pilot", list(T7_ARMS), repeats=1, dry_run=True)
    with pytest.raises(SystemExit, match="dry run"):
        t7_cli.require_matching_pilot(str(tmp_path), list(T7_ARMS))


def test_a_changed_configuration_does_not_reuse_the_pilot(tmp_path, monkeypatch) -> None:
    t7_cli._write_manifests(str(tmp_path), "pilot", list(T7_ARMS), repeats=1, dry_run=False)
    t7_cli.require_matching_pilot(str(tmp_path), list(T7_ARMS))
    changed = [replace(a, max_output_tokens=1) if a.arm_id == MINI.arm_id else a for a in T7_ARMS]
    with pytest.raises(SystemExit, match="max_output_tokens"):
        t7_cli.require_matching_pilot(str(tmp_path), changed)


# 7: a setup error fails one conversation, not the worker
def test_a_setup_error_is_reported_and_the_worker_carries_on(tmp_path, monkeypatch, capsys) -> None:
    def broken(*args, **kwargs):
        raise RuntimeError("no credential")

    monkeypatch.setattr(t7_cli, "build_arm_client", broken)
    jobs = [{"arm_id": MINI.arm_id, "case_id": c, "repeat": 0} for c in ("5", "13")]
    monkeypatch.setattr(sys, "stdin", io.StringIO("".join(json.dumps(j) + "\n" for j in jobs)))
    t7_cli.worker_command(t7_cli.build_parser().parse_args(
        ["worker", "--run-dir", str(tmp_path), "--phase", "pilot", "--worker-id", "0"]))
    results = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{\"status\"")]
    assert [r["status"] for r in results] == ["error", "error"]


# 8: each arm has its own retry budget
def test_each_arm_gets_its_own_retry_budget(tmp_path, monkeypatch) -> None:
    budgets: list = []
    real = t7_clients.RetryingLLMClient
    def recording(*args, **kwargs):
        budgets.append(kwargs["budget"])
        return real(*args, **kwargs)

    monkeypatch.setattr(t7_clients, "RetryingLLMClient", recording)
    for name in ("OPENAI_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.setenv(name, "dummy")
    ledger = SpendLedger(str(tmp_path / "worker-0.jsonl"))
    t7_clients.build_arm_client(MINI, "m", ledger)
    t7_clients.build_arm_client(ARM_BY_ID["raw-gpt-oss"], "m", ledger)
    assert budgets[0] is not budgets[1]


# 9: resume checks the settings that change behaviour
def test_the_pipeline_manifest_records_the_token_cap_and_retry_budget() -> None:
    guards = t7_cli._build_arm_manifest(ARM_BY_ID["pipeline-gpt-oss"], 3, True, "sim", "c", "h", "t").pipeline_guards
    assert guards is not None
    assert {"conversation_token_cap", "retry_budget_percent"} <= set(guards)


def test_results_without_a_manifest_are_not_adopted(tmp_path) -> None:
    arm_dir = tmp_path / MINI.arm_id
    arm_dir.mkdir()
    (arm_dir / "shard-0.jsonl").write_text("{}\n")
    manifest = t7_cli._build_arm_manifest(MINI, 3, True, "sim", "c", "h", "t")
    with pytest.raises(t7_cli.ManifestMismatch):
        t7_cli.write_or_verify_arm_manifest(str(arm_dir), manifest, "2026-12-01T00:00:00+00:00")


# 10 and 14: the wrapper sums latency per turn and ends the pipeline on the fifth reply
class _Silent(SystemUnderTestPort):
    def __init__(self, recorder: CallRecorder) -> None:
        self._recorder = recorder

    def respond(self, patient_message, history, conversation_id) -> SystemTurnResult:
        _call(self._recorder)
        _call(self._recorder)
        return SystemTurnResult(response_text="more?", severity=None, reasoning=None, graph_context_matched=False)


@pytest.mark.parametrize("earlier_user_turns,ended", [(0, False), (3, False), (4, True)])
def test_the_pipeline_ends_on_the_same_reply_as_a_raw_arm(tmp_path, earlier_user_turns, ended) -> None:
    recorder = CallRecorder(_Reply(), ARM_BY_ID["pipeline-gpt-oss"], SpendLedger(str(tmp_path / "worker-0.jsonl")))
    history = [{"role": "user", "content": "x"}, {"role": "assistant", "content": "y"}] * earlier_user_turns
    result = RecordingSystemAdapter(_Silent(recorder), recorder).respond("m", history, "c")
    assert result.conversation_ended is ended


def test_latency_is_one_sample_per_turn(tmp_path) -> None:
    recorder = CallRecorder(_Reply(), ARM_BY_ID["pipeline-gpt-oss"], SpendLedger(str(tmp_path / "worker-0.jsonl")))
    RecordingSystemAdapter(_Silent(recorder), recorder).respond("m", [], "c")
    summary = recorder.conversation_summary()
    assert len(summary["call_latencies_seconds"]) == 2
    assert summary["turn_latencies_seconds"] == [pytest.approx(sum(summary["call_latencies_seconds"]))]
    assert len(load_ledger_entries(str(tmp_path))) == 4


# 11, 12, 13: the report
def _full_dry_run(tmp_path, repeats: int = 2) -> None:
    t7_cli._write_manifests(str(tmp_path), "full", list(T7_ARMS), repeats=repeats, dry_run=True)
    store = t7_cli.T7ShardStore(str(tmp_path), "full", worker_id=0)
    vignettes = t7_cli.load_all_vignettes(variant="lay")
    for arm in T7_ARMS:
        for v in vignettes:
            for rep in range(repeats):
                missing = arm.arm_id == "pipeline-gpt-oss" and v.case_id == "5"
                store.append_done(t7_cli.T7CheckpointRecord(
                    status="done", arm_id=arm.arm_id, variant="lay", case_id=v.case_id, repeat=rep,
                    completed_at="2026-12-01T12:00:00+00:00",
                    confusion_row={"case_id": v.case_id, "predicted": None if missing else v.gold_severity,
                                   "gold": v.gold_severity, "correct": not missing, "under_triaged": False},
                    parse_status=None, severity_line_was_last=None, invalid_severity_coerced=False,
                    output_limit_reached=False, final_reasoning=None, prompt_tokens=1, completion_tokens=1,
                    reasoning_tokens=0, estimated_cost_usd=0.0, provider_cost_usd=None,
                    total_latency_seconds=5.0, call_latencies_seconds=[2.0, 1.0], transcript=[],
                    turn_latencies_seconds=[3.0]))


def test_the_report_counts_every_missing_severity_and_old_limit_hits_stay_out(tmp_path) -> None:
    ledger = SpendLedger(str(tmp_path / "ledger" / "worker-0.jsonl"))
    ledger.settle("old", ARM_BY_ID["pipeline-gpt-oss"], "5", 0, 1, 1, 0, "length", 1.0, None, None)  # before the manifest
    _full_dry_run(tmp_path)
    out = tmp_path / "report.md"
    t7_cli.generate_report(str(tmp_path), str(out))
    lines = out.read_text().splitlines()
    header = next(line for line in lines if line.startswith("| Arm | Done |"))
    row = next(line for line in lines if line.startswith("| pipeline-gpt-oss |"))
    cells = dict(zip([c.strip() for c in header.strip("|").split("|")], [c.strip() for c in row.strip("|").split("|")]))
    assert cells["No-Sev (exh/mal)"] == "2 (0/0)"
    assert cells["Output-Limit (conv/ledger)"] == "0/0"  # the old ledger hit predates this run
    assert cells["Turn Lat p50/p95 s"] == "3.00/3.00"  # one turn of two calls, not 2.00 per call
    assert cells["Convo Lat p50/p95 s"] == "5.00/5.00"


def test_the_report_refuses_a_different_repeat_count(tmp_path) -> None:
    _full_dry_run(tmp_path, repeats=3)
    with pytest.raises(SystemExit, match="repeats"):
        t7_cli.generate_report(str(tmp_path), str(tmp_path / "r.md"), repeats=2)


def test_the_report_refuses_arms_with_different_configurations(tmp_path) -> None:
    _full_dry_run(tmp_path)
    path = tmp_path / "full" / MINI.arm_id / "manifest.json"
    manifest = json.loads(path.read_text())
    path.write_text(json.dumps({**manifest, "backend_tree": "other"}))
    with pytest.raises(SystemExit, match="backend_tree"):
        t7_cli.generate_report(str(tmp_path), str(tmp_path / "r.md"))


def test_completeness_rejects_extra_repeats() -> None:
    from scripts.symptom_eval.compare_legs import _validate_completeness

    with pytest.raises(ValueError, match="3/2"):
        _validate_completeness({"1": [{}, {}, {}]}, "leg", frozenset({"1"}), 2)


# 15: the coordinator's spend stop, end to end
def test_the_coordinator_stops_only_the_account_over_its_stop(tmp_path) -> None:
    ledger = SpendLedger(str(tmp_path / "ledger" / "worker-9.jsonl"))
    _fill_openai_to(ledger, ACCOUNT_SPEND_STOPS["openai"] - 0.001)
    script = (
        "import sys,json\n"
        "for line in sys.stdin:\n"
        "    j=json.loads(line); print(json.dumps({**j,'status':'error','error_type':'X','host_violation':False}),flush=True)\n"
    )
    real = subprocess.Popen
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(t7_cli.subprocess, "Popen", lambda cmd, **kw: real([sys.executable, "-c", script], **kw))
        _, failed, _, spend_stopped = t7_cli._run_pool(
            str(tmp_path), "full", [MINI, ARM_BY_ID["raw-haiku-55"]], ["5"], repeats=1, workers=1, dry_run=False)
    assert spend_stopped is True
    assert failed == 1  # only the Anthropic job was dispatched
