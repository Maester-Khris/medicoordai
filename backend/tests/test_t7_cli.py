import os
from pathlib import Path

import pytest

from scripts.symptom_eval.invariant_cli import RESULTS_DIR
from scripts.symptom_eval.t7_arms import T7_ARMS
from scripts.symptom_eval.t7_cli import (
    evaluate_pilot_gates,
    main,
    project_repeats,
)


def test_dry_run_refuses_results_dir() -> None:
    bad_dir = os.path.join(RESULTS_DIR, "should-fail")
    with pytest.raises(SystemExit, match="dry-run"):
        main(["pilot", "--run-dir", bad_dir, "--dry-run"])


def test_dry_run_pilot_full_and_report_end_to_end(tmp_path, capsys) -> None:
    run_dir = str(tmp_path / "t7-run")
    report_path = str(tmp_path / "report.md")

    # 1. Pilot dry-run with 2 workers
    main(["pilot", "--run-dir", run_dir, "--workers", "2", "--dry-run"])
    pilot_out = capsys.readouterr().out
    assert "done=21 failed=0 of=21" in pilot_out
    assert os.path.exists(os.path.join(run_dir, "pilot", "locked-hosts.json"))

    # 2. Full dry-run with 2 repeats and 2 workers
    main(["run", "--run-dir", run_dir, "--repeats", "2", "--workers", "2", "--dry-run"])
    full_out = capsys.readouterr().out
    assert f"done={27 * 2 * 7} failed=0 of={27 * 2 * 7}" in full_out

    # 3. Resume dry-run skips all completed keys (zero duplicate entries)
    main(["run", "--run-dir", run_dir, "--repeats", "2", "--workers", "2", "--dry-run"])
    resume_out = capsys.readouterr().out
    assert f"done={27 * 2 * 7} failed=0 of={27 * 2 * 7}" in resume_out

    # 4. Report generation
    main(["report", "--run-dir", run_dir, "--out", report_path, "--repeats", "2"])
    text = Path(report_path).read_text(encoding="utf-8")
    assert "DRY RUN" in text
    assert "99.17%" in text
    assert "95%" in text
    assert "approximate" in text.lower()
    assert "pipeline-gpt-oss" in text
    assert "raw-gpt-oss" in text
    assert "Facility claims" in text or "facility claims" in text.lower()
    assert "output_limit_reached" in text or "Output-limit" in text


def test_incomplete_run_emits_no_verdict_and_lists_missing(tmp_path) -> None:
    run_dir = str(tmp_path / "t7-incomplete")
    report_path = str(tmp_path / "incomplete.md")

    # Pilot only, then delete one shard or create partial full dir
    main(["pilot", "--run-dir", run_dir, "--workers", "1", "--dry-run"])
    os.makedirs(os.path.join(run_dir, "full", "pipeline-gpt-oss"), exist_ok=True)
    main(["report", "--run-dir", run_dir, "--out", report_path, "--repeats", "2"])
    text = Path(report_path).read_text(encoding="utf-8")
    assert "INCOMPLETE" in text
    assert "| Win |" not in text
    assert "| Loss |" not in text
    assert "| Inconclusive |" not in text
    assert "raw-gpt6-luna" in text


def test_pilot_gate_fails_on_output_limit_hit() -> None:
    from scripts.symptom_eval.t7_cli import T7CheckpointRecord

    rec = T7CheckpointRecord(
        status="done",
        arm_id="raw-gpt6-luna",
        variant="lay",
        case_id="5",
        repeat=0,
        completed_at="2026-11-30T12:00:00+00:00",
        confusion_row={"case_id": "5", "predicted": "emergent", "gold": "emergent", "correct": True, "under_triaged": False},
        parse_status="valid",
        severity_line_was_last=True,
        invalid_severity_coerced=False,
        output_limit_reached=True,
        final_reasoning=None,
        prompt_tokens=100,
        completion_tokens=8192,
        reasoning_tokens=7000,
        estimated_cost_usd=0.004,
        provider_cost_usd=None,
        total_latency_seconds=2.0,
        call_latencies_seconds=[2.0],
        transcript=[{"turn_index": 0, "output_limit_reached": True}],
    )
    failures = evaluate_pilot_gates([rec], [])
    assert any("raw-gpt6-luna" in f and "case=5" in f and "turn=0" in f for f in failures)


