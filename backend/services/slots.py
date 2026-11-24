"""The closed table of tappable questions. Pure: no framework, no config.

One dict is the only source of option ids, labels and canned texts; the agent, the route and
the tests all read it, so a tap can be validated without trusting the client."""
from models import AnswerOption, AnswerQuestion, TappedAnswer

# slot type -> (id, label, canned text) in display order. pain_band, onset and duration are
# reserved names and stay out of the table until their UI exists.
_SLOTS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "yes_no_unsure": (
        ("yes", "Yes", "Yes."),
        ("no", "No", "No."),
        ("unsure", "Not sure", "I'm not sure."),
    ),
}

ACTIVE_SLOT_TYPES: tuple[str, ...] = tuple(_SLOTS)


def build_question(slot_type: str) -> AnswerQuestion | None:
    rows = _SLOTS.get(slot_type)
    if rows is None:
        return None
    return AnswerQuestion.model_construct(
        slot_type=slot_type,
        options=[AnswerOption(id=i, label=label, text=text) for i, label, text in rows],
    )


def is_valid_tap(answer: TappedAnswer, content: str) -> bool:
    """True only when the option exists in the slot's table and `content` is its canned text."""
    return any(i == answer.option_id and text == content for i, _, text in _SLOTS.get(answer.slot_type, ()))


def has_single_question(text: str) -> bool:
    return text.count("?") == 1


MAX_QUESTION_CHARS = 300


def tool_question(raw: object) -> str | None:
    """The question a model put inside its ask_slot call, or None when it is not safe to show: it must be a
    string, short, and hold exactly one question mark (the same rule as the message text)."""
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    return text if text and len(text) <= MAX_QUESTION_CHARS and has_single_question(text) else None
