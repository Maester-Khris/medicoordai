"""The closed table of tappable questions. Pure: no framework, no config.

One dict is the only source of option ids, labels and canned texts; the agent, the route and
the tests all read it, so a tap can be validated without trusting the client."""
from models import AnswerOption, AnswerQuestion, TappedAnswer

# slot type -> (id, label, canned text) in display order. This table is the single source of
# ids, labels and canned texts. yes_no_unsure is retired (never shipped; open questions are
# what the models ask; kept allowed in the database check only).
_SLOTS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "pain_band": (
        ("mild", "Mild", "It's mild."),
        ("moderate", "Moderate", "It's moderate."),
        ("severe", "Severe", "It's severe."),
        ("worst", "Worst I've had", "It's the worst I've ever had."),
    ),
    "duration": (
        ("under_hour", "Under an hour", "Less than an hour."),
        ("few_hours", "A few hours", "A few hours."),
        ("about_day", "About a day", "About a day."),
        ("few_days", "A few days", "A few days."),
        ("week_plus", "A week or more", "A week or more."),
    ),
    "onset": (
        ("just_now", "Just now", "It just started."),
        ("today", "Earlier today", "Earlier today."),
        ("yesterday", "Yesterday", "Yesterday."),
        ("few_days_ago", "A few days ago", "A few days ago."),
        ("over_week", "Over a week ago", "More than a week ago."),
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
