"""T5 of the model-driven loop: agentic-behaviour metrics read from the per-turn trace of the run records. They are
reported next to the accuracy gates; no model call is involved."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from scripts.symptom_eval.behaviour_metrics import behaviour_metrics, render_behaviour
from scripts.symptom_eval.sufficiency_run import RunRecord


def _record(case: str, turns: int, *traces: list[str]) -> RunRecord:
    return RunRecord(
        arm="enforce", case_id=case, repeat=0, expected="urgent", final_severity="urgent", generic_line_shown=False,
        reask_count=0, ended_routine_with_missing=False, turns=turns, tokens=100, patient_turns=(), summary_quotes=(),
        sufficiency_debug=tuple({"trace": t} if t is not None else None for t in traces),
    )


EARLY = ["report_facts", "model_proposed_stop", "stop_accepted", "forced_call", "triage_call"]
REJECTED = ["report_facts", "model_proposed_stop", "stop_rejected:screen_open"]
CONTINUED = ["report_facts", "model_continued", "model_chose_item:m:probe"]


def test_counts_conversations_not_turns() -> None:
    records = [_record("a", 2, EARLY, EARLY), _record("b", 3, CONTINUED, ["report_facts", "forced_call", "triage_call"])]
    m = behaviour_metrics(records)
    assert m["conversations"] == 2 and m["early_stops"] == 1 and m["early_stop_rate"] == 0.5
    assert m["model_continued"] == 1 and m["chose_item"] == 1


def test_stop_proposals_and_rejection_reasons() -> None:
    m = behaviour_metrics([_record("a", 2, REJECTED, REJECTED, EARLY)])
    assert m["stop_proposed"] == 1
    assert m["stop_rejections"] == {"screen_open": 2}


def test_item_rejections_are_counted_by_reason() -> None:
    m = behaviour_metrics([_record("a", 3, ["model_item_rejected:answered"], ["model_item_rejected:not_open", "model_item_rejected:answered"])])
    assert m["item_rejections"] == {"answered": 2, "not_open": 1}


def test_turns_distribution_and_mean() -> None:
    m = behaviour_metrics([_record("a", 3), _record("b", 3), _record("c", 4)])
    assert m["turns_distribution"] == {3: 2, 4: 1}
    assert round(m["mean_turns"], 2) == 3.33


def test_turns_without_debug_are_ignored_and_no_records_gives_zero_rates() -> None:
    assert behaviour_metrics([_record("a", 2, None, EARLY)])["early_stops"] == 1
    empty = behaviour_metrics([])
    assert empty["conversations"] == 0 and empty["early_stop_rate"] == 0.0 and empty["mean_turns"] == 0.0


def test_render_names_every_metric_in_plain_lines() -> None:
    text = render_behaviour(behaviour_metrics([_record("a", 2, EARLY, REJECTED)]))
    for word in ("early_stop_rate", "stop_proposed", "stop_rejections", "turns_distribution", "mean_turns"):
        assert word in text
