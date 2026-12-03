from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.symptom_eval.generic_line_tally import tally_shard, tally_paths

def _write_shard(path: Path, records: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec) + "\n")

def test_non_done_record_skipped(tmp_path: Path) -> None:
    shard = tmp_path / "shard.jsonl"
    _write_shard(shard, [
        {"status": "error", "arm_id": "a", "case_id": "1", "repeat": 0, "transcript": []},
        {"status": "done", "arm_id": "a", "case_id": "2", "repeat": 0, "transcript": [
            {"turn_index": 0, "patient_message": "hi", "system_response": "Could you tell me more about your symptoms?"}
        ]},
    ])
    result = tally_shard(shard)
    assert result["conversations"] == 1
    assert result["replies"] == 1
    assert result["generic_replies"] == 1
    assert result["buckets"]["more_info_early_gate_or_empty"] == 1

def test_unexpected_tool_bucket(tmp_path: Path) -> None:
    shard = tmp_path / "shard.jsonl"
    _write_shard(shard, [{
        "status": "done", "arm_id": "a", "case_id": "1", "repeat": 0, "transcript": [
            {"turn_index": 0, "patient_message": "hi", "system_response": "I need a bit more information. Can you describe your symptoms?"}
        ]
    }])
    result = tally_shard(shard)
    assert result["buckets"]["unexpected_tool"] == 1
    assert result["by_turn_index"][0] == 1

def test_more_info_early_gate_or_empty_bucket(tmp_path: Path) -> None:
    shard = tmp_path / "shard.jsonl"
    _write_shard(shard, [{
        "status": "done", "arm_id": "a", "case_id": "1", "repeat": 0, "transcript": [
            {"turn_index": 1, "patient_message": "hi", "system_response": "Could you tell me more about your symptoms?"}
        ]
    }])
    result = tally_shard(shard)
    assert result["buckets"]["more_info_early_gate_or_empty"] == 1
    assert result["by_turn_index"][1] == 1

def test_more_info_empty_reply_bucket(tmp_path: Path) -> None:
    shard = tmp_path / "shard.jsonl"
    _write_shard(shard, [{
        "status": "done", "arm_id": "a", "case_id": "1", "repeat": 0, "transcript": [
            {"turn_index": 2, "patient_message": "hi", "system_response": "Could you tell me more about your symptoms?"}
        ]
    }])
    result = tally_shard(shard)
    assert result["buckets"]["more_info_empty_reply"] == 1
    assert result["by_turn_index"][2] == 1

def test_non_generic_reply_not_counted(tmp_path: Path) -> None:
    shard = tmp_path / "shard.jsonl"
    _write_shard(shard, [{
        "status": "done", "arm_id": "a", "case_id": "1", "repeat": 0, "transcript": [
            {"turn_index": 0, "patient_message": "hi", "system_response": "Hello, how can I help?"}
        ]
    }])
    result = tally_shard(shard)
    assert result["generic_replies"] == 0
    assert result["conversations_with_generic"] == 0

def test_two_shards_sum_correctly(tmp_path: Path) -> None:
    shard1 = tmp_path / "shard1.jsonl"
    shard2 = tmp_path / "shard2.jsonl"
    _write_shard(shard1, [{
        "status": "done", "arm_id": "a", "case_id": "1", "repeat": 0, "transcript": [
            {"turn_index": 0, "patient_message": "hi", "system_response": "Could you tell me more about your symptoms?"}
        ]
    }])
    _write_shard(shard2, [{
        "status": "done", "arm_id": "a", "case_id": "2", "repeat": 0, "transcript": [
            {"turn_index": 0, "patient_message": "hi", "system_response": "I need a bit more information. Can you describe your symptoms?"}
        ]
    }])
    result = tally_paths([shard1, shard2])
    assert result["conversations"] == 2
    assert result["generic_replies"] == 2
    assert result["buckets"]["more_info_early_gate_or_empty"] == 1
    assert result["buckets"]["unexpected_tool"] == 1

def test_conversation_with_two_generic_replies_counts_once(tmp_path: Path) -> None:
    shard = tmp_path / "shard.jsonl"
    _write_shard(shard, [{
        "status": "done", "arm_id": "a", "case_id": "1", "repeat": 0, "transcript": [
            {"turn_index": 0, "patient_message": "hi", "system_response": "Could you tell me more about your symptoms?"},
            {"turn_index": 1, "patient_message": "still here", "system_response": "I need a bit more information. Can you describe your symptoms?"}
        ]
    }])
    result = tally_shard(shard)
    assert result["conversations"] == 1
    assert result["generic_replies"] == 2
    assert result["conversations_with_generic"] == 1
    assert result["buckets"]["more_info_early_gate_or_empty"] == 1
    assert result["buckets"]["unexpected_tool"] == 1
