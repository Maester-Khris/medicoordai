"""Pure sufficiency core: which required questions are still open, and whether to ask or classify.

No model, no logging, no I/O beyond one cached read of the triage data file. A fact counts as known
only when its quote is found in the PATIENT's own text (or a red-flag regex matched), so a model
that claims "answered" without evidence changes nothing. Severity words: routine|moderate|urgent|emergent.
"""
import json
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

from services.red_flags import RED_FLAG_PATTERNS, _normalise

_DATA_PATH = Path(__file__).resolve().parent.parent / "triage" / "resources" / "symptom_triage_data.json"

UNIVERSAL_QUESTIONS: dict[str, str] = {
    "chest_pain": "Are you having any chest pain or pressure?",
    "breathing": "Are you having any trouble breathing?",
    "unresponsive": "Has the person passed out or become hard to wake?",
    "stroke_signs": "Is there any face drooping, slurred speech, or sudden weakness on one side?",
    "severe_bleeding": "Is there any bleeding that is heavy or will not stop?",
    "seizure": "Has there been a seizure or convulsion?",
    "choking": "Is anyone choking right now?",
    "airway_swelling": "Is there any swelling of the throat or tongue?",
}

SAFE_FAILURE_LINE = (
    "I could not confirm every safety question, so an in-person check is the safe choice. "
    "If this is an emergency, call 911. For other health help, call 211."
)


@dataclass(frozen=True)
class RequiredItem:
    item_id: str
    question: str
    source: Literal["universal", "complaint"]
    ctas_level: int | None


@dataclass(frozen=True)
class VerifiedFact:
    item_id: str
    status: Literal["answered", "declined"]
    quote: str | None
    basis: Literal["quote", "regex"]


KnownFacts = dict[str, VerifiedFact]


@dataclass(frozen=True)
class Decision:
    action: Literal["classify", "ask", "classify_with_gaps"]
    next_item: RequiredItem | None
    missing: tuple[RequiredItem, ...]


@lru_cache(maxsize=1)
def _load_data() -> list[dict]:
    return json.loads(_DATA_PATH.read_text(encoding="utf-8"))


def required_items(complaint_code: str | None, data: list[dict] | None = None) -> tuple[RequiredItem, ...]:
    items = [RequiredItem(f"u:{c}", UNIVERSAL_QUESTIONS[c], "universal", None) for c in RED_FLAG_PATTERNS]
    if not complaint_code:
        return tuple(items)
    entry = next((e for e in (data if data is not None else _load_data()) if e.get("nacrs_code") == complaint_code), None)
    flags = sorted(
        (f for f in (entry or {}).get("red_flags") or [] if f.get("followup_question")),
        key=lambda f: f.get("ctas_level") or 99,  # sorted() is stable, ties keep file order
    )
    seen: set[str] = set()
    for f in flags:
        if f["followup_question"] in seen:
            continue
        seen.add(f["followup_question"])
        items.append(RequiredItem(f"c:{complaint_code}:{len(seen) - 1}", f["followup_question"], "complaint", f.get("ctas_level")))
    return tuple(items)


def _valid_id(item_id: object) -> bool:
    if not isinstance(item_id, str):
        return False
    if item_id.startswith("u:"):
        return item_id[2:] in RED_FLAG_PATTERNS
    parts = item_id.split(":")
    return len(parts) == 3 and parts[0] == "c" and bool(parts[1]) and parts[2].isdigit()


def verify_facts(reported: object, patient_texts: Sequence[str], regex_categories: Sequence[str] = ()) -> KnownFacts:
    """Never raises. `reported` is the report_facts arguments (dict with `facts`) or the bare facts list."""
    facts = reported.get("facts") if isinstance(reported, dict) else reported
    haystacks = [_normalise(t) for t in patient_texts]
    known: KnownFacts = {}
    for raw in facts if isinstance(facts, list) else []:
        if not isinstance(raw, dict):
            continue
        item_id, status, quote = raw.get("item_id"), raw.get("status"), raw.get("quote")
        if not _valid_id(item_id) or status not in ("answered", "declined") or not isinstance(quote, str):
            continue
        needle = _normalise(quote)
        if not needle or item_id in known or not any(needle in h for h in haystacks):
            continue
        known[item_id] = VerifiedFact(item_id, status, quote, "quote")
    for category in regex_categories:
        item_id = f"u:{category}"
        if category in RED_FLAG_PATTERNS and item_id not in known:
            known[item_id] = VerifiedFact(item_id, "answered", None, "regex")
    return known


def missing_items(required: Sequence[RequiredItem], known: KnownFacts) -> tuple[RequiredItem, ...]:
    return tuple(i for i in required if i.item_id not in known)


def decide(missing: Sequence[RequiredItem], user_turns: int, max_followups: int, token_capped: bool) -> Decision:
    gaps = tuple(missing)
    if not gaps:
        return Decision("classify", None, ())
    if token_capped or user_turns >= max_followups:
        return Decision("classify_with_gaps", None, gaps)
    return Decision("ask", gaps[0], gaps)


def apply_cap_floor(severity: str, missing_count: int) -> str:
    """Gaps at the cap never leave a routine result; other severities are never lowered."""
    return "moderate" if severity == "routine" and missing_count > 0 else severity
