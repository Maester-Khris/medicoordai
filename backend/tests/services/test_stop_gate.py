"""T3 of the model-driven loop: the pure rule code applies to a stop proposed by the model. The probe is optional;
the screen and the three basics must be covered (answered or declined) unless a cap is reached."""
import pytest

from services.triage_state import StopVerdict, required_items, stop_gate, verify_facts

TEXTS = ["No none of that. It is for my child, who is 2. Three days now. It is severe."]
SCREEN = {"item_id": "u:screen", "status": "answered", "quote": "No none of that"}
WHO = {"item_id": "b:who", "status": "answered", "quote": "for my child, who is 2"}
DURATION = {"item_id": "b:duration", "status": "answered", "quote": "Three days now"}
SEVERITY = {"item_id": "b:severity", "status": "answered", "quote": "It is severe"}


def _verdict(facts: list[dict], capped: bool = False) -> StopVerdict:
    return stop_gate(verify_facts({"facts": facts}, TEXTS), required_items(None), capped)


def test_nothing_known_keeps_the_screen_open() -> None:
    assert _verdict([]) == StopVerdict(False, "screen_open")


def test_one_sign_known_is_not_the_whole_screen() -> None:
    known = verify_facts([], TEXTS, regex_categories=["chest_pain"])
    assert stop_gate(known, required_items(None), False) == StopVerdict(False, "screen_open")


def test_screen_covered_but_a_basic_open() -> None:
    assert _verdict([SCREEN, WHO, DURATION]) == StopVerdict(False, "basics_open")


def test_screen_and_basics_covered_accepts_without_the_probe() -> None:
    assert _verdict([SCREEN, WHO, DURATION, SEVERITY]) == StopVerdict(True, "accepted")


def test_a_declined_screen_and_basics_count_as_covered() -> None:
    declined = [{"item_id": i, "status": "declined", "quote": "none of that"} for i in ("u:screen", "b:who", "b:duration", "b:severity")]
    assert _verdict(declined) == StopVerdict(True, "accepted")


@pytest.mark.parametrize("facts", [[], [SCREEN]])
def test_a_cap_accepts_whatever_is_open(facts: list[dict]) -> None:
    assert _verdict(facts, capped=True) == StopVerdict(True, "cap")
