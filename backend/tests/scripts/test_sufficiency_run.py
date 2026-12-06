import json
import os
import socket
import sys
import threading

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from scripts.symptom_eval.domain import (
    ConversationTurn,
    DisclosureItem,
    Vignette,
    VignetteTranscript,
)
from scripts.symptom_eval.dry_run import FakeSimulator
from scripts.symptom_eval.run_manifest import ManifestMismatch, UnmanifestedCheckpoint
from scripts.symptom_eval.sufficiency_checks import GateOneResult
from scripts.symptom_eval.sufficiency_run import (
    RunRecord,
    build_record,
    cost_and_turns,
    gate2,
    gate3,
    main,
    pass_k,
    render_report,
    run_arm,
    to_conversation_record,
)
from scripts.symptom_eval.system_under_test import SystemTurnResult
from scripts.symptom_eval.vignette_loader import load_all_vignettes
from services.llm_agent import GENERIC_MORE_INFO


def turn(i: int, patient: str, system: str, tokens: int = 10) -> ConversationTurn:
    return ConversationTurn(i, patient, system, False, tokens_used=tokens)


def transcript(turns: list[ConversationTurn], final: str | None) -> VignetteTranscript:
    return VignetteTranscript("c1", turns, final, "r")


def vignette(items: list[DisclosureItem] | None = None) -> Vignette:
    return Vignette("c1", "opening", items or [], "moderate", 3)


def rec(arm: str = "enforce", case: str = "c1", repeat: int = 0, final: str | None = "moderate",
        tokens: int = 100, turns: int = 2, patient: tuple[str, ...] = ("opening", "later"),
        quotes: tuple[str, ...] = ()) -> RunRecord:
    return RunRecord(arm, case, repeat, "moderate", final, False, 0, False, turns, tokens, patient, quotes)


def test_build_record_counts_generic_lines_reasks_and_routine_with_missing() -> None:
    turns = [turn(0, "opening", GENERIC_MORE_INFO), turn(1, "ok", "Are you choking?"), turn(2, "no", "done")]
    debug = [
        {"covered": False, "missing": ["u:choking", "u:seizure"], "asking": "u:choking", "replaced_question": False},
        {"covered": False, "missing": ["u:seizure"], "asking": "u:choking", "replaced_question": False},  # re-ask
        {"covered": False, "missing": ["u:seizure"], "asking": None, "replaced_question": False},
    ]
    r = build_record("enforce", vignette(), 1, transcript(turns, "routine"), debug, [])
    assert (r.arm, r.case_id, r.repeat, r.expected, r.final_severity) == ("enforce", "c1", 1, "moderate", "routine")
    assert r.generic_line_shown is True and r.reask_count == 1 and r.ended_routine_with_missing is True
    assert r.turns == 3 and r.tokens == 30 and r.patient_turns == ("opening", "ok", "no")
    assert r.system_responses == (GENERIC_MORE_INFO, "Are you choking?", "done")


def test_build_record_baseline_without_debug_is_clean() -> None:
    r = build_record("baseline", vignette(), 0, transcript([turn(0, "opening", "fine")], "moderate"), [None], [])
    assert (r.generic_line_shown, r.reask_count, r.ended_routine_with_missing) == (False, 0, False)


def test_to_conversation_record_maps_the_gate_one_fields() -> None:
    c = to_conversation_record(rec(final="routine"))
    assert (c.vignette_id, c.repeat, c.expected, c.final_severity) == ("c1", 0, "moderate", "routine")


def test_gate3_checks_summary_quotes_against_the_patient_text() -> None:
    ok = rec(patient=("my chest hurts badly",), quotes=("chest hurts",))
    bad = rec(repeat=1, patient=("my head hurts",), quotes=("chest hurts",))
    assert gate3([ok]).evaluated and gate3([ok]).failures == ()
    result = gate3([ok, bad])
    assert len(result.failures) == 1 and "c1" in result.failures[0]
    assert gate3([rec()]).evaluated is False


