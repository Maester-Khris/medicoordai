import os
import socket
import sys
import threading

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from scripts.symptom_eval.domain import ConversationTurn, DisclosureItem, Vignette, VignetteTranscript
from scripts.symptom_eval.dry_run import FakeSimulator, FakeSystem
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


def test_dry_run_writes_report_with_all_three_gates_and_no_network(tmp_path, monkeypatch, capsys) -> None:
    def no_network(*args, **kwargs):
        raise AssertionError("network access in a dry run")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    ids = [v.case_id for v in load_all_vignettes(variant="lay")[:2]]
    code = main(["--vignettes", "lay", "--repeats", "1", "--out", str(tmp_path), "--dry-run", "--cases", ",".join(ids)])
    assert code == 0
    report = (tmp_path / "report.md").read_text()
    for heading in ("## Gate 1", "## Gate 2", "## Gate 3", "## Cost and turns"):
        assert heading in report
    assert "Cost per conversation" in report and report.startswith("DRY RUN")
    assert "sufficiency_run:" in capsys.readouterr().out


def test_a_live_run_is_refused_without_the_paid_confirmation(tmp_path) -> None:
    with pytest.raises(SystemExit):
        main(["--vignettes", "lay", "--repeats", "1", "--out", str(tmp_path)])
    assert not (tmp_path / "report.md").exists()
