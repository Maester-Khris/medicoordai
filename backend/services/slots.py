"""The closed table of tappable questions. Pure: no framework, no config.

One dict is the only source of option ids, labels and canned texts; the agent, the route and
the tests all read it, so a tap can be validated without trusting the client."""
import re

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


_QUOTES = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "\u202f": " ", "\u00a0": " "})
_BAND_LIST = re.compile(r"\bmild,\s*moderate,?\s+or\s+severe\b")
_LEAD = r"^(?:(?:and|so|okay|ok|thanks|well),?\s+)?"
# When or how the symptom started ("when did ... start/begin/happen/first notice", "how did it start", "since when", "how long ago").
_ONSET = re.compile(
    _LEAD + r"(?:when did\b.{0,40}\b(?:start|begin|begun|happen|occur|first notice)\b"
    r"|how did (?:it|this) (?:start|begin)\b|since when\b|how long ago\b)"
)
# Ongoing duration ("how long has/have/had ..."), excluding ability or past episode length ("how long can/did").
_DURATION = re.compile(_LEAD + r"how long (?:has|have|had)\b")
# Pain or symptom severity by band word, present-tense "how bad/severe/intense/strong", scale, rating, or pain level.
_PAIN_BAND = re.compile(
    r"\b(?:mild|moderate|severe|on a scale|pain level|pain intensity)\b|"
    + _LEAD
    + r"(?:how (?:bad|severe|intense|strong) (?:is|are|does|do)\b|how would you rate\b)"
)


def _question_sentence(text: str) -> str | None:
    norm = text.translate(_QUOTES).casefold().strip()
    if not has_single_question(norm):
        return None
    seg = next((s.strip() for s in re.split(r"[.!]", norm) if "?" in s), "")
    q = seg[: seg.index("?") + 1].strip()
    if not q or len(q) > 200:
        return None
    cleaned = _BAND_LIST.sub("", q)
    return None if (" and " in cleaned or " or " in cleaned) else q


def is_single_clause_question(text: str) -> bool:
    """Shared vetting of a question's text for both the model path and the rule, so the guard lives in one place."""
    return _question_sentence(text) is not None


def classify_question(text: str) -> str | None:
    """Deterministic fallback mapping a follow-up question to a tap slot when the model omits ask_slot.
    Precision beats recall because a mismatched button misleads the patient while a missed one leaves free text open."""
    q = _question_sentence(text)
    if q is None:
        return None
    for slot_type, pattern in (("onset", _ONSET), ("duration", _DURATION), ("pain_band", _PAIN_BAND)):
        if pattern.search(q):
            return slot_type
    return None
