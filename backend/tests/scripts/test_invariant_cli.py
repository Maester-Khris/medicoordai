"""The invariant check command: manifest, shard processes, spend stop and the dry run. No provider calls."""
import asyncio
import json
import os
import sqlite3
import subprocess
import sys
from types import SimpleNamespace

import pytest
from openai.resources.chat.completions import AsyncCompletions

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from llm.base import LLMMessage
from llm.openai_client import OpenAIClient
from llm.prompts import build_system_prompt
from scripts.symptom_eval import invariant_cli as cli
from scripts.symptom_eval.mutants import generate, to_jsonl
from scripts.symptom_eval.replay import ReplayStore
from scripts.symptom_eval.run_manifest import ManifestMismatch, sha256_text
from services.llm_agent import (
    CLASSIFY_TEMPERATURE,
    RESPONSE_TEMPERATURE,
    triage_context_window,
    triage_max_followups,
    triage_min_turns,
)


@pytest.fixture(autouse=True)
def _replay_modes(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in {
        "FOLLOWUP_STYLE": "legacy", "SLOT_BUTTONS_ENABLED": "false", "SITUATION_SUMMARY_ENABLED": "false",
        "RED_FLAG_FLOOR_MODE": "shadow", "EMERGENCY_MISMATCH_MODE": "shadow", "GROUNDEDNESS_GUARD_MODE": "enforce",
    }.items():
        monkeypatch.setenv(name, value)


def _row(case_id: str, repeat: int) -> dict:
    return {"case_id": case_id, "repeat": repeat, "provider": "off", "confusion_row": {"predicted": "urgent"},
            "transcript": [{"patient_message": "I feel odd.", "system_response": "Since when?"},
                           {"patient_message": "Since lunch.", "system_response": "reply"}]}


@pytest.fixture()
def files(tmp_path) -> dict[str, str]:
    paths = {name: str(tmp_path / name) for name in ("lay.jsonl", "original.jsonl", "mutants.jsonl", "skips.txt", "run")}
    manifest = {
        "system_prompt_sha256": sha256_text(build_system_prompt(triage_max_followups(), "legacy", False)),
        "red_flag_list_sha256": "old", "harness_git_commit": "abc1234", "system_model": "m",
        "system_min_turns": triage_min_turns(), "system_context_window": triage_context_window(),
        "system_temperature": CLASSIFY_TEMPERATURE, "system_response_temperature": RESPONSE_TEMPERATURE,
    }
    for name, variant in (("lay.jsonl", "lay"), ("original.jsonl", "original")):
        with open(paths[name], "w") as f:
            f.writelines(json.dumps(_row(c, r)) + "\n" for c in ("5", "6") for r in range(3))
        with open(paths[name] + ".manifest.json", "w") as f:
            json.dump({**manifest, "variant": variant}, f)
    with open(paths["skips.txt"], "w") as f:
        f.write("6 * choking | made up for the test\n")
    with open(paths["mutants.jsonl"], "w") as f:
        bases = [(c, ["I feel odd.", "Since lunch."]) for c in ("5", "6")]
        f.write(to_jsonl(generate(bases, {("6", s, "choking"): "made up for the test" for s in ("listed", "everyday")})))
    return paths


def _run(files: dict, *extra: str) -> None:
    cli.main(["run", "--base", files["lay.jsonl"], "--mutants", files["mutants.jsonl"], "--run-dir", files["run"],
              "--skips", files["skips.txt"], "--workers", "1", "--dry-run", *extra])


def _calls_db(folder, rows: list[tuple], hosts: list[str | None]) -> str:
    """The gateway's call log, and one saved response per call. `hosts` holds the host each saved response
    names; None writes no file."""
    path = str(folder / "db.sqlite")
    (folder / "call_logs").mkdir()
    with sqlite3.connect(path) as db:
        db.execute("create table call_logs (timestamp, provider, model, tokens_in, tokens_out, "
                   "tokens_compressed, cache_source, status, artifact_relpath)")
        for number, (row, host) in enumerate(zip(rows, hosts)):
            name = f"{number}.json"
            if host is not None:
                (folder / "call_logs" / name).write_text(json.dumps({"responseBody": {"provider": host}}))
            db.execute("insert into call_logs values (?,?,?,?,?,?,?,?,?)", (*row, name))
    return path


ROUTER, MODEL = "openrouter", "openai/gpt-oss-120b"


def _call(timestamp: str = "2026-11-29T10:00:01.000Z", status: int = 200, tokens: tuple = (1, 1),
          provider: str = ROUTER, model: str = MODEL) -> tuple:
    return (timestamp, provider, model, *tokens, None, "upstream", status)


def test_gateway_usage_prices_only_this_models_calls_since_the_start(tmp_path) -> None:
    path = _calls_db(tmp_path, [
        _call(tokens=(1_000_000, 1_000_000)),
        _call("2026-11-29T09:00:00.000Z", tokens=(1_000_000, 0)),
        _call(model="other", tokens=(1_000_000, 0)),
        _call(provider="groq", tokens=(1_000_000, 0)),
    ], ["DeepInfra", "CoreWeave", "CoreWeave", "CoreWeave"])
    usage = cli.gateway_usage(path, "2026-11-29T10:00:00.123456+00:00")
    assert (round(usage.usd, 6), usage.calls, usage.cache_sources, usage.tokens_compressed, usage.hosts) == (
        0.207, 1, {"upstream"}, 0, {"DeepInfra"})


def test_the_host_of_every_successful_call_comes_from_the_gateways_saved_response(tmp_path) -> None:
    path = _calls_db(tmp_path, [_call(), _call(), _call(status=502)], ["CoreWeave", None, None])
    usage = cli.gateway_usage(path, "2026-11-29T10:00:00")
    assert usage.hosts == {"CoreWeave", "unnamed"}  # a failed call answered nothing, so names no host


def test_the_spend_stop_triggers_at_the_ceiling_on_a_cached_answer_or_another_host() -> None:
    good = ({"upstream"}, {"DeepInfra"})
    assert "ceiling" in cli.spend_stop(1.0, *good)
    assert cli.spend_stop(0.99, *good) is None
    assert cli.spend_stop(0.0, set(), set()) is None
    assert "semantic" in cli.spend_stop(0.0, {"upstream", "semantic"}, {"DeepInfra"})
    assert "CoreWeave" in cli.spend_stop(0.0, {"upstream"}, {"DeepInfra", "CoreWeave"})
    assert "unnamed" in cli.spend_stop(0.0, {"upstream"}, {"unnamed"})


def test_a_wrong_guard_mode_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    assert cli.required_mode_problems() == []
    monkeypatch.setenv("RED_FLAG_FLOOR_MODE", "enforce")
    assert any("RED_FLAG_FLOOR_MODE" in p for p in cli.required_mode_problems())


def test_a_live_run_aimed_elsewhere_is_refused_because_the_spend_stop_would_not_see_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("EVAL_SYSTEM_PROVIDER", raising=False)
    assert cli.live_target_problems()
    monkeypatch.setenv("EVAL_SYSTEM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:20128/v1")
    monkeypatch.setenv("OPENAI_MODEL", "openrouter/openai/gpt-oss-120b")
    assert cli.live_target_problems() == []


def test_a_dry_run_replays_everything_once_and_reports_it_as_a_dry_run(files, tmp_path, capfd) -> None:
    _run(files)
    records = ReplayStore(files["run"]).records
    # 2 bases x (2 controls + 16 clause pairs + 2 distractors), less the 2 skipped pairs
    assert len(records) == 38 and all(r["status"] == "done" for r in records.values())
    shard = os.path.join(files["run"], "shard-0.jsonl")
    with open(shard) as f:
        before = f.read()
    _run(files)
    with open(shard) as f:
        assert f.read() == before
    assert "DRY RUN done=38 error=0 of=38" in capfd.readouterr().out

    out = str(tmp_path / "report.md")
    cli.main(["report", "--run-dir", files["run"], "--mutants", files["mutants.jsonl"],
              "--original", files["original.jsonl"], "--lay", files["lay.jsonl"], "--out", out])
    with open(out) as f:
        report = f.read()
    for expected in ("DRY RUN", "Replays done: 38 of 38", "monotonicity, listed clauses",
                     "monotonicity, everyday clauses", "Check 5", "Check 4", "Limits",
                     "6:listed:choking: hand: made up for the test", "upstream host DeepInfra, pinned, no fallback"):
        assert expected in report


def test_one_case_can_be_run_alone(files) -> None:
    _run(files, "--cases", "6")
    assert {r["case_id"] for r in ReplayStore(files["run"]).records.values()} == {"6"}


def test_a_dry_run_never_writes_under_the_results_folder(files) -> None:
    files["run"] = os.path.join(cli.RESULTS_DIR, "invariants-dry")
    with pytest.raises(SystemExit, match="dry-run"):
        _run(files)
    assert not os.path.exists(files["run"])


def test_a_deleted_manifest_beside_shard_files_stops_the_resume(files) -> None:
    _run(files)
    os.remove(os.path.join(files["run"], "replay.manifest.json"))
    with pytest.raises(SystemExit, match="manifest"):
        _run(files)


def test_a_changed_configuration_stops_the_resume(files) -> None:
    _run(files)
    with open(files["skips.txt"], "a") as f:
        f.write("# a new comment changes the file\n")
    with pytest.raises(ManifestMismatch, match="skip_list_sha256"):
        _run(files)


def test_a_mutant_file_that_the_skip_list_no_longer_produces_is_refused(files) -> None:
    with open(files["skips.txt"], "a") as f:
        f.write("5 listed seizure | added after generate\n")
    with pytest.raises(SystemExit, match="generate"):
        _run(files)


def test_more_than_six_workers_is_refused(files) -> None:
    with pytest.raises(SystemExit, match="workers"):
        _run(files, "--workers", "7")


def test_a_base_run_made_with_another_prompt_is_refused(files) -> None:
    with open(files["lay.jsonl"] + ".manifest.json", "w") as f:
        json.dump({"system_prompt_sha256": "other"}, f)
    with pytest.raises(SystemExit, match="prompt"):
        _run(files)


def test_the_audit_sheet_has_the_conversation_the_sentence_and_the_questions_but_no_results(files, tmp_path) -> None:
    out = str(tmp_path / "audit.md")
    bases = [(str(n), ["I feel odd.", "Since lunch."]) for n in range(100, 109)]
    with open(files["lay.jsonl"], "w") as f:
        f.writelines(json.dumps(_row(case_id, 0)) + "\n" for case_id, _ in bases)
    with open(files["mutants.jsonl"], "w") as f:
        f.write(to_jsonl(generate(bases, {})))
    cli.main(["audit-sheet", "--base", files["lay.jsonl"], "--mutants", files["mutants.jsonl"], "--out", out])
    with open(out) as f:
        sheet = f.read()
    assert sheet.count("## Mutant ") == 20 and sheet.count("4. Is there no reasonable way") == 6
    assert "Since lunch." in sheet and "Added sentence:" in sheet and "urgent" not in sheet


def _report(files: dict, out: str) -> str:
    cli.main(["report", "--run-dir", files["run"], "--mutants", files["mutants.jsonl"],
              "--original", files["original.jsonl"], "--lay", files["lay.jsonl"], "--out", out])
    with open(out) as f:
        return f.read()


def test_an_answer_from_another_host_marks_the_run_and_the_report_is_refused(files, tmp_path) -> None:
    _run(files)
    cli.record_violation(files["run"], {"upstream"}, {"CoreWeave"})
    with pytest.raises(SystemExit, match="CoreWeave"):
        _report(files, str(tmp_path / "bad.md"))


def test_a_cached_answer_marks_the_run_and_the_report_is_refused(files, tmp_path) -> None:
    _run(files)
    cli.record_violation(files["run"], {"upstream"}, {"DeepInfra"})
    assert "Replays done" in _report(files, str(tmp_path / "ok.md"))
    cli.record_violation(files["run"], {"upstream", "semantic"}, {"DeepInfra"})
    with pytest.raises(SystemExit, match="semantic"):
        _report(files, str(tmp_path / "bad.md"))
    assert not (tmp_path / "bad.md").exists()


def test_failed_attempts_show_in_the_report_even_after_a_rerun_filled_them(files, tmp_path) -> None:
    _run(files)
    shard = os.path.join(files["run"], "shard-0.jsonl")
    with open(shard) as f:
        first = json.loads(f.readline())
    with open(shard, "a") as f:
        f.write(json.dumps({**first, "status": "error", "error": "JSONDecodeError"}) + "\n")
    report = _report(files, str(tmp_path / "r.md"))
    assert "Failed attempts" in report and "JSONDecodeError 1" in report and "Replays done: 38 of 38" in report


@pytest.mark.parametrize("name", [
    "system_min_turns", "system_context_window", "system_temperature", "system_response_temperature",
])
def test_a_base_run_made_with_other_settings_is_refused(files, name: str) -> None:
    path = files["lay.jsonl"] + ".manifest.json"
    with open(path) as f:
        manifest = json.load(f)
    with open(path, "w") as f:
        json.dump({**manifest, name: 99}, f)
    with pytest.raises(SystemExit, match=name):
        _run(files)


def test_uncommitted_code_is_found_in_the_paths_that_run_and_nowhere_else(tmp_path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for name in ("backend/services/changed.py", "backend/scripts/other_script.py", "notes.md"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("x")
    found = cli.uncommitted_code(str(tmp_path))
    assert len(found) == 1 and "services" in found[0]


def test_a_live_run_on_uncommitted_code_is_refused_before_anything_starts(
    files, monkeypatch: pytest.MonkeyPatch,
) -> None:
    def no_process(*args: object, **kwargs: object) -> None:
        raise AssertionError("a process was started")

    monkeypatch.setattr(cli, "uncommitted_code", lambda *a: ["?? backend/services/x.py"])
    monkeypatch.setattr(cli, "live_target_problems", list)
    monkeypatch.setattr(cli.subprocess, "Popen", no_process)
    with pytest.raises(SystemExit, match="uncommitted"):
        cli.main(["run", "--base", files["lay.jsonl"], "--mutants", files["mutants.jsonl"], "--run-dir",
                  files["run"], "--skips", files["skips.txt"], "--workers", "1"])
    assert not os.path.exists(files["run"])


def _answer() -> SimpleNamespace:
    """As OmniRoute returns it: no host field (its response sanitiser drops it)."""
    message = SimpleNamespace(content="hello", tool_calls=None)
    return SimpleNamespace(usage=None, choices=[SimpleNamespace(message=message, finish_reason="stop")])


def _pinned_client(monkeypatch: pytest.MonkeyPatch, sent: list[dict]) -> OpenAIClient:
    async def create(self: object, **request: object) -> SimpleNamespace:
        sent.append(request)
        return _answer()

    monkeypatch.setattr(AsyncCompletions, "create", create)
    monkeypatch.setattr(OpenAIClient, "__init__", OpenAIClient.__init__)  # restored after the test
    monkeypatch.setenv("OPENAI_API_KEY", "not-a-key")
    monkeypatch.setenv("OPENAI_MODEL", "m")
    cli.pin_openai_client("DeepInfra")
    return OpenAIClient()


def test_every_call_asks_for_the_pinned_host_with_no_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[dict] = []
    client = _pinned_client(monkeypatch, sent)
    reply = asyncio.run(client.chat([LLMMessage(role="user", content="x")]))
    assert reply.content == "hello"
    assert sent[0]["extra_body"] == {"provider": {"order": ["DeepInfra"], "allow_fallbacks": False}}


def test_a_live_worker_pins_the_host_before_it_builds_the_system(files, monkeypatch: pytest.MonkeyPatch) -> None:
    order: list[str] = []
    monkeypatch.setattr(cli, "pin_openai_client", lambda host: order.append(f"pin {host}"))
    monkeypatch.setattr(cli, "LiveLLMAgentAdapter", lambda *a: order.append("system"))
    monkeypatch.setattr(cli, "gateway_usage", lambda *a: cli.GatewayUsage(0.0, 0, set(), 0, set()))
    monkeypatch.setattr(cli, "run_base", lambda *a: 0)
    os.makedirs(files["run"])
    with open(os.path.join(files["run"], "replay.manifest.json"), "w") as f:
        json.dump({"started_at": "2026-11-29T00:00:00"}, f)
    cli.main(["shard", "--base", files["lay.jsonl"], "--mutants", files["mutants.jsonl"], "--run-dir",
              files["run"], "--index", "0", "--of", "1"])
    assert order == ["pin DeepInfra", "system"]
