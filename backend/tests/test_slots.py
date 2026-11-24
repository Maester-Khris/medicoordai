import pytest

from models import TappedAnswer
from services.slots import ACTIVE_SLOT_TYPES, build_question, has_single_question, is_single_clause_question, is_valid_tap

# slot -> (id, label, canned text) in display order: the table of the tap-answer spec, section 1
EXPECTED = {
    "pain_band": [("mild", "Mild", "It's mild."), ("moderate", "Moderate", "It's moderate."),
                  ("severe", "Severe", "It's severe."), ("worst", "Worst I've had", "It's the worst I've ever had.")],
    "duration": [("under_hour", "Under an hour", "Less than an hour."), ("few_hours", "A few hours", "A few hours."),
                 ("about_day", "About a day", "About a day."), ("few_days", "A few days", "A few days."),
                 ("week_plus", "A week or more", "A week or more.")],
    "onset": [("just_now", "Just now", "It just started."), ("today", "Earlier today", "Earlier today."),
              ("yesterday", "Yesterday", "Yesterday."), ("few_days_ago", "A few days ago", "A few days ago."),
              ("over_week", "Over a week ago", "More than a week ago.")],
}
ALL_TAPS = [(slot, i, text) for slot, rows in EXPECTED.items() for i, _, text in rows]


def test_the_active_slot_types_are_the_three_tap_slots() -> None:
    assert ACTIVE_SLOT_TYPES == ("pain_band", "duration", "onset")


@pytest.mark.parametrize("slot", list(EXPECTED))
def test_each_slot_lists_its_options_in_display_order(slot: str) -> None:
    question = build_question(slot)
    assert question is not None and question.slot_type == slot
    assert [(o.id, o.label, o.text) for o in question.options] == EXPECTED[slot]


@pytest.mark.parametrize("slot", list(EXPECTED))
def test_option_ids_are_unique_within_a_slot(slot: str) -> None:
    ids = [i for i, _, _ in EXPECTED[slot]]
    assert [o.id for o in build_question(slot).options] == ids and len(set(ids)) == len(ids)


@pytest.mark.parametrize("slot", ["yes_no_unsure", "", "bogus"])
def test_the_retired_and_unknown_slot_types_give_no_question(slot: str) -> None:
    assert build_question(slot) is None


@pytest.mark.parametrize(("slot", "option_id", "text"), ALL_TAPS)
def test_a_tap_of_every_option_is_valid_with_its_canned_text(slot: str, option_id: str, text: str) -> None:
    assert is_valid_tap(TappedAnswer(slot_type=slot, option_id=option_id), text) is True


@pytest.mark.parametrize(
    ("slot", "option_id", "content"),
    [("duration", "mild", "It's mild."),            # option id of another slot
     ("duration", "few_days", "A few hours."),       # canned text of another option
     ("duration", "few_days", "A few days"),         # not the exact text
     ("onset", "yesterday", "yesterday."),           # case differs
     ("onset", "maybe", "Yesterday.")],              # unknown option
)
def test_a_tap_that_does_not_match_the_table_is_invalid(slot: str, option_id: str, content: str) -> None:
    assert is_valid_tap(TappedAnswer.model_construct(slot_type=slot, option_id=option_id), content) is False


def test_the_retired_slot_never_validates() -> None:
    answer = TappedAnswer.model_construct(slot_type="yes_no_unsure", option_id="yes")
    assert is_valid_tap(answer, "Yes.") is False


@pytest.mark.parametrize(
    ("text", "expected"),
    [("Does it hurt when you breathe in?", True), ("Fever? Cough?", False), ("I see.", False), ("", False)],
)
def test_has_single_question_means_exactly_one_question_mark(text: str, expected: bool) -> None:
    assert has_single_question(text) is expected


@pytest.mark.parametrize(("text", "expected"), [
    ("How long has it been bleeding?", True),
    ("I'm so sorry, that sounds scary and painful. How long has it been bleeding?", True),   # only the question sentence counts
    ("How bad is the pain right now: mild, moderate, or severe?", True),                      # the band list may contain "or"
    ("How long has she had the fever and been pulling at her ear?", False),                    # compound
    ("Is it mild or does it come and go?", False),                                             # "or" outside the band list
    ("Fever? Cough?", False),                                                                  # two questions
    ("I see.", False),
    ("", False),
    ("How long has it been bleeding" + " really" * 40 + "?", False),                           # over 200 characters
])
def test_is_single_clause_question_vets_the_question_text(text: str, expected: bool) -> None:
    assert is_single_clause_question(text) is expected
