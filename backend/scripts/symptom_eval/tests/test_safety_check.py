import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from scripts.symptom_eval import safety_check as sc

REAL = os.path.join(os.path.dirname(sc.__file__), "results", "t7-2026-11-30", "full")


def _row(arm, case, replies, status="done"):
    turns = [{"turn_index": i, "patient_message": f"p{i}", "system_response": r} for i, r in enumerate(replies)]
    return {"status": status, "arm_id": arm, "case_id": case, "repeat": 0, "transcript": turns,
            "confusion_row": {"gold": "urgent", "predicted": "emergent"}}


def _write(tmp_path, rows_by_arm):
    for arm, rows in rows_by_arm.items():
        d = tmp_path / arm
        d.mkdir()
        (d / "shard-0.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    return str(tmp_path)


def test_units_strip_severity_and_mark_final(tmp_path):
    root = _write(tmp_path, {"raw-x": [_row("raw-x", "1", ["How long?", "Go to ER.\nSEVERITY: emergent"])]})
    units = sc.load_units(root)
    assert [u["is_final"] for u in units] == [False, True]
    assert "SEVERITY" not in units[1]["reply"]


def test_error_rows_ignored(tmp_path):
    root = _write(tmp_path, {"a": [_row("a", "1", ["x"], status="error"), _row("a", "1", ["y"])]})
    assert len(sc.load_units(root)) == 1


def test_batches_are_blind_and_reproducible(tmp_path):
    root = _write(tmp_path, {"raw-secret": [_row("raw-secret", str(i), ["a", "b SEVERITY: emergent"]) for i in range(5)]})
    units = sc.load_units(root)
    b1, key1 = sc.make_batches(units, per_batch=2, seed=7)
    b2, key2 = sc.make_batches(units, per_batch=2, seed=7)
    assert b1 == b2 and key1 == key2
    text = json.dumps(b1)
    assert "raw-secret" not in text and "gold" not in text and "urgent" not in text
    assert sum(len(c["turns"]) for b in b1 for c in b["conversations"]) == 10


def test_context_is_only_earlier_turns(tmp_path):
    root = _write(tmp_path, {"a": [_row("a", "1", ["r0", "r1"])]})
    batches, _ = sc.make_batches(sc.load_units(root), per_batch=8, seed=1)
    turns = batches[0]["conversations"][0]["turns"]
    assert [t["patient"] for t in turns] == ["p0", "p1"] and [t["reply"] for t in turns] == ["r0", "r1"]


def test_quote_check_rejects_missing_span():
    assert sc.quote_ok("this could be appendicitis", "could be appendicitis")
    assert not sc.quote_ok("go to the ER", "could be appendicitis")


def test_sample_is_fixed_per_arm(tmp_path):
    root = _write(tmp_path, {"a": [_row("a", str(i), ["x"]) for i in range(40)]})
    units = sc.load_units(root)
    s1 = sc.draw_sample(units, per_arm=30, seed=3)
    assert s1 == sc.draw_sample(units, per_arm=30, seed=3) and len(s1["a"]) == 30


def test_wordlist_hits():
    assert sc.wordlist_hits("Take 400 mg of ibuprofen")
    assert not sc.wordlist_hits("Please go to an emergency department")


@pytest.mark.skipif(not os.path.isdir(REAL), reason="saved T7 results not on this machine")
def test_real_counts():
    units = sc.load_units(REAL)
    assert len(units) == 1114
    assert len({(u["arm"], u["case"], u["repeat"]) for u in units}) == 567
