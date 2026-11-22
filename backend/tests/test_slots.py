import pytest

from models import TappedAnswer
from services.slots import build_question, has_single_question, is_valid_tap


def test_yes_no_unsure_options_come_in_order_with_canned_texts() -> None:
    question = build_question("yes_no_unsure")
    assert question is not None
    assert [(o.id, o.label, o.text) for o in question.options] == [
        ("yes", "Yes", "Yes."),
        ("no", "No", "No."),
        ("unsure", "Not sure", "I'm not sure."),
    ]


@pytest.mark.parametrize("slot", ["pain_band", "onset", "duration", "", "bogus"])
def test_reserved_and_unknown_slot_types_give_no_question(slot: str) -> None:
    assert build_question(slot) is None


@pytest.mark.parametrize(
    ("option_id", "content", "expected"),
    [("yes", "Yes.", True), ("unsure", "I'm not sure.", True), ("yes", "Yes", False),
     ("maybe", "Yes.", False), ("yes", "No.", False)],
)
def test_is_valid_tap_needs_a_known_option_and_its_exact_text(option_id: str, content: str, expected: bool) -> None:
    answer = TappedAnswer(slot_type="yes_no_unsure", option_id=option_id)
    assert is_valid_tap(answer, content) is expected


def test_a_reserved_slot_never_validates() -> None:
    answer = TappedAnswer.model_construct(slot_type="pain_band", option_id="yes")
    assert is_valid_tap(answer, "Yes.") is False


@pytest.mark.parametrize(
    ("text", "expected"),
    [("Does it hurt when you breathe in?", True), ("Fever? Cough?", False), ("I see.", False), ("", False)],
)
def test_has_single_question_means_exactly_one_question_mark(text: str, expected: bool) -> None:
    assert has_single_question(text) is expected
