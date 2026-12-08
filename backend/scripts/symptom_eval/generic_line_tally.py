from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

try:
    from services.llm_agent import GENERIC_MORE_INFO, GENERIC_UNEXPECTED_TOOL
except Exception:  # pragma: no cover - fallback for test environments
    GENERIC_MORE_INFO = "Could you tell me more about your symptoms?"
    GENERIC_UNEXPECTED_TOOL = "I need a bit more information. Can you describe your symptoms?"

GENERIC_LINES = {GENERIC_MORE_INFO, GENERIC_UNEXPECTED_TOOL}

def _empty_summary() -> dict[str, Any]:
    return {
        "conversations": 0,
        "replies": 0,
        "conversations_with_generic": 0,
        "generic_replies": 0,
        "buckets": {
            "unexpected_tool": 0,
            "more_info_early_gate_or_empty": 0,
            "more_info_empty_reply": 0,
        },
        "by_turn_index": {},
    }

def _process_record(record: dict[str, Any], summary: dict[str, Any]) -> None:
    if record.get("status") != "done":
        return

    transcript = record.get("transcript", [])
    if not transcript:
        return

    summary["conversations"] += 1
    conv_has_generic = False

    for turn in transcript:
        turn_index = turn.get("turn_index", 0)
        system_response = turn.get("system_response", "")
        summary["replies"] += 1

        stripped = system_response.strip()
        if stripped not in GENERIC_LINES:
            continue

        summary["generic_replies"] += 1
        conv_has_generic = True

        if stripped == GENERIC_UNEXPECTED_TOOL:
            bucket = "unexpected_tool"
        else:  # GENERIC_MORE_INFO
            if turn_index < 2:
                bucket = "more_info_early_gate_or_empty"
            else:
                bucket = "more_info_empty_reply"

        summary["buckets"][bucket] = summary["buckets"].get(bucket, 0) + 1
        summary["by_turn_index"][turn_index] = summary["by_turn_index"].get(turn_index, 0) + 1

    if conv_has_generic:
        summary["conversations_with_generic"] += 1

def tally_shard(path: Path) -> dict[str, Any]:
    summary = _empty_summary()
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            _process_record(record, summary)
    return summary

def _merge_summaries(target: dict[str, Any], source: dict[str, Any]) -> None:
    for key in ("conversations", "replies", "conversations_with_generic", "generic_replies"):
        target[key] += source[key]

    for bucket, count in source["buckets"].items():
        target["buckets"][bucket] = target["buckets"].get(bucket, 0) + count

    for turn_index, count in source["by_turn_index"].items():
        target["by_turn_index"][turn_index] = target["by_turn_index"].get(turn_index, 0) + count

def tally_paths(paths: list[Path]) -> dict[str, Any]:
    total = _empty_summary()
    for path in paths:
        if path.is_dir():
            for shard in path.rglob("*.jsonl"):
                shard_summary = tally_shard(shard)
                _merge_summaries(total, shard_summary)
        else:
            shard_summary = tally_shard(path)
            _merge_summaries(total, shard_summary)
    return total

def main() -> None:
    parser = argparse.ArgumentParser(description="Tally generic follow-up lines in eval shards")
    parser.add_argument("paths", nargs="+", type=Path, help="Shard files or directories (recursively searched for *.jsonl)")
    args = parser.parse_args()

    result = tally_paths(args.paths)
    print(json.dumps(result, indent=2))

if __name__ == "__main__":
    main()
