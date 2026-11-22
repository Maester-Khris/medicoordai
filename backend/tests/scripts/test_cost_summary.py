import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

import pytest

from scripts.symptom_eval.cost_summary import check, summarize


def _row(provider: str, tokens: list[int], gold: str = "urgent", under: bool = False) -> dict:
    return {
        "provider": provider,
        "confusion_row": {"gold": gold, "under_triaged": under},
        "transcript": [{"tokens_used": t} for t in tokens],
    }


def test_summarize_means_turns_and_tokens_per_provider() -> None:
    rows = [_row("off", [100, 200]), _row("off", [300, 400, 500]), _row("static", [10])]
    out = summarize(rows)
    assert out["off"]["mean_assistant_turns"] == 2.5
    assert out["off"]["mean_tokens"] == (300 + 1200) / 2
    assert out["static"] == {"mean_assistant_turns": 1.0, "mean_tokens": 10.0, "emergent_under_triaged": 0.0}


def test_summarize_counts_only_emergent_under_triage() -> None:
    rows = [_row("off", [1], "emergent", True), _row("off", [1], "urgent", True), _row("off", [1], "emergent", False)]
    assert summarize(rows)["off"]["emergent_under_triaged"] == 1.0


def test_summarize_tolerates_a_missing_tokens_field() -> None:
    row = {"provider": "off", "confusion_row": {}, "transcript": [{"tokens_used": 5}, {}]}
    assert summarize([row])["off"]["mean_tokens"] == 5.0


BASE = {"off": {"mean_assistant_turns": 4.0, "mean_tokens": 1000.0, "emergent_under_triaged": 1.0}}


def _variant(turns: float, tokens: float, under: float = 1.0) -> dict:
    return {"off": {"mean_assistant_turns": turns, "mean_tokens": tokens, "emergent_under_triaged": under}}


def test_the_gate_passes_at_the_limits() -> None:
    assert check(_variant(5.0, 1500.0), BASE) == {"off": {"turns": True, "tokens": True, "under_triage": True}}


@pytest.mark.parametrize(("turns", "tokens", "under", "failing"), [
    (5.01, 1000.0, 1.0, "turns"), (4.0, 1500.01, 1.0, "tokens"), (4.0, 1000.0, 2.0, "under_triage"),
])
def test_the_gate_fails_just_above_each_limit(turns: float, tokens: float, under: float, failing: str) -> None:
    result = check(_variant(turns, tokens, under), BASE)["off"]
    assert [name for name, ok in result.items() if not ok] == [failing]


def test_a_provider_missing_from_the_baseline_is_skipped() -> None:
    assert check({"other": BASE["off"]}, BASE) == {}
