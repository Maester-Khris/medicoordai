"""T1 of the model-driven loop: a compact, ids-only line telling the model which checklist items are done, open or
declined. Pure function of the verified facts; it never carries patient text."""
from services.red_flags import RED_FLAG_PATTERNS
from services.triage_state import RequiredItem, required_items, state_line, verify_facts

TEXTS = ["No none of that. It is for my child, who is 2. Three days now. Not sure about the pain."]
EMPTY = "done: -; open: u:screen b:who b:duration b:severity m:probe; declined: -"


def _known(facts: list[dict], regex: list[str] | None = None):
    return verify_facts({"facts": facts}, TEXTS, regex_categories=regex or [])


def test_nothing_known_lists_everything_open_with_the_screen_as_one_id() -> None:
    assert state_line(_known([]), required_items(None)) == EMPTY


def test_a_covered_screen_and_one_basic() -> None:
    known = _known([
        {"item_id": "u:screen", "status": "answered", "quote": "No none of that"},
        {"item_id": "b:who", "status": "answered", "quote": "for my child, who is 2"},
    ])
    assert state_line(known, required_items(None)) == "done: u:screen b:who; open: b:duration b:severity m:probe; declined: -"


def test_a_declined_screen_is_shown_as_declined_not_done() -> None:
    known = _known([{"item_id": "u:screen", "status": "declined", "quote": "Not sure about the pain"}])
    line = state_line(known, required_items(None))
    assert line == "done: -; open: b:who b:duration b:severity m:probe; declined: u:screen"


def test_one_sign_known_splits_the_screen_into_single_sign_ids() -> None:
    known = _known([], regex=["chest_pain"])
    line = state_line(known, required_items(None))
    done, open_, declined = line.split("; ")
    assert "u:screen" not in line
    assert done == "done: u:chest_pain"
    assert "u:chest_pain" not in open_ and all(f"u:{c}" in open_ for c in RED_FLAG_PATTERNS if c != "chest_pain")


def test_everything_covered_has_empty_open_and_declined() -> None:
    known = _known([
        {"item_id": "u:screen", "status": "answered", "quote": "No none of that"},
        {"item_id": "b:who", "status": "answered", "quote": "for my child, who is 2"},
        {"item_id": "b:duration", "status": "answered", "quote": "Three days now"},
        {"item_id": "b:severity", "status": "declined", "quote": "Not sure about the pain"},
        {"item_id": "m:probe", "status": "answered", "quote": "No none of that"},
    ])
    assert state_line(known, required_items(None)) == "done: u:screen b:who b:duration m:probe; open: -; declined: b:severity"


def test_a_complaint_item_id_is_listed_in_checklist_order() -> None:
    required = (*required_items(None)[:-1], RequiredItem("c:X:0", "Any blood?", "complaint", 1), required_items(None)[-1])
    line = state_line(_known([]), required)
    assert line.index("c:X:0") < line.index("m:probe")


def test_the_line_never_carries_patient_text_and_stays_short() -> None:
    known = _known([{"item_id": "b:who", "status": "answered", "quote": "for my child, who is 2"}], regex=["chest_pain", "seizure"])
    line = state_line(known, required_items(None))
    assert "child" not in line and "quote" not in line
    assert len(line) < 200
