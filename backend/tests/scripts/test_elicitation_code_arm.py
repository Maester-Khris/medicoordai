import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from scripts.symptom_eval.elicitation_code_arm import answerable_items, code_arm_elicited, cohens_kappa, disagreements
from scripts.symptom_eval.rescore import PATIENT_ANSWERABLE


def item(phrasing: str, category: str = "history") -> dict:
    return {"feature_id": "f", "category": category, "first_person_phrasing": phrasing, "reveal_only_if_asked": True}


ONSET = item("The pain started 3 days ago.")
NAUSEA = item("I feel sick to my stomach and keep throwing up.")


def test_a_number_in_the_phrasing_must_appear_in_the_patient_turns() -> None:
    assert code_arm_elicited(ONSET, ["my pain started about 3 days back"])
    assert not code_arm_elicited(ONSET, ["my pain started 5 days ago"])
    assert not code_arm_elicited(ONSET, ["my pain started a few days ago"])


def test_a_paraphrase_with_the_content_words_matches() -> None:
    assert code_arm_elicited(NAUSEA, ["Yes, I feel sick and I keep throwing up"])


def test_case_and_punctuation_do_not_matter() -> None:
    assert code_arm_elicited(NAUSEA, ["FEEL SICK!!! keep THROWING, up."])


def test_unrelated_text_does_not_match() -> None:
    assert not code_arm_elicited(NAUSEA, ["my knee hurts when I climb stairs"])
    assert not code_arm_elicited(ONSET, [])


def test_the_words_may_come_from_different_turns() -> None:
    assert code_arm_elicited(NAUSEA, ["I feel sick", "and I keep throwing up"])


def test_a_phrasing_with_nothing_to_match_is_never_elicited() -> None:
    assert not code_arm_elicited(item("It is."), ["it is"])


def test_the_function_is_deterministic() -> None:
    first = [code_arm_elicited(NAUSEA, ["I feel sick"]) for _ in range(5)]
    assert len(set(first)) == 1


def test_answerable_items_uses_the_same_categories_as_the_rescoring_metric() -> None:
    items = [item("x", c) for c in (*PATIENT_ANSWERABLE, "vitals")]
    kept = answerable_items(items)
    assert [i["category"] for i in kept] == list(PATIENT_ANSWERABLE)


def test_cohens_kappa_hand_computed() -> None:
    a = [True, True, False, False, True, False]
    b = [True, False, False, False, True, True]
    # observed agreement 4/6, chance agreement 0.5 -> (4/6 - 1/2) / (1 - 1/2) = 1/3
    assert cohens_kappa(a, b) == pytest.approx(1 / 3)


def test_cohens_kappa_constant_arms() -> None:
    assert cohens_kappa([True, True], [True, True]) == 1.0
    assert cohens_kappa([False, False], [False, False]) == 1.0
    assert cohens_kappa([True, True], [False, False]) == 0.0


def test_cohens_kappa_rejects_unequal_lengths() -> None:
    with pytest.raises(ValueError):
        cohens_kappa([True], [True, False])


def test_disagreements_lists_the_differing_ids_in_order() -> None:
    assert disagreements([True, False, True], [True, True, False], ["a", "b", "c"]) == ["b", "c"]
    assert disagreements([True], [True], ["a"]) == []