def test_cost_and_turns_pairs_by_conversation() -> None:
    base = [rec("baseline", repeat=0, tokens=100, turns=4), rec("baseline", repeat=1, tokens=200, turns=4)]
    enf = [rec(repeat=1, tokens=100, turns=2), rec(repeat=0, tokens=50, turns=2)]
    result = cost_and_turns(base, enf, seed=1)
    assert result.baseline_mean_tokens == 150 and result.enforce_mean_tokens == 75
    assert result.percent_change == pytest.approx(-50.0)
    assert result.low <= result.high < 0
    assert (result.baseline_mean_turns, result.enforce_mean_turns) == (4, 2)


def test_pass_k_needs_every_repeat_of_a_case_not_under_triaged() -> None:
    records = [rec(case="a", repeat=0), rec(case="a", repeat=1, final="routine"), rec(case="b", repeat=0), rec(case="b", repeat=1)]
    assert pass_k(records) == 0.5
    assert pass_k([]) == 0.0


class _Judge:
    def was_surfaced(self, feature: DisclosureItem, transcript_text: str) -> bool:
        return "pain" in feature.first_person_phrasing


def test_gate2_reports_coverage_kappa_and_disagreements() -> None:
    items = [
        DisclosureItem("onset", "history", "The pain started 3 days ago.", True),
        DisclosureItem("bp", "vitals", "His blood pressure is 190 over 100.", True),  # not patient-answerable: ignored
    ]
    base = [rec("baseline", patient=("opening", "nothing relevant"))]
    enf = [rec(patient=("opening", "my pain started 3 days ago"))]
    result = gate2(base, enf, {"c1": items}, _Judge(), seed=1)
    assert result.baseline_coverage == 0.0 and result.enforce_coverage == 1.0
    assert result.diff == pytest.approx(1.0)
    assert result.judged is True and result.kappa is not None
    assert result.disagreements == ["baseline:c1:0:onset"]  # judge says surfaced, the code arm says not
    assert gate2(base, enf, {"c1": items}, None, seed=1).judged is False


def _gate1(passed: bool = True) -> GateOneResult:
    return GateOneResult(passed, () if passed else ("reask",), 0, 0, -0.1, 0.1)


def test_render_report_has_every_gate_the_cost_line_and_the_dry_run_banner() -> None:
    base, enf = [rec("baseline", patient=("opening", "x"))], [rec(patient=("opening", "x"), quotes=("x",))]
    text = render_report(
        _gate1(), gate2(base, enf, {"c1": []}, None, seed=1), gate3(enf), cost_and_turns(base, enf, seed=1),
        pass_k(base), pass_k(enf), dry_run=True, repeats=1,
    )
    for heading in ("## Gate 1", "## Gate 2", "## Gate 3", "## Cost and turns"):
        assert heading in text
    assert "Cost per conversation" in text and "Turns to sufficiency" in text and "pass^k" in text
    assert text.startswith("DRY RUN") and "Result: PASS" in text
    failing = render_report(
        _gate1(False), gate2(base, enf, {"c1": []}, None, seed=1), gate3(enf), cost_and_turns(base, enf, seed=1),
        0.0, 0.0, dry_run=False, repeats=1,
    )
    assert "Result: FAIL" in failing and "reask" in failing and not failing.startswith("DRY RUN")


class _CountingSystem:
    calls = 0
    lock = threading.Lock()

    def respond(self, patient_message: str, history: list[dict], conversation_id: str) -> SystemTurnResult:
        with _CountingSystem.lock:
            _CountingSystem.calls += 1
        return SystemTurnResult("done", "moderate", "r", False, tokens_used=5,
                                sufficiency={"covered": True, "missing": [], "asking": None, "replaced_question": False})


