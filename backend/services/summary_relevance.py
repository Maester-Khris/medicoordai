"""
Relevance guard for the situation summary: pure checks that run after the quotes are verified.

`verify` proves a quote is really in the patient's words and the element id is valid; it cannot tell
whether the pairing makes sense. This module removes the pairings a patient could read as wrong:
a quote that denies anything, or mentions the symptom only as history, is dropped, as is a complaint that
must never be named to a patient and every indicator that
services.summary_evidence does not allow (today: all of them). It is not moved to its parent complaint: nothing checks that the
quote is about that complaint. Showing less never misleads, so every doubt resolves toward dropping.
"""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from services.ctas_elements import Element
from services.summary_checks import VerifiedPair
from services.summary_evidence import NEGATION_CUES, states_indicator, tokens

_MAX_PAIRS = 3
_CUE_WINDOW = 4
_STEM_LENGTH = 5
# Naming these to a patient can alarm or read as a diagnosis, whatever the quote says: both cardiac arrests,
# respiratory arrest, and "Depression / Suicidal / Deliberate self harm".
_NEVER_SHOWN = frozenset({"001", "002", "351", "652"})
_MIN_WORD_LENGTH = 4

# "not breathing", "not stopped": the negated word is itself the symptom, so the cue is no denial.
_LOST_FUNCTION = frozenset({"breathing", "breathe", "responding", "responsive", "waking", "moving", "conscious", "stopped", "stop"})
# "never had a headache this bad" states a severe symptom, not its absence.
_INTENSIFIERS = frozenset({"this", "worst", "worse", "ever"})
# Phrases match inside the window around the element's word; a bare "before" counts only at the end of a
# clause ("I've had depression before."), so "started before lunch" is not history.
_HISTORY_PHRASES = ("history of", "in the past", "used to", "years ago", "previously")
_CLAUSE_BREAK = re.compile(r"[.,;:!?]|\bbut\b")
_STOP_WORDS = frozenset({"with", "from", "that", "this", "have", "been", "than", "into", "over", "under"})


def _clauses(text: str) -> list[list[str]]:
    """Token lists per clause: a cue in one clause (\"No, but the chest pain...\") never reaches the next."""
    return [found for part in _CLAUSE_BREAK.split(text.lower()) if (found := tokens(part))]


def _stems(text: str) -> frozenset[str]:
    unbracketed = re.sub(r"\([^)]*\)", " ", text)
    return frozenset(
        token[:_STEM_LENGTH]
        for token in tokens(unbracketed)
        if len(token) >= _MIN_WORD_LENGTH and not token.isdigit() and token not in _STOP_WORDS
    )


def _element_stems(element: Element) -> frozenset[str]:
    return _stems(f"{element.complaint_name} {element.indicator or ''}")


def _has_denial(clause: list[str]) -> bool:
    """Any denial counts: patients deny a symptom in other words than its name ("no dizziness" for Vertigo)."""
    if _INTENSIFIERS.intersection(clause):
        return False
    for position, token in enumerate(clause):
        if token not in NEGATION_CUES:
            continue
        following = clause[position + 1] if position + 1 < len(clause) else ""
        if following not in _LOST_FUNCTION:
            return True
    return False


def _history_near(clause: list[str], index: int) -> bool:
    if index < len(clause) - 1 and clause[-1] == "before" and index >= len(clause) - 1 - _CUE_WINDOW:
        return True
    window = " ".join(clause[max(0, index - _CUE_WINDOW):index + _CUE_WINDOW + 1])
    return any(f" {phrase} " in f" {window} " for phrase in _HISTORY_PHRASES)


def _negated_or_history(quote: str, element: Element) -> bool:
    element_stems = _element_stems(element)
    for clause in _clauses(quote):
        if _has_denial(clause):
            return True
        for index, token in enumerate(clause):
            if len(token) < _MIN_WORD_LENGTH or token[:_STEM_LENGTH] not in element_stems:
                continue
            if _history_near(clause, index):
                return True
    return False


def refine(pairs: Sequence[VerifiedPair], elements: Mapping[str, Element]) -> tuple[VerifiedPair, ...]:
    """Drop never-shown, negated, history-only and unsupported-indicator pairs, then dedupe and cap at 3."""
    refined: list[VerifiedPair] = []
    seen: set[str] = set()
    for pair in pairs:
        element = elements[pair.element_id]
        if element.complaint_id in _NEVER_SHOWN or _negated_or_history(pair.quote, element):
            continue
        if element.kind == "indicator" and not states_indicator(element.indicator or "", pair.quote):
            continue
        if pair.element_id in seen:
            continue
        seen.add(pair.element_id)
        refined.append(pair)
    return tuple(refined[:_MAX_PAIRS])
