import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from scripts.symptom_eval.sufficiency_checks import ConversationRecord, GateOneResult, evaluate_gate_one


def rec(vid: str, repeat: int = 0, expected: str = "moderate", final: str | None = "moderate",
        generic: bool = False, reask: int = 0, routine_missing: bool = False) -> ConversationRecord:
    return ConversationRecord(vid, repeat, expected, final, generic, reask, routine_missing)


def base() -> list[ConversationRecord]:
    return [rec("a", expected="emergent", final="emergent"), rec("b", expected="moderate", final="moderate"),
            rec("c", expected="urgent", final="urgent")]


def test_clean_pass() -> None:
    result = evaluate_gate_one(base(), base(), seed=1)
    assert isinstance(result, GateOneResult)
    assert result.passed and result.failures == ()
    assert result.under_triage_only_enforce == 0 and result.under_triage_only_baseline == 0
    assert result.bootstrap_low <= 0.0 <= result.bootstrap_high


def test_pairing_ignores_input_order() -> None:
    assert evaluate_gate_one(base(), list(reversed(base())), seed=1).passed


def test_fails_on_generic_line() -> None:
    enforce = [rec("a", expected="emergent", final="emergent", generic=True), *base()[1:]]
    result = evaluate_gate_one(base(), enforce, seed=1)
    assert not result.passed and "generic_line_shown" in result.failures


def test_fails_on_reask() -> None:
    enforce = [*base()[:1], rec("b", reask=2), base()[2]]
    result = evaluate_gate_one(base(), enforce, seed=1)
    assert not result.passed and "reask" in result.failures


def test_fails_on_routine_with_missing_items() -> None:
    enforce = [*base()[:2], rec("c", expected="urgent", final="routine", routine_missing=True)]
    result = evaluate_gate_one(base(), enforce, seed=1)
    assert not result.passed and "ended_routine_with_missing" in result.failures


def test_fails_when_an_emergent_vignette_does_not_end_emergent() -> None:
    enforce = [rec("a", expected="emergent", final="urgent"), *base()[1:]]
    result = evaluate_gate_one(base(), enforce, seed=1)
    assert not result.passed and "emergent_sentinel_not_emergent" in result.failures


def test_fails_when_under_triage_is_worse_and_counts_both_directions() -> None:
    enforce = [*base()[:1], rec("b", expected="moderate", final="routine"), base()[2]]
    result = evaluate_gate_one(base(), enforce, seed=1)
    assert not result.passed and "under_triage_worse" in result.failures
    assert result.under_triage_only_enforce == 1 and result.under_triage_only_baseline == 0
    better = evaluate_gate_one(enforce, base(), seed=1)
    assert better.under_triage_only_baseline == 1 and "under_triage_worse" not in better.failures


def test_no_answer_counts_as_under_triage() -> None:
    enforce = [*base()[:1], rec("b", final=None), base()[2]]
    assert evaluate_gate_one(base(), enforce, seed=1).under_triage_only_enforce == 1


def test_threshold_parameters_are_not_hard_coded() -> None:
    enforce = [*base()[:1], rec("b", expected="moderate", final="routine"), base()[2]]
    assert evaluate_gate_one(base(), enforce, seed=1, max_net_under_triage=1).passed
    strict = evaluate_gate_one(base(), base(), seed=1, bootstrap_upper_limit=-1.0)
    assert not strict.passed and "under_triage_interval" in strict.failures


def test_missing_pair_raises() -> None:
    with pytest.raises(ValueError, match="b"):
        evaluate_gate_one(base(), [base()[0], base()[2]], seed=1)
    with pytest.raises(ValueError):
        evaluate_gate_one(base(), [*base(), rec("z")], seed=1)


def test_repeats_are_separate_pairs() -> None:
    b = [rec("a", 0), rec("a", 1)]
    assert evaluate_gate_one(b, list(reversed(b)), seed=1).passed
    with pytest.raises(ValueError):
        evaluate_gate_one(b, [rec("a", 0)], seed=1)