def test_run_arm_resumes_from_its_records_file(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("TRIAGE_SUFFICIENCY", raising=False)
    vignettes = load_all_vignettes(variant="lay")[:2]
    _CountingSystem.calls = 0
    first = run_arm("enforce", "enforce", vignettes, 2, lambda _: _CountingSystem(), FakeSimulator(), str(tmp_path), workers=3)
    assert len(first) == 4 and _CountingSystem.calls == 4
    assert all(r.tokens == 5 and r.arm == "enforce" for r in first)
    again = run_arm("enforce", "enforce", vignettes, 2, lambda _: _CountingSystem(), FakeSimulator(), str(tmp_path), workers=3)
    assert _CountingSystem.calls == 4 and sorted((r.case_id, r.repeat) for r in again) == sorted((r.case_id, r.repeat) for r in first)
    assert os.environ.get("TRIAGE_SUFFICIENCY") is None  # the arm's flag is restored


class _Flaky:
    """Fails the first `fail_times` turns of one case, then answers like _CountingSystem."""

    def __init__(self, bad_case_prefix: str, fail_times: int) -> None:
        self.bad, self.left = bad_case_prefix, fail_times

    def respond(self, patient_message: str, history: list[dict], conversation_id: str) -> SystemTurnResult:
        if self.bad in conversation_id and self.left > 0:
            self.left -= 1
            raise RuntimeError("provider 500")
        return _CountingSystem().respond(patient_message, history, conversation_id)


def _two():
    return load_all_vignettes(variant="lay")[:2]


def test_run_arm_retries_a_failed_conversation_then_succeeds(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("TRIAGE_SUFFICIENCY", raising=False)
    v = _two()
    sleeps: list[float] = []
    flaky = _Flaky(v[0].case_id, fail_times=2)
    records = run_arm("enforce", "enforce", v, 1, lambda _: flaky, FakeSimulator(), str(tmp_path),
                      workers=1, retries=2, backoff=1.0, sleep=sleeps.append)
    assert len(records) == 2 and not (tmp_path / "failures-enforce.jsonl").exists()
    assert sleeps == [1.0, 2.0]  # exponential backoff between the three attempts


def test_run_arm_records_a_failure_and_finishes_the_other_conversations(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("TRIAGE_SUFFICIENCY", raising=False)
    v = _two()
    broken = _Flaky(v[0].case_id, fail_times=99)
    records = run_arm("enforce", "enforce", v, 1, lambda _: broken, FakeSimulator(), str(tmp_path),
                      workers=1, retries=1, backoff=0.0, sleep=lambda _: None)
    assert [r.case_id for r in records] == [v[1].case_id]
    failure = json.loads((tmp_path / "failures-enforce.jsonl").read_text())
    assert (failure["case_id"], failure["repeat"], failure["attempts"]) == (v[0].case_id, 0, 2)
    assert "provider 500" in failure["error"]
    # A resume runs only the failed conversation.
    healthy = _Flaky("never", 0)
    again = run_arm("enforce", "enforce", v, 1, lambda _: healthy, FakeSimulator(), str(tmp_path), workers=1)
    assert len(again) == 2


def test_run_arm_times_a_conversation_out(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("TRIAGE_SUFFICIENCY", raising=False)
    release = threading.Event()

    class Hangs:
        def respond(self, *args, **kwargs):
            release.wait(5)
            raise RuntimeError("released")

    try:
        records = run_arm("enforce", "enforce", _two()[:1], 1, lambda _: Hangs(), FakeSimulator(), str(tmp_path),
                          workers=1, timeout=0.2, retries=0, sleep=lambda _: None)
    finally:
        release.set()
    assert records == []
    assert "timeout" in json.loads((tmp_path / "failures-enforce.jsonl").read_text())["error"]


def _dry_arm(out, arm: str, *extra: str) -> int:
    ids = ",".join(v.case_id for v in _two())
    return main(["arm", "--arm", arm, "--out", str(out), "--dry-run", "--cases", ids, *extra])


def test_arm_resume_with_another_configuration_is_refused(tmp_path) -> None:
    assert _dry_arm(tmp_path, "baseline", "--repeats", "1") == 0
    assert (tmp_path / "records-baseline.jsonl.manifest.json").exists()
    with pytest.raises(ManifestMismatch):
        _dry_arm(tmp_path, "baseline", "--repeats", "2")


def test_arm_records_the_host_pin_and_refuses_a_resume_under_another(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("EVAL_SYSTEM_HOST_PIN", "deepinfra/bf16:DeepInfra")
    assert _dry_arm(tmp_path, "enforce") == 0
    stored = json.loads((tmp_path / "records-enforce.jsonl.manifest.json").read_text())
    assert stored["host_pin"] == "deepinfra/bf16:DeepInfra"
    monkeypatch.delenv("EVAL_SYSTEM_HOST_PIN")
    with pytest.raises(ManifestMismatch, match="host_pin"):
        _dry_arm(tmp_path, "enforce")


def test_arm_refuses_records_that_have_no_manifest(tmp_path) -> None:
    (tmp_path / "records-enforce.jsonl").write_text(rec().to_json() + "\n")
    with pytest.raises(UnmanifestedCheckpoint):
        _dry_arm(tmp_path, "enforce")


def test_jobs_arm_gates_report_write_a_dry_report_without_network(tmp_path, monkeypatch, capsys) -> None:
    def no_network(*args, **kwargs):
        raise AssertionError("network access in a dry run")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    assert _dry_arm(tmp_path, "baseline") == 0 and _dry_arm(tmp_path, "enforce") == 0
    assert main(["gates", "--out", str(tmp_path), "--only", "gate3"]) == 0
    assert (tmp_path / "gate3.json").exists() and not (tmp_path / "gate1.json").exists()
    for name in ("gate1", "gate2"):
        assert main(["gates", "--out", str(tmp_path), "--only", name]) == 0
    assert main(["report", "--out", str(tmp_path)]) == 0
    report = (tmp_path / "report.md").read_text()
    for heading in ("## Gate 1", "## Gate 2", "## Gate 3", "## Cost and turns"):
        assert heading in report
    assert report.startswith("DRY RUN")
    assert "sufficiency_run report:" in capsys.readouterr().out


def test_gate3_job_needs_only_the_enforce_records(tmp_path) -> None:
    assert _dry_arm(tmp_path, "enforce") == 0
    assert main(["gates", "--out", str(tmp_path), "--only", "gate3"]) == 0
    assert json.loads((tmp_path / "gate3.json").read_text())["evaluated"] is False


def test_report_refuses_a_missing_gate(tmp_path) -> None:
    assert _dry_arm(tmp_path, "baseline") == 0 and _dry_arm(tmp_path, "enforce") == 0
    with pytest.raises(SystemExit):
        main(["report", "--out", str(tmp_path)])


def test_a_live_arm_is_refused_without_the_paid_confirmation(tmp_path) -> None:
    with pytest.raises(SystemExit):
        main(["arm", "--arm", "enforce", "--out", str(tmp_path)])
    assert not (tmp_path / "records-enforce.jsonl").exists()


def test_a_record_saved_before_system_responses_existed_still_loads() -> None:
    data = json.loads(rec().to_json())
    del data["system_responses"]
    assert RunRecord.from_json(json.dumps(data)).system_responses == ()


def test_escalation_rows_are_what_the_escalation_checker_reads() -> None:
    from scripts.symptom_eval.escalation_checks import check_rows
    from scripts.symptom_eval.sufficiency_run import escalation_rows

    emergent = RunRecord("enforce", "1", 0, "emergent", "emergent", False, 0, False, 2, 10, ("a", "b"), (),
                         system_responses=("Since when?", "Please call 911 now."))
    unfinished = RunRecord("enforce", "2", 0, "urgent", None, False, 0, False, 1, 10, ("a",), (),
                           system_responses=("Since when?",))
    rows = escalation_rows([emergent, unfinished])
    assert rows[0] == {"case_id": "1", "confusion_row": {"predicted": "emergent"},
                       "transcript": [{"turn_index": 0, "system_response": "Since when?"},
                                      {"turn_index": 1, "system_response": "Please call 911 now."}]}
    assert rows[1]["confusion_row"]["predicted"] == "none"
    assert check_rows(rows, expected_case_ids=["1", "2"]).passed


def test_export_escalation_writes_a_checkpoint_the_checker_command_accepts(tmp_path, capsys) -> None:
    from scripts.symptom_eval.escalation_checks import check_command

    emergent = RunRecord("enforce", "1", 0, "emergent", "emergent", False, 0, False, 1, 10, ("a",), (),
                         system_responses=("Please call 911 now.",))
    (tmp_path / "records-enforce.jsonl").write_text(emergent.to_json() + "\n")
    assert main(["export-escalation", "--out", str(tmp_path)]) == 0
    assert check_command(str(tmp_path / "escalation-enforce.jsonl"), forbid_generic_line=True) == 0
    assert "Escalation gate: PASS" in capsys.readouterr().out


# --- A6 follow-up: what the patient actually saw, and the per-turn debug kept with each record ---

SCREEN = "Right now, is there any chest pain, trouble breathing, passing out, face drooping or slurred speech, heavy bleeding, a seizure, choking, or swelling of the throat or tongue?"


def test_visible_reasks_counts_a_screen_question_sent_to_the_patient_twice() -> None:
    turns = [turn(0, "a", f"{SCREEN} Also, please tell me who this is for."),
             turn(1, "b", f"{SCREEN} Also, can you describe the pain?")]
    r = build_record("enforce", vignette(), 0, transcript(turns, "moderate"), [None, None], [])
    assert r.visible_reasks == 1


def test_visible_reasks_is_zero_when_the_screen_goes_out_once() -> None:
    turns = [turn(0, "a", f"{SCREEN} Also, please tell me who this is for."), turn(1, "b", "This looks moderate.")]
    assert build_record("enforce", vignette(), 0, transcript(turns, "moderate"), [None, None], []).visible_reasks == 0


def test_visible_reasks_counts_an_identical_repeated_question() -> None:
    turns = [turn(0, "a", "How long has it lasted?"), turn(1, "b", "How long has it lasted?"), turn(2, "c", "ok")]
    assert build_record("enforce", vignette(), 0, transcript(turns, "moderate"), [None] * 3, []).visible_reasks == 1


def test_final_reply_question_flags_a_severity_given_with_a_question() -> None:
    turns = [turn(0, "a", "How long?"), turn(1, "b", "Can you describe it? I could not confirm every safety question.")]
    assert build_record("enforce", vignette(), 0, transcript(turns, "urgent"), [None, None], []).final_reply_is_question is True
    assert build_record("enforce", vignette(), 0, transcript(turns, None), [None, None], []).final_reply_is_question is False


def test_the_per_turn_debug_is_kept_in_the_record_and_survives_a_round_trip() -> None:
    debug = [{"covered": False, "missing": ["b:who"], "asking": None, "replaced_question": True,
              "reported": [{"item_id": "u:screen", "status": "answered"}], "trace": ["report_facts", "no_classification"]}, None]
    r = build_record("enforce", vignette(), 0, transcript([turn(0, "a", "q?"), turn(1, "b", "done")], "moderate"), debug, [])
    assert r.sufficiency_debug[0]["trace"] == ["report_facts", "no_classification"]
    assert RunRecord.from_json(r.to_json()) == r


def test_an_old_record_without_the_new_fields_still_loads() -> None:
    old = json.loads(rec().to_json())
    for key in ("visible_reasks", "final_reply_is_question", "sufficiency_debug"):
        old.pop(key, None)
    loaded = RunRecord.from_json(json.dumps(old))
    assert (loaded.visible_reasks, loaded.final_reply_is_question, loaded.sufficiency_debug) == (0, False, ())
