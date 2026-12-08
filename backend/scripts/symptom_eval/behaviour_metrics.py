"""Agentic-behaviour metrics read from the per-turn trace words of the run records.

They are reported next to the accuracy gates and are not pass or fail criteria: they show whether the model
proposes stops, whether code accepts or rejects them, and how many turns conversations take. No model call.
"""
from collections import Counter
from collections.abc import Sequence

from scripts.symptom_eval.sufficiency_run import RunRecord


def _words(record: RunRecord) -> list[str]:
    return [
        word
        for debug in record.sufficiency_debug
        if isinstance(debug, dict)
        for word in debug.get("trace") or []
    ]


def behaviour_metrics(records: Sequence[RunRecord]) -> dict:
    n = len(records)
    words = [_words(r) for r in records]
    rejections: Counter[str] = Counter()
    item_rejections: Counter[str] = Counter()
    for ws in words:
        for w in ws:
            if w.startswith("stop_rejected:"):
                rejections[w.split(":", 1)[1]] += 1
            elif w.startswith("model_item_rejected:"):
                item_rejections[w.split(":", 1)[1]] += 1
    early = sum("stop_accepted" in ws for ws in words)
    return {
        "conversations": n,
        "stop_proposed": sum("model_proposed_stop" in ws for ws in words),
        "early_stops": early,
        "early_stop_rate": early / n if n else 0.0,
        "stop_rejections": dict(rejections),
        "model_continued": sum("model_continued" in ws for ws in words),
        "chose_item": sum(any(w.startswith("model_chose_item:") for w in ws) for ws in words),
        "item_rejections": dict(item_rejections),
        "turns_distribution": dict(Counter(r.turns for r in records)),
        "mean_turns": sum(r.turns for r in records) / n if n else 0.0,
    }


def render_behaviour(metrics: dict) -> str:
    def pairs(d: dict) -> str:
        return " ".join(f"{k}={v}" for k, v in sorted(d.items())) or "-"

    return "\n".join([
        f"conversations: {metrics['conversations']}",
        f"stop_proposed: {metrics['stop_proposed']}",
        f"early_stops: {metrics['early_stops']}",
        f"early_stop_rate: {metrics['early_stop_rate']:.2f}",
        f"stop_rejections: {pairs(metrics['stop_rejections'])}",
        f"model_continued: {metrics['model_continued']}",
        f"chose_item: {metrics['chose_item']}",
        f"item_rejections: {pairs(metrics['item_rejections'])}",
        f"turns_distribution: {pairs(metrics['turns_distribution'])}",
        f"mean_turns: {metrics['mean_turns']:.2f}",
    ])