def test_project_repeats_chooses_3_or_2_or_none() -> None:
    pilot_spend = {"openai": 0.10, "anthropic": 0.05, "openrouter": 0.05}
    # 0.009: the four OpenRouter arms cost 0.05 + 4*0.009*81 = 2.97, inside the $3 stop.
    mean_costs = {arm.arm_id: 0.009 for arm in T7_ARMS}
    rec3, _ = project_repeats(pilot_spend, mean_costs, T7_ARMS, {"openai": 4.50, "anthropic": 2.00, "openrouter": 3.00})
    assert rec3 == 3

    # Make raw-gpt54-mini expensive enough that 3 repeats exceeds $4.50 but 2 repeats fits
    mean_costs["raw-gpt54-mini"] = 0.06  # 0.10 + (0.01 + 0.06)*81 = 5.77 > 4.50; at 54 = 3.88 <= 4.50
    rec2, _ = project_repeats(pilot_spend, mean_costs, T7_ARMS, {"openai": 4.50, "anthropic": 2.00, "openrouter": 3.00})
    assert rec2 == 2

    mean_costs["raw-gpt54-mini"] = 0.20
    rec_none, _ = project_repeats(pilot_spend, mean_costs, T7_ARMS, {"openai": 4.50, "anthropic": 2.00, "openrouter": 3.00})
    assert rec_none is None


@pytest.mark.parametrize("done,failed", [(18, 3), (20, 0)])
def test_incomplete_pilot_exits_with_failure_and_locks_no_hosts(tmp_path, monkeypatch, done, failed) -> None:
    from scripts.symptom_eval import t7_cli

    monkeypatch.setattr(t7_cli, "_run_pool", lambda *a, **k: (done, failed, 21, False))
    args = t7_cli.build_parser().parse_args(["pilot", "--run-dir", str(tmp_path), "--dry-run"])
    with pytest.raises(SystemExit) as stopped:
        t7_cli.pilot_command(args)
    assert stopped.value.code == t7_cli.EXIT_FAILURES
    assert not (tmp_path / "pilot" / t7_cli.LOCKED_HOSTS_FILE).exists()


def test_reset_arm_keeps_spend_and_clears_the_violation_and_host_lock(tmp_path) -> None:
    from scripts.symptom_eval import t7_cli
    from scripts.symptom_eval.t7_clients import SpendLedger, compute_account_spend

    arm = next(a for a in T7_ARMS if a.arm_id == "raw-deepseek-flash")
    SpendLedger(str(tmp_path / "ledger" / "worker-0.jsonl")).reserve("c1", arm, "5", 0, 1000)
    before = compute_account_spend(str(tmp_path / "ledger"))
    store = t7_cli.T7ShardStore(str(tmp_path), "pilot", worker_id=0)
    store.write_host_violation(arm.arm_id, "wrong host")
    (tmp_path / "pilot" / t7_cli.LOCKED_HOSTS_FILE).write_text("{}")

    t7_cli.main(["reset-arm", "--run-dir", str(tmp_path), "--phase", "pilot", "--arm", arm.arm_id])

    assert store.host_violation_reason(arm.arm_id) is None
    assert not (tmp_path / "pilot" / t7_cli.LOCKED_HOSTS_FILE).exists()
    assert (tmp_path / "rejected" / "pilot" / f"{arm.arm_id}-1").is_dir()
    assert compute_account_spend(str(tmp_path / "ledger")) == before
    assert before["openrouter"] > 0


def test_a_dead_worker_is_recorded_as_a_failed_conversation(tmp_path, monkeypatch) -> None:
    import subprocess
    import sys

    from scripts.symptom_eval import t7_cli

    real_popen = subprocess.Popen

    def dying_popen(cmd, **kwargs):  # reads one job, then exits without answering
        return real_popen([sys.executable, "-c", "import sys; sys.stdin.readline()"], **kwargs)

    monkeypatch.setattr(t7_cli.subprocess, "Popen", dying_popen)
    done, failed, total, _ = t7_cli._run_pool(
        str(tmp_path), "full", [T7_ARMS[0]], ["5"], repeats=1, workers=1, dry_run=True
    )
    assert (done, failed, total) == (0, 1, 1)
    shard = tmp_path / "full" / T7_ARMS[0].arm_id / "shard-0.jsonl"
    assert "WorkerExited" in shard.read_text()


def test_the_pilot_gate_ignores_calls_from_a_reset_attempt(tmp_path) -> None:
    from scripts.symptom_eval import t7_cli

    store = t7_cli.T7ShardStore(str(tmp_path), "pilot")
    arm_dir = tmp_path / "pilot" / "raw-gpt6-luna"
    arm_dir.mkdir(parents=True)
    manifest = {"started_at": "2026-12-01T12:00:00+00:00"}
    original = t7_cli.read_arm_manifest
    t7_cli.read_arm_manifest = lambda path: manifest if path == str(arm_dir) else None
    try:
        old = {"arm_id": "raw-gpt6-luna", "recorded_at": "2026-12-01T11:00:00+00:00"}
        new = {"arm_id": "raw-gpt6-luna", "recorded_at": "2026-12-01T12:05:00+00:00"}
        assert t7_cli.current_attempt_entries(store, [old, new]) == [new]
    finally:
        t7_cli.read_arm_manifest = original
