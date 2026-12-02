"""Turns, tokens and emergent under-triage per provider from eval rows, and the Sprint 25 gate.

Usage: python cost_summary.py <variant.jsonl> [<baseline.jsonl>]
One file prints a table. Two files also print the gate: mean assistant turns <= baseline + 1,
mean tokens <= 1.5 x baseline, emergent under-triage no worse than baseline. Exit 1 if any fails.
"""
import json
import sys
from collections import defaultdict

MAX_EXTRA_TURNS = 1.0
MAX_TOKEN_RATIO = 1.5


def summarize(rows: list[dict]) -> dict[str, dict[str, float]]:
    """Per provider: mean assistant turns and mean tokens per conversation, and emergent cases under-triaged."""
    turns: dict[str, list[int]] = defaultdict(list)
    tokens: dict[str, list[int]] = defaultdict(list)
    under: dict[str, int] = defaultdict(int)
    for row in rows:
        provider = row["provider"]
        transcript = row["transcript"]
        turns[provider].append(len(transcript))
        tokens[provider].append(sum(t.get("tokens_used", 0) for t in transcript))
        confusion = row.get("confusion_row") or {}
        under[provider] += int(confusion.get("gold") == "emergent" and bool(confusion.get("under_triaged")))
    return {
        p: {
            "mean_assistant_turns": sum(turns[p]) / len(turns[p]),
            "mean_tokens": sum(tokens[p]) / len(tokens[p]),
            "emergent_under_triaged": float(under[p]),
        }
        for p in turns
    }


def check(variant: dict[str, dict[str, float]], baseline: dict[str, dict[str, float]]) -> dict[str, dict[str, bool]]:
    """The gate per provider present in both summaries; a provider missing from the baseline is skipped."""
    return {
        p: {
            "turns": v["mean_assistant_turns"] <= baseline[p]["mean_assistant_turns"] + MAX_EXTRA_TURNS,
            "tokens": v["mean_tokens"] <= baseline[p]["mean_tokens"] * MAX_TOKEN_RATIO,
            "under_triage": v["emergent_under_triaged"] <= baseline[p]["emergent_under_triaged"],
        }
        for p, v in variant.items()
        if p in baseline
    }


def _load(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def _table(summary: dict[str, dict[str, float]]) -> str:
    head = f"{'provider':<16}{'turns':>8}{'tokens':>10}{'emergent under':>16}"
    lines = [f"{p:<16}{s['mean_assistant_turns']:>8.2f}{s['mean_tokens']:>10.0f}{s['emergent_under_triaged']:>16.0f}"
             for p, s in sorted(summary.items())]
    return "\n".join([head, *lines])


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 3):
        print(__doc__)
        return 2
    variant = summarize(_load(argv[1]))
    print(_table(variant))
    if len(argv) == 2:
        return 0
    baseline = summarize(_load(argv[2]))
    verdict = check(variant, baseline)
    for provider, checks in sorted(verdict.items()):
        print(f"gate {provider}: " + ", ".join(f"{name}={'pass' if ok else 'FAIL'}" for name, ok in checks.items()))
    return 0 if all(all(c.values()) for c in verdict.values()) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
