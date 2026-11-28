"""Deterministic verification of model-proposed patient quotes and CTAS elements."""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from pydantic import BaseModel, ConfigDict, ValidationError

from services.triage_eval import _MARKUP_TAG

FAILED_CHECKS: tuple[str, ...] = (
    "unparseable",
    "oversize",
    "quote_not_found",
    "quote_size",
    "too_many_pairs",
    "duplicate_quote",
    "markup_or_url",
    "id_not_in_set",
    "id_not_offered",
    "severity_mismatch",
    "below_floor",
)

_MIN_QUOTE_WORDS = 3
_MAX_QUOTE_WORDS = 25
_MAX_PAIRS = 3
_URL_PREFIXES = ("http://", "https://", "www.")
_FENCE_RE = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?\s*```$", re.DOTALL | re.IGNORECASE)
_CHAR_MAP = str.maketrans({
    "\u2018": "'",
    "\u2019": "'",
    "\u201a": "'",
    "\u201b": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u201e": '"',
    "\u201f": '"',
    "\u2013": "-",
    "\u2014": "-",
})


class RawPair(BaseModel):
    """A single model-proposed quote and CTAS element ID before verification."""

    model_config = ConfigDict(extra="ignore")

    quote: str
    element_id: str


class ModelOutput(BaseModel):
    """Parsed structure of the situation-summary model proposal."""

    model_config = ConfigDict(extra="ignore")

    evidence: list[RawPair]
    severity: str


@dataclass(frozen=True)
class VerifiedPair:
    """A verified quote carrying the patient's exact original characters."""

    element_id: str
    quote: str


@dataclass(frozen=True)
class CheckResult:
    """Outcome of running the deterministic checks on a ModelOutput."""

    ok: bool
    failed_check: str | None
    pairs: tuple[VerifiedPair, ...]


def _fail(check_name: str) -> CheckResult:
    return CheckResult(ok=False, failed_check=check_name, pairs=())


def parse_output(raw: str) -> ModelOutput | None:
    """Parse raw model text (optionally wrapped in one markdown fence) into ModelOutput."""
    text = raw.strip()
    if not text:
        return None
    fence_match = _FENCE_RE.match(text)
    if fence_match is not None:
        text = fence_match.group(1).strip()
    try:
        parsed = json.loads(text)
    except ValueError:
        return None
    if not isinstance(parsed, dict):
        return None
    try:
        return ModelOutput.model_validate(parsed)
    except ValidationError:
        return None


def _normalise_with_spans(text: str) -> tuple[str, list[tuple[int, int]]]:
    """Normalise text for quote matching while mapping each char back to its original slice."""
    chars: list[str] = []
    spans: list[tuple[int, int]] = []
    for idx, orig_char in enumerate(text):
        folded = unicodedata.normalize("NFKC", orig_char).casefold().translate(_CHAR_MAP)
        for ch in folded:
            if ch.isspace():
                if not chars:
                    continue
                if chars[-1] == " ":
                    spans[-1] = (spans[-1][0], idx + 1)
                else:
                    chars.append(" ")
                    spans.append((idx, idx + 1))
            else:
                chars.append(ch)
                spans.append((idx, idx + 1))
    if chars and chars[-1] == " ":
        chars.pop()
        spans.pop()
    return "".join(chars), spans


def _find_original_quote(norm_quote: str, user_texts: Sequence[str]) -> str | None:
    """Return the patient's original slice from the first message matching norm_quote."""
    if not norm_quote:
        return None
    for message in user_texts:
        norm_msg, spans = _normalise_with_spans(message)
        pos = norm_msg.find(norm_quote)
        while pos != -1:
            # whole words only: "hest pain" must not verify against "chest pain"
            if _on_word_boundary(norm_msg, pos, pos + len(norm_quote)):
                start = spans[pos][0]
                end = spans[pos + len(norm_quote) - 1][1]
                return message[start:end]
            pos = norm_msg.find(norm_quote, pos + 1)
    return None


def _on_word_boundary(text: str, start: int, end: int) -> bool:
    before_ok = start == 0 or not text[start - 1].isalnum() or not text[start].isalnum()
    after_ok = end == len(text) or not text[end].isalnum() or not text[end - 1].isalnum()
    return before_ok and after_ok


def _has_valid_word_count(quote: str) -> bool:
    word_count = len(quote.split())
    return _MIN_QUOTE_WORDS <= word_count <= _MAX_QUOTE_WORDS


def _has_markup_or_url(quote: str) -> bool:
    if _MARKUP_TAG.search(quote):
        return True
    lowered = quote.lower()
    return any(prefix in lowered for prefix in _URL_PREFIXES)


def verify(
    output: ModelOutput,
    user_texts: Sequence[str],
    valid_ids: Collection[str],
    offered_ids: Collection[str],
    decided_severity: str,
    floor_active: bool,
) -> CheckResult:
    """Run all deterministic checks in contract order, stopping at the first failure."""
    verified_pairs: list[VerifiedPair] = []
    normalised_quotes: list[str] = []

    for pair in output.evidence:
        norm_quote, _ = _normalise_with_spans(pair.quote)
        original_slice = _find_original_quote(norm_quote, user_texts)
        if original_slice is None:
            return _fail("quote_not_found")
        if not _has_valid_word_count(pair.quote):
            return _fail("quote_size")
        if _has_markup_or_url(pair.quote):
            return _fail("markup_or_url")
        verified_pairs.append(VerifiedPair(element_id=pair.element_id, quote=original_slice))
        normalised_quotes.append(norm_quote)

    if len(verified_pairs) > _MAX_PAIRS:
        return _fail("too_many_pairs")
    if len(set(normalised_quotes)) != len(normalised_quotes):
        return _fail("duplicate_quote")

    for pair in output.evidence:
        if pair.element_id not in valid_ids:
            return _fail("id_not_in_set")
    for pair in output.evidence:
        if pair.element_id not in offered_ids:
            return _fail("id_not_offered")

    if output.severity != decided_severity:
        return _fail("severity_mismatch")
    if floor_active and decided_severity != "emergent":
        return _fail("below_floor")

    return CheckResult(ok=True, failed_check=None, pairs=tuple(verified_pairs))
