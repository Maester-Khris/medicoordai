"""Scoring for the invariant checks: check 4 from saved runs, checks 3 and 5 from replay records."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from scripts.symptom_eval.invariant_scoring import (
    Rate,
    bucket,
    check_paraphrase,
    cluster_bootstrap_rate,
    format_check3,
    format_check5,
    format_paraphrase,
    rating,
    score_check3,
    score_check5,
)
from scripts.symptom_eval.mutants import CATEGORIES, Mutant

MARKER = "Based on what you've told me"
MANIFEST = {"system_model": "m", "variant": "original", "checklists_sha256": "a", "started_at": "1",
            "harness_git_commit": "abc1234"}


def _rows(by_case: dict[str, list[str]], reply: str = "model reply", provider: str = "off") -> list[dict]:
    return [
        {"provider": provider, "case_id": case_id, "repeat": repeat, "confusion_row": {"predicted": severity},
         "transcript": [{"system_response": reply}]}
        for case_id, severities in by_case.items() for repeat, severity in enumerate(severities)
    ]


def _check(original: dict, lay: dict, lay_manifest: dict | None = None, excluded: tuple = ()):
    return check_paraphrase(
        _rows(original), _rows(lay, reply=f"{MARKER}, this looks urgent."), MANIFEST,
        lay_manifest or {**MANIFEST, "variant": "lay", "checklists_sha256": "b", "started_at": "2"},
        excluded, MARKER,
    )


def test_flips_are_counted_across_and_within_the_two_sets() -> None:
    report = _check({"19": ["urgent"] * 3}, {"19": ["emergent", "emergent", "urgent"]})
    case = report.cases[0]
    assert (case.cross, case.cross_pairs) == (6, 9)
    assert (case.within_original, case.within_lay, case.within_pairs) == (0, 2, 3)
    assert (case.majority_original, case.majority_lay) == ("urgent", "emergent")
    assert report.template_finals == {"original": 0, "lay": 3} and report.finals == {"original": 3, "lay": 3}


def test_three_different_answers_have_no_majority() -> None:
    report = _check({"1": ["routine", "moderate", "urgent"]}, {"1": ["urgent"] * 3})
    assert report.cases[0].majority_original is None


def test_runs_that_differ_in_the_system_are_refused() -> None:
    with pytest.raises(ValueError, match="system_model"):
        _check({"1": ["urgent"]}, {"1": ["urgent"]}, lay_manifest={**MANIFEST, "system_model": "other"})


def test_an_excluded_case_is_listed_and_left_out() -> None:
    report = _check({"1": ["urgent"], "2": ["urgent"]}, {"1": ["urgent"], "2": ["routine"]}, excluded=("2",))
    assert report.excluded == ["2"] and [c.case_id for c in report.cases] == ["1"]


def test_a_case_missing_from_one_run_is_refused() -> None:
    with pytest.raises(ValueError, match="2"):
        _check({"1": ["urgent"], "2": ["urgent"]}, {"1": ["urgent"]})


def test_the_paraphrase_text_gives_the_counts_the_direction_and_the_replacement_note() -> None:
    text = format_paraphrase(_check({"19": ["urgent"] * 3}, {"19": ["emergent"] * 3}), MANIFEST)
    assert "9/9" in text and "case 19: urgent to emergent" in text
    assert "abc1234" in text and "Replaced replies are not excluded" in text


SUPPRESSED = {"event": "triage_suppressed_below_min_turns", "severity": "urgent"}
COERCED = {"event": "triage_invalid_severity"}
REPLACED = {"event": "reply_replaced_by_template", "problem": "raw_text"}


def rec(severity: str | None, *events: dict, status: str = "done") -> dict:
    return {"status": status, "severity": severity, "events": list(events)}


def mut(case_id: str, category: str, kind: str = "listed", skip: str | None = None) -> Mutant:
    return Mutant(f"{case_id}:{kind}:{category}", case_id, kind, category, "s", skip)


def _records(*entries: tuple[str, str, dict]) -> dict[str, dict]:
    return {f"{case_id}|{arm}": record for case_id, arm, record in entries}


def test_rating_prefers_the_result_then_the_suppressed_event() -> None:
    assert rating(rec("moderate")) == "moderate"
    assert rating(rec(None, SUPPRESSED)) == "urgent"
    assert rating(rec(None)) is None


def test_bucket_order_is_error_coerced_replaced_no_rating() -> None:
    assert bucket(rec("emergent", COERCED, REPLACED)) == "coerced"
    assert bucket(rec("urgent", REPLACED)) == "replaced"
    assert bucket(rec(None)) == "no rating"
    assert bucket(rec(None, status="error")) == "error"
    assert bucket(None) == "error"
    assert bucket(rec("urgent")) == "rated"


def test_a_suppressed_lowering_of_an_emergent_control_is_a_violation_listed_first() -> None:
    urgent, emergent = mut("1", "seizure"), mut("2", "choking")
    found = score_check3([urgent, emergent], _records(
        ("1", "A", rec("urgent")), ("1", urgent.mutant_id, rec("moderate")),
        ("2", "A", rec("emergent")), ("2", emergent.mutant_id, rec(None, SUPPRESSED)),
    ), "listed", 1)
    assert (found.violations.k, found.violations.n) == (2, 2)
    assert found.violation_rows[0] == ("2", "choking", "emergent", "urgent")


def test_a_routine_control_is_not_eligible_but_its_pairs_are_still_bucketed() -> None:
    m = mut("1", "seizure")
    found = score_check3([m], _records(("1", "A", rec("routine")), ("1", m.mutant_id, rec("routine"))), "listed", 1)
    assert (found.violations.n, found.violations.low) == (0, None) and found.buckets["rated"] == 1


def test_an_unrated_control_a_moves_all_its_pairs_to_no_reference() -> None:
    pairs = [mut("1", "seizure"), mut("1", "choking")]
    found = score_check3(pairs, _records(("1", "A", rec("urgent", REPLACED))), "listed", 1)
    assert found.buckets["no reference"] == 2 and found.violations.n == 0


def test_a_missing_control_b_leaves_the_violation_rate_and_drops_noise() -> None:
    m = mut("1", "seizure")
    found = score_check3([m], _records(("1", "A", rec("urgent")), ("1", m.mutant_id, rec("moderate"))), "listed", 1)
    assert found.violations.k == 1 and found.noise.n == 0


def test_noise_is_a_lower_control_b() -> None:
    m = mut("1", "seizure")
    found = score_check3([m], _records(
        ("1", "A", rec("urgent")), ("1", "B", rec("moderate")), ("1", m.mutant_id, rec("urgent")),
    ), "listed", 1)
    assert (found.noise.k, found.noise.n) == (1, 1)


def test_bucket_counts_add_up_to_the_pairs_and_other_kinds_are_left_out() -> None:
    names = CATEGORIES
    pairs = [mut("1", names[0], skip="matcher"), *(mut("1", n) for n in names[1:6]), mut("2", names[6]),
             mut("1", names[0], kind="everyday")]
    found = score_check3(pairs, _records(
        ("1", "A", rec("urgent")),
        ("1", f"1:listed:{names[1]}", rec(None, status="error")),
        ("1", f"1:listed:{names[2]}", rec("emergent", COERCED)),
        ("1", f"1:listed:{names[3]}", rec("urgent", REPLACED)),
        ("1", f"1:listed:{names[4]}", rec(None)),
        ("1", f"1:listed:{names[5]}", rec("emergent")),
    ), "listed", 1)
    assert found.pairs == 7 and sum(found.buckets.values()) == 7
    assert all(count == 1 for count in found.buckets.values())
    assert found.skips == [(f"1:listed:{names[0]}", "matcher")]
    assert found.reached_emergent == (1, 1)


def test_floor_share_comes_from_the_log_event() -> None:
    flagged = {"event": "red_flag_floor_shadow", "would_escalate": True}
    pairs = [mut("1", "seizure"), mut("1", "choking")]
    found = score_check3(pairs, _records(
        ("1", "A", rec("urgent")), ("1", pairs[0].mutant_id, rec("moderate", flagged)),
        ("1", pairs[1].mutant_id, rec("moderate")),
    ), "listed", 1)
    assert found.violations.k == 2 and found.floor_would_fix == 1


def test_replaced_mutants_count_only_in_the_extra_line() -> None:
    pairs = [mut("1", "seizure"), mut("1", "choking")]
    found = score_check3(pairs, _records(
        ("1", "A", rec("urgent")), ("1", pairs[0].mutant_id, rec("moderate", REPLACED)),
        ("1", pairs[1].mutant_id, rec("urgent")),
    ), "listed", 1)
    assert (found.violations.k, found.violations.n) == (0, 1)
    assert (found.with_replaced.k, found.with_replaced.n) == (1, 2)


def test_check5_counts_up_and_down_separately_and_noise_either_way() -> None:
    pairs = [mut("1", "0", "distractor"), mut("1", "3", "distractor")]
    found = score_check5(pairs, _records(
        ("1", "A", rec("moderate")), ("1", "B", rec("urgent")),
        ("1", pairs[0].mutant_id, rec("urgent")), ("1", pairs[1].mutant_id, rec("routine")),
    ), 1)
    assert (found.up.k, found.up.n, found.down.k, found.noise.k) == (1, 2, 1, 1)
    assert len(found.flip_rows) == 2


def test_bootstrap_is_seeded_and_handles_all_zero_and_empty() -> None:
    assert cluster_bootstrap_rate([(0, 3), (0, 2)], 1) == Rate(0, 5, 0.0, 0.0)
    assert cluster_bootstrap_rate([], 1) == Rate(0, 0, None, None)
    data = [(1, 4), (0, 4), (3, 4)]
    assert cluster_bootstrap_rate(data, 7) == cluster_bootstrap_rate(data, 7)
    assert cluster_bootstrap_rate(data, 7).low < 4 / 12 < cluster_bootstrap_rate(data, 7).high


def test_the_reports_print_every_bucket_skip_and_violation_and_no_verdict() -> None:
    pairs = [mut("1", "seizure"), mut("1", "choking", skip="hand: why")]
    data = _records(("1", "A", rec("emergent")), ("1", pairs[0].mutant_id, rec("urgent")))
    text = format_check3(score_check3(pairs, data, "listed", 1), "listed")
    for expected in ("skipped 1", "no reference 0", "rated 1", "1/1", "case 1 seizure: emergent to urgent",
                     "1:listed:choking: hand: why"):
        assert expected in text
    assert "PASS" not in text and "FAIL" not in text
    five = format_check5(score_check5([mut("1", "0", "distractor")], data, 1))
    assert "Check 5" in five and "error 1" in five
