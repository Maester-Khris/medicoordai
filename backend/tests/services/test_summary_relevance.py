import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from services import summary_evidence
from services.ctas_elements import all_elements
from services.summary_checks import VerifiedPair
from services.summary_relevance import refine

E = all_elements()


def _one(element_id: str, quote: str) -> tuple[VerifiedPair, ...]:
    return refine([VerifiedPair(element_id=element_id, quote=quote)], E)


def test_a_denied_symptom_is_dropped() -> None:
    assert _one("254", "I haven’t had any diarrhea.") == ()
    assert _one("254", "I haven't had any diarrhea.") == ()


def test_past_history_is_dropped() -> None:
    quote = "I've had depression before. I'm not thinking of hurting myself. I'm not on any medication for it."
    assert _one("351", quote) == ()


def test_an_indicator_with_no_shared_word_is_dropped_not_moved_to_its_complaint() -> None:
    # Moving the quote to the parent made new, unchecked pairings (a temperature shown under Cough).
    cases = [
        ("653.3", "I checked 30 minutes ago and it was 38 degrees Celsius."),
        ("254.2", "I noticed the child's lips are cracked."),
        ("257.2", "I'm drenched in sweat."),
        ("257.1", "He's breathing very fast, about 46 breaths a minute."),
    ]
    for element_id, quote in cases:
        assert _one(element_id, quote) == (), element_id


def test_a_denied_sign_is_not_shown_under_the_parent_complaint() -> None:
    assert _one("257.2", "I don't feel faint at all.") == ()
    assert _one("257.5", "He is not drowsy at all.") == ()


def test_dropping_an_indicator_keeps_the_other_pairs() -> None:
    complaint = VerifiedPair(element_id="257", quote="I've been throwing up.")
    pairs = [VerifiedPair(element_id="257.2", quote="I'm drenched in sweat."), complaint]
    assert refine(pairs, E) == (complaint,)


def test_a_complaint_pair_is_kept_untouched() -> None:
    for element_id, quote in [
        ("257", "I've been throwing up."),
        ("405", "My daughter has been having a seizure for over half an hour!"),
    ]:
        assert _one(element_id, quote) == (VerifiedPair(element_id=element_id, quote=quote),)


def test_a_shared_word_no_longer_lets_an_indicator_through() -> None:
    # "rash" is shared with "Petechial rash", but nothing says the spots stay when pressed (spot check pair 5)
    assert _one("852.2", "She has an itchy rash with red spots on her hands and feet.") == ()


def test_no_indicator_is_shown_while_indicators_are_off() -> None:
    rows = _dev_rows()
    assert [r["row"] for r in rows if _one(r["element_id"], r["quote"])] == []


def test_an_enabled_indicator_whose_rule_is_met_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(summary_evidence, "ENABLED_INDICATORS", frozenset({"Altered level of consciousness (GCS 10 - 13)"}))
    quote = "I feel really muddled right now."
    assert _one("257.5", quote) == (VerifiedPair(element_id="257.5", quote=quote),)


def test_a_repeated_element_gives_one_pair() -> None:
    pairs = [
        VerifiedPair(element_id="257", quote="I've been throwing up."),
        VerifiedPair(element_id="257", quote="He keeps throwing up."),
    ]
    assert refine(pairs, E) == (pairs[0],)


def test_the_cap_is_three_pairs() -> None:
    pairs = [VerifiedPair(element_id=eid, quote="I've been throwing up.") for eid in ("257", "254", "405", "610")]
    assert len(refine(pairs, E)) == 3


def test_a_quote_of_only_short_words_does_not_crash() -> None:
    assert _one("257.2", "I am so ok") == ()


def _dev_rows() -> list[dict]:
    return json.loads((Path(__file__).parent.parent / "fixtures" / "summary_indicator_dev_labels.json").read_text())


def test_the_development_labels_still_hold_for_the_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    """A regression check only: the rules were written while looking at these rows, so passing says
    nothing about new conversations. The rules are switched on here; in the product they are off."""
    monkeypatch.setattr(summary_evidence, "ENABLED_INDICATORS", frozenset(summary_evidence.RULE_NAMES))
    rows = _dev_rows()
    wrong = [
        f"{r['row']} labelled {r['label']}" for r in rows
        if bool(_one(r["element_id"], r["quote"])) != (r["label"] == "show")
    ]
    assert len(rows) == 47 and wrong == []


def test_empty_input_gives_empty_tuple() -> None:
    assert refine([], E) == ()


def test_real_emergency_wording_is_not_mistaken_for_a_denial() -> None:
    cases = [
        ("404", "I have never had a headache this bad"),
        ("651", "My baby is not breathing"),
        ("254", "I've not stopped having diarrhea"),
        ("003", "No, but the chest pain is spreading to my arm."),
        ("404", "the headache started before lunch and is the worst ever"),
    ]
    for element_id, quote in cases:
        assert _one(element_id, quote) == (VerifiedPair(element_id=element_id, quote=quote),), quote
