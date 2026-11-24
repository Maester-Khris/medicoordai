"""The code-side fallback that maps a follow-up question to a tap slot (tap-answer spec, section 2).

A false button (one that does not fit the question) is worse than a missed one, so precision is held at
100% on the corpus and recall at 85% or better. The corpus is the question texts of the live provider
spike plus written positives and hard negatives; labels were set by hand."""
import json
from pathlib import Path

import pytest

from services.slots import ACTIVE_SLOT_TYPES, classify_question

CORPUS = [json.loads(line) for line in (Path(__file__).parent / "fixtures" / "slot_questions.jsonl").read_text(encoding="utf-8").splitlines()]


def test_the_corpus_is_big_enough_to_mean_something() -> None:
    assert sum(1 for r in CORPUS if r["label"]) >= 50 and sum(1 for r in CORPUS if not r["label"]) >= 20
    assert {r["label"] for r in CORPUS if r["label"]} == set(ACTIVE_SLOT_TYPES)


def test_no_false_positive_on_the_corpus() -> None:
    wrong = [(r["text"], r["label"], classify_question(r["text"])) for r in CORPUS
             if classify_question(r["text"]) not in (None, r["label"])]
    assert wrong == []


def test_a_question_labelled_none_never_gets_a_slot() -> None:
    assert [r["text"] for r in CORPUS if not r["label"] and classify_question(r["text"]) is not None] == []


def test_recall_on_the_matchable_corpus_is_at_least_85_percent() -> None:
    matchable = [r for r in CORPUS if r["label"]]
    hit = [r for r in matchable if classify_question(r["text"]) == r["label"]]
    missed = [r["text"] for r in matchable if classify_question(r["text"]) != r["label"]]
    assert len(hit) / len(matchable) >= 0.85, missed


@pytest.mark.parametrize("text", [
    "How would you describe the pain? Is it mild, moderate, or severe?",
    "Fever? Cough?",
])
def test_two_question_marks_return_none(text: str) -> None:
    assert classify_question(text) is None


@pytest.mark.parametrize("text", [
    "How long has she had the fever and been pulling at her ear?",
    "When did it start, and has it gotten worse?",
    "Is the pain mild or does it come and go?",
])
def test_a_compound_sentence_returns_none(text: str) -> None:
    assert classify_question(text) is None


@pytest.mark.parametrize("text", ["How would you describe the pain?", "What were you doing when it started?", "Where does it hurt?"])
def test_an_open_question_returns_none(text: str) -> None:
    assert classify_question(text) is None


def test_when_did_you_last_is_not_onset() -> None:
    assert classify_question("When did you last eat or drink?") is None


def test_how_long_ago_is_onset_and_how_long_has_is_duration() -> None:
    assert classify_question("How long ago did the injury happen?") == "onset"
    assert classify_question("How long has she had the fever?") == "duration"


def test_how_long_can_or_did_is_not_duration() -> None:
    assert classify_question("How long can you stand on it?") is None
    assert classify_question("How long did the episode last?") is None


def test_the_sentence_holding_the_question_mark_decides_not_the_apology_before_it() -> None:
    assert classify_question("I'm so sorry, that sounds severe and scary. How long has it been bleeding?") == "duration"


def test_a_band_list_with_or_is_allowed_in_a_pain_question() -> None:
    assert classify_question("How bad is the pain right now: mild, moderate, or severe?") == "pain_band"


def test_case_and_curly_apostrophes_do_not_matter() -> None:
    assert classify_question("I’m sorry you’re hurting. HOW LONG HAS IT BEEN BLEEDING?") == "duration"


@pytest.mark.parametrize("text", ["", "Could you tell me more about your symptoms?", "I see.", "x" * 400 + "? how long has it"])
def test_empty_generic_statement_and_oversized_text_return_none(text: str) -> None:
    assert classify_question(text) is None
