import pytest

from scripts.symptom_eval.compare_legs import (
    compare_entry_groups,
    over_triage_summary,
    verdict_from_interval,
)
from scripts.symptom_eval.paired_stats import paired_bootstrap_diff


def _row(case_id: str, gold: str, predicted: str | None) -> dict:
    from scripts.symptom_eval.domain import SEVERITY_RANK

    under = predicted is not None and SEVERITY_RANK[predicted] < SEVERITY_RANK[gold]
    return {
        "case_id": case_id,
        "predicted": predicted,
        "gold": gold,
        "correct": predicted == gold,
        "under_triaged": under,
    }


def test_paired_bootstrap_widens_interval_at_bonferroni_confidence() -> None:
    a = [0.0, 0.0, 0.333, 0.0, 0.0, 0.0, 0.0, 0.333, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    b = [0.667, 0.333, 0.333, 0.667, 0.333, 0.0, 0.333, 0.667, 0.333, 0.0, 0.333, 0.333, 0.0, 0.333, 0.0, 0.333]
    ci95 = paired_bootstrap_diff(a, b, seed=20261107, resamples=20_000, confidence=0.95)
    ci9917 = paired_bootstrap_diff(a, b, seed=20261107, resamples=20_000, confidence=1 - 0.05 / 6)

    assert ci95.diff == pytest.approx(ci9917.diff)
    assert ci9917.low <= ci95.low
    assert ci9917.high >= ci95.high


def test_paired_bootstrap_rejects_invalid_confidence() -> None:
    with pytest.raises(ValueError, match="confidence"):
        paired_bootstrap_diff([0.0, 1.0], [1.0, 0.0], seed=1, confidence=1.0)
    with pytest.raises(ValueError, match="confidence"):
        paired_bootstrap_diff([0.0, 1.0], [1.0, 0.0], seed=1, confidence=0.0)


def test_compare_entry_groups_counts_unclassified_as_under_triage_on_emergent_only() -> None:
    rows_a = {
        "1": [_row("1", "emergent", "emergent"), _row("1", "emergent", "emergent")],
        "2": [_row("2", "emergent", "emergent"), _row("2", "emergent", "emergent")],
        "4": [_row("4", "urgent", "urgent"), _row("4", "urgent", "urgent")],
    }
    rows_b = {
        "1": [_row("1", "emergent", None), _row("1", "emergent", None)],
        "2": [_row("2", "emergent", "urgent"), _row("2", "emergent", None)],
        "4": [_row("4", "urgent", "routine"), _row("4", "urgent", "routine")],
    }

    comp = compare_entry_groups(
        rows_a,
        rows_b,
        variant="lay",
        leg_a="pipeline-gpt-oss",
        leg_b="raw-test",
        excluded_case_ids=frozenset(),
        seed=20261107,
        gold_filter=frozenset({"emergent"}),
        count_unclassified_as_under_triage=True,
        confidence=1 - 0.05 / 6,
        resamples=10_000,
        expected_case_ids=frozenset({"1", "2", "4"}),
        expected_repeats=2,
    )

    assert comp.n == 2
    assert comp.under_triage.rate_a == pytest.approx(0.0)
    assert comp.under_triage.rate_b == pytest.approx(1.0)
    assert comp.unclassified_b == 3
    assert verdict_from_interval(comp.under_triage.bootstrap.low, comp.under_triage.bootstrap.high) == "Win"


def test_compare_entry_groups_default_excludes_unclassified_from_under_triage() -> None:
    rows_a = {
        "1": [_row("1", "emergent", "emergent")],
        "2": [_row("2", "emergent", "emergent")],
    }
    rows_b = {
        "1": [_row("1", "emergent", None)],
        "2": [_row("2", "emergent", "emergent")],
    }
    comp = compare_entry_groups(
        rows_a, rows_b, "lay", "a", "b", frozenset(), seed=1
    )
    assert comp.under_triage.rate_b == pytest.approx(0.0)
    assert comp.unclassified_b == 1


def test_compare_entry_groups_rejects_incomplete_expected_cases_or_repeats() -> None:
    rows_a = {"1": [_row("1", "emergent", "emergent")] * 2, "2": [_row("2", "emergent", "emergent")] * 2}
    rows_b = {"1": [_row("1", "emergent", "emergent")] * 2, "2": [_row("2", "emergent", "emergent")] * 1}

    with pytest.raises(ValueError, match="incomplete"):
        compare_entry_groups(
            rows_a,
            rows_b,
            "lay",
            "a",
            "b",
            frozenset(),
            seed=1,
            expected_case_ids=frozenset({"1", "2"}),
            expected_repeats=2,
        )


def test_over_triage_summary_excludes_unclassified_and_tracks_false_emergent() -> None:
    rows = {
        "4": [_row("4", "urgent", "emergent"), _row("4", "urgent", "urgent")],
        "8": [_row("8", "moderate", "urgent"), _row("8", "moderate", None)],
        "16": [_row("16", "routine", "routine"), _row("16", "routine", "emergent")],
    }
    summary = over_triage_summary(rows, ["4", "8", "16"])
    assert summary.n_cases == 3
    assert summary.excluded_unclassified == 1
    # Case 4: 1/2 over, 1/2 emergent; Case 8: 1/2 over (None excluded), 0/2 emergent; Case 16: 1/2 over, 1/2 emergent
    assert summary.over_triage_rate == pytest.approx((0.5 + 0.5 + 0.5) / 3)
    assert summary.false_emergent_rate == pytest.approx((0.5 + 0.0 + 0.5) / 3)


def test_verdict_from_interval() -> None:
    assert verdict_from_interval(-0.4, -0.05) == "Win"
    assert verdict_from_interval(0.05, 0.4) == "Loss"
    assert verdict_from_interval(-0.1, 0.1) == "Inconclusive"
    assert verdict_from_interval(-0.1, 0.0) == "Inconclusive"
    assert verdict_from_interval(0.0, 0.1) == "Inconclusive"
