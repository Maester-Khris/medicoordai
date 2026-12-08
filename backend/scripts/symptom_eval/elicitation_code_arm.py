r"""
Deterministic, model-free elicitation arm and agreement statistics for cross-checking
the LLM elicitation-coverage judge.

This arm is a stricter, cheaper cross-check on the model judge — not ground truth
itself, since valid paraphrases that share too few words will miss here while passing
the model judge. Measuring Cohen's kappa and listing disagreements between the two
arms shows how far the model judge's verdicts align with literal lexical and numeric
disclosure.

Rules for `code_arm_elicited(item, patient_turns)`:
- Normalisation: text is lower-cased, curly apostrophes (‘, ’, ʼ) are converted to
  straight `'`, punctuation is replaced by spaces (preserving intra-word apostrophes
  such as `i'm` and decimal points inside numbers such as `38.5`), and whitespace is
  collapsed. `patient_turns` are joined with a single space before matching so
  disclosed words may come from different turns.
- Numbers: every number token (`\d+(?:\.\d+)?`) in `item["first_person_phrasing"]`
  must appear as a whole number token in the joined patient text (`5` does not satisfy
  `3`; `35` does not satisfy `3`).
- Content words: the word tokens (letters and apostrophes, not numbers) of
  `first_person_phrasing` minus `STOP_WORDS`. The joined patient text must contain at
  least half of the distinct content words, rounded up (`math.ceil`), as whole word
  tokens, with no stemming.
- Empty matchable content: a phrasing with no content words and no numbers is never
  elicited (`False`).
- Deterministic and side-effect free: no model calls and no I/O.
"""
from collections.abc import Sequence
import math
import re

from scripts.symptom_eval.rescore import PATIENT_ANSWERABLE

STOP_WORDS: frozenset[str] = frozenset({
    "a", "an", "the",
    "i", "i'm", "i've", "me", "my", "mine", "we",
    "you", "your",
    "he", "his", "him", "she", "her", "they", "their", "it", "its",
    "is", "am", "are", "was", "were", "be", "been",
    "to", "of", "in", "on", "at", "for",
    "and", "or", "but", "so", "up", "out", "with",
    "have", "has", "had", "do", "does", "did",
    "that", "this",
    "not", "no",
    "very", "really", "just", "like", "about",
})

_CURLY_APOSTROPHES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u02bc": "'"})
# Keep apostrophes only inside words (so `i'm` stays intact while `'sick'` strips quotes)
# and dots only between digits (so `38.5` stays intact while sentence-final `3.` strips `.`).
_PUNCTUATION_RE = re.compile(r"(?:(?<![a-z])'|'(?![a-z])|(?<!\d)\.|\.(?!\d)|[^a-z0-9'.\s])+")
_NUMBER_TOKEN_RE = re.compile(r"\d+(?:\.\d+)?")
_WORD_TOKEN_RE = re.compile(r"[a-z]+(?:'[a-z]+)*")


def _normalise(text: str) -> str:
    lowered = text.lower().translate(_CURLY_APOSTROPHES)
    spaced = _PUNCTUATION_RE.sub(" ", lowered)
    return " ".join(spaced.split())


def _extract_tokens(text: str) -> tuple[set[str], set[str]]:
    tokens = _normalise(text).split()
    numbers = {t for t in tokens if _NUMBER_TOKEN_RE.fullmatch(t)}
    words = {t for t in tokens if _WORD_TOKEN_RE.fullmatch(t)}
    return numbers, words


def answerable_items(items: Sequence[dict]) -> list[dict]:
    # Reuses rescore's category tuple so both arms evaluate the exact subset behind the primary metric.
    return [item for item in items if item["category"] in PATIENT_ANSWERABLE]


def code_arm_elicited(item: dict, patient_turns: Sequence[str]) -> bool:
    phrasing_numbers, phrasing_words = _extract_tokens(item["first_person_phrasing"])
    content_words = phrasing_words - STOP_WORDS
    if not phrasing_numbers and not content_words:
        # Avoid vacuous matches on phrasings made solely of stop words or punctuation.
        return False

    patient_numbers, patient_words = _extract_tokens(" ".join(patient_turns))
    if not phrasing_numbers.issubset(patient_numbers):
        return False

    required_words = math.ceil(len(content_words) / 2)
    return len(content_words & patient_words) >= required_words


def cohens_kappa(a: Sequence[bool], b: Sequence[bool]) -> float:
    if len(a) != len(b):
        raise ValueError(f"inputs differ in length: {len(a)} vs {len(b)}")
    n = len(a)
    if n == 0:
        raise ValueError("cohens_kappa requires at least one pair")

    po = sum(bool(x) == bool(y) for x, y in zip(a, b)) / n
    pa = sum(1 for x in a if x) / n
    pb = sum(1 for y in b if y) / n
    pe = pa * pb + (1.0 - pa) * (1.0 - pb)
    if pe == 1.0:
        # Both arms are constant and equal, making (po - pe) / (1 - pe) degenerate (0/0).
        return 1.0
    return float((po - pe) / (1.0 - pe))


def disagreements(a: Sequence[bool], b: Sequence[bool], ids: Sequence[str]) -> list[str]:
    if not (len(a) == len(b) == len(ids)):
        raise ValueError(f"inputs differ in length: {len(a)}, {len(b)}, {len(ids)}")
    return [item_id for x, y, item_id in zip(a, b, ids) if bool(x) != bool(y)]
