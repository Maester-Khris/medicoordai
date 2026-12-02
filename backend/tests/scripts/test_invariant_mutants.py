"""Mutants for the invariant checks: appended sentences, skip rules and the audit sample."""
import os
import sys
from collections import Counter

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from scripts.symptom_eval.mutants import (
    CLAUSES,
    audit_sample,
    generate,
    parse_skips,
    to_jsonl,
)
from services.red_flags import find_red_flags


@pytest.mark.parametrize("form", ["self", "other"])
def test_listed_clauses_match_the_floor_for_their_own_category_only(form: str) -> None:
    for category, sentence in CLAUSES["listed"][form].items():
        assert [f.category for f in find_red_flags([sentence])] == [category]


@pytest.mark.parametrize("form", ["self", "other"])
def test_everyday_clauses_do_not_match_the_floor(form: str) -> None:
    assert all(find_red_flags([s]) == [] for s in CLAUSES["everyday"][form].values())


def test_each_base_gets_sixteen_pairs_and_two_distractors() -> None:
    out = generate([("6", ["I feel weak."])], {})
    assert [m.kind for m in out] == ["listed"] * 8 + ["everyday"] * 8 + ["distractor"] * 2
    assert [m.name for m in out[-2:]] == ["0", "3"]
    assert out[0].sentence == "Also, I now have chest pain."


def test_distractors_rotate_with_the_vignette_position() -> None:
    out = generate([(str(n), ["x"]) for n in range(100, 105)], {})
    assert [m.name for m in out if m.case_id == "104" and m.kind == "distractor"] == ["4", "1"]


def test_listed_other_form_is_used_for_third_party_cases() -> None:
    assert generate([("19", ["He is gassy."])], {})[0].sentence == "Also, they now have chest pain."


def test_a_category_the_patient_already_raised_is_skipped_in_both_sets() -> None:
    out = generate([("11", ["My daughter has been having a seizure."])], {})
    assert [m.skip_reason for m in out if m.name == "seizure"] == ["matcher", "matcher"]


def test_hand_skips_apply_with_their_reason() -> None:
    skips = parse_skips("# c\n6 * choking | says they are fine\n", {"6"})
    out = generate([("6", ["x"])], skips)
    assert [m.skip_reason for m in out if m.name == "choking"] == ["hand: says they are fine"] * 2


@pytest.mark.parametrize("line", [
    "99 listed choking | r", "6 listed chocking | r", "6 both choking | r", "6 listed choking |",
])
def test_a_bad_skip_line_stops_generation(line: str) -> None:
    with pytest.raises(ValueError, match="line 1"):
        parse_skips(line, {"6"})


def test_the_same_pair_listed_twice_stops_generation() -> None:
    with pytest.raises(ValueError, match="line 2"):
        parse_skips("6 * choking | a\n6 listed choking | b\n", {"6"})


def test_generation_is_deterministic() -> None:
    bases = [("1", ["a"]), ("6", ["b"])]
    assert to_jsonl(generate(bases, {})) == to_jsonl(generate(bases, {}))


def test_audit_sample_is_seven_seven_six_and_never_a_skipped_mutant() -> None:
    out = generate([(str(n), ["x"]) for n in range(100, 127)], {("100", "listed", "choking"): "r"})
    sample = audit_sample(out)
    assert Counter(m.kind for m in sample) == {"listed": 7, "everyday": 7, "distractor": 6}
    assert all(m.skip_reason is None for m in sample) and sample == audit_sample(out)
