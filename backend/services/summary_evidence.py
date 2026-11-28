"""
Written evidence rules: may the summary show an indicator next to this quote?

Pure, quote only. ALL INDICATORS ARE OFF (ENABLED_INDICATORS is empty, owner decision 2026-11-26): the
rules below still showed wrong pairings on wordings they were not written for, because phrases miss who a
sentence is about, why and when. They are kept for experiments. Enable a name only after it passes unseen
cases written by someone who has not seen the rules. These are text rules, not clinical definitions.

Known gap: a rule cannot tell who a sentence is about ("my mum is on chemotherapy").
"""
from __future__ import annotations

import re
from collections.abc import Callable

# A comma does not end a sentence here: "he isn't confused, disoriented or hard to wake" denies all three.
_SENTENCE_BREAK = re.compile(r"[;!?]|\.(?!\d)|\bbut\b")
_APOSTROPHES = re.compile("['\u2019\u2018\u02bc`\u00b4]")
# A denial right after the phrase: "confused, not at all", "fever free".
_DENIED_AFTER = re.compile(r" (?:\w+ )?(?:free\b|not really\b|not at all\b)")

# Apostrophes are already removed when these are compared.
NEGATION_CUES = frozenset({
    "no", "not", "never", "denies", "denied", "without", "none",
    "havent", "hasnt", "dont", "doesnt", "didnt", "isnt", "wasnt",
})
_EVIDENCE_DENIALS = NEGATION_CUES | {
    "cant", "cannot", "wont", "wouldnt", "arent", "werent", "aint", "neither", "nor", "nothing",
}

# Anywhere in the quote: a past, resolved or hypothetical statement shows nothing. So does a question.
_PAST_OR_HYPOTHETICAL = re.compile(
    r"\b(earlier|ago|was|were|seemed|at first|when i first|yesterday|last (?:night|week|month)|used to|previously"
    r"|history of|(?:fine|okay|ok|better|awake) now|back to normal|much better|stopped"
    r"|if|may|might|could|worry|worrying|worried|afraid|scared|concerned|in case)\b"
)


def tokens(text: str) -> list[str]:
    # Apostrophes of every shape are removed, so a contraction stays one word and its denial is seen.
    return re.findall(r"[a-z0-9]+", _APOSTROPHES.sub("", text.lower()))


def clean_indicator(indicator: str) -> str:
    """Strip a leading level digit ("1 Shock" -> "Shock"): a raw artifact of the source data."""
    return re.sub(r"^\d+\s+", "", indicator)


def _states(quote: str, pattern: str) -> bool:
    """True when a sentence contains the phrase with no denial word anywhere before it, or right after it.

    Words inside the phrase ("wont wake") are part of the evidence, not a denial."""
    for sentence in _SENTENCE_BREAK.split(quote.lower()):
        text = " ".join(tokens(sentence))
        for match in re.finditer(rf"\b(?:{pattern})\b", text):
            denied_before = _EVIDENCE_DENIALS.intersection(text[:match.start()].split())
            if not denied_before and not _DENIED_AFTER.match(text, match.end()):
                return True
    return False


def _all_of(*patterns: str) -> Callable[[str], bool]:
    return lambda quote: all(_states(quote, pattern) for pattern in patterns)


def _at_least(count: int, *patterns: str) -> Callable[[str], bool]:
    return lambda quote: sum(_states(quote, pattern) for pattern in patterns) >= count


_NUMBER_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
_SEVERE_FROM = 8


_SCALE = re.compile(r"\b(?:out of (?:10|ten)|(?:0|1|zero|one) to (?:10|ten))\b")
_SEVERE_RATING = r"(?:8|9|10|eight|nine|ten) out of (?:10|ten)"
_LOWER_RATINGS = frozenset(
    [str(n) for n in range(_SEVERE_FROM)] + list(_NUMBER_WORDS[:_SEVERE_FROM])
)


def _severe_pain(quote: str) -> bool:
    """A stated 8-10 out of 10, and no other number of 7 or lower anywhere: "9 out of 10, 3 now" is hidden."""
    # "9/10" is written out first: the tokeniser drops the slash.
    spelled = re.sub(r"/\s*10\b", " out of 10", quote)
    rest = _SCALE.sub(" ", " ".join(tokens(spelled)))
    return (
        _states(spelled, "pain")
        and _states(spelled, _SEVERE_RATING)
        and not _LOWER_RATINGS.intersection(rest.split())
    )


_PASSING_OUT = r"(?:pass|passing|passed) out|collaps\w*"
_RULES: dict[str, Callable[[str], bool]] = {
    "Shock": _at_least(
        2,
        r"clammy|cold skin|skin (?:is |feels )?(?:very )?cold",
        _PASSING_OUT,
        r"(?:weak|faint) pulse|pulse (?:is |feels )?(?:quick and |fast and )?(?:very |really )?(?:weak|faint)",
    ),
    "Hemodynamic compromise": _all_of(
        r"(?:racing|pounding) heart|heart (?:is |has been )?(?:racing|pounding)",
        r"(?:nearly|almost) (?:pass|passing|passed) out|faint(?:ing|ed)|feel(?:ing)? faint"
        r"|dizzy (?:when|on|every time) (?:i )?(?:stand|standing|get up)",
    ),
    "Fever, immunocompromised": _all_of(
        r"(?<!hay )fever",  # a bare or stated temperature is not enough: no temperature thresholds
        r"chemo|chemotherapy|(?:organ|kidney|liver|heart|lung) transplant|immunosuppress\w*"
        r"|immunocompromised|weak(?:ened)? immune|immune system (?:is )?weak(?:ened)?",
    ),
    "Altered level of consciousness (GCS 10 - 13)": _all_of(
        r"confused(?! about| by| why| whether| which)|muddled|disoriented"
        r"|(?:doesnt|dont) know (?:what day it is|where (?:he|she|i|they) (?:is|am|are))"
        r"|very drowsy|hard to wake|dozing off mid sentence",
    ),
    "Unconscious (GCS 3-9)": _all_of(
        r"(?:wont|wouldnt) (?:be )?(?:wake|woken)|(?:cant|cannot) wake (?:him|her|them|my \w+)"
        r"|unresponsive|not responding(?! to)",
    ),
    "Acute central severe pain (8-10)": _severe_pain,
    "Bleeding disorder (life or limb threatening bleed)": _all_of(
        # the heavy word must belong to the bleeding: "blood sugar" and "gave blood today ... rain pouring" do not
        r"(?:blood(?! sugar| pressure)|bleeding) (?:is |has been |keeps |just )?(?:pouring|gushing|soaking|soaked)"
        r"|(?:pouring|gushing) (?:with )?blood",
        r"wont stop|will not stop|not stopping|every few minutes",
    ),
    "Severe respiratory distress": _all_of(
        r"one or two words at a time|(?:cant|cannot) (?:speak|talk) in full sentences|fighting for every breath",
    ),
}


RULE_NAMES = tuple(_RULES)
ENABLED_INDICATORS: frozenset[str] = frozenset()


def states_indicator(indicator: str, quote: str) -> bool:
    """May the summary show this indicator next to this quote? Only if it is enabled and its rule is met."""
    return clean_indicator(indicator) in ENABLED_INDICATORS and quote_meets_rule(indicator, quote)


def quote_meets_rule(indicator: str, quote: str) -> bool:
    """True only when this indicator has a rule and the quote states all of it, now and as a fact."""
    rule = _RULES.get(clean_indicator(indicator))
    if rule is None or "?" in quote or _PAST_OR_HYPOTHETICAL.search(" ".join(tokens(quote))):
        return False
    return rule(quote)
