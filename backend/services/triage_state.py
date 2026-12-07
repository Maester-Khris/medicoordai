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

# One neutral question for all eight universal items, so it reads the same for a patient and a bystander
# and a patient who has nothing to report clears the whole screen in one turn.
SCREEN_ID = "u:screen"
SCREEN_QUESTION = (
    "Right now, is there any chest pain, trouble breathing, passing out, face drooping or slurred speech, "
    "heavy bleeding, a seizure, choking, or swelling of the throat or tongue?"
)

# Plain words for the note shown when signs stay unconfirmed at the cap.
SIGN_NAMES: dict[str, str] = {
    "chest_pain": "chest pain",
    "breathing": "trouble breathing",
    "unresponsive": "passing out",
    "stroke_signs": "face drooping or slurred speech",
    "severe_bleeding": "heavy bleeding",
    "seizure": "a seizure",
    "choking": "choking",
    "airway_swelling": "throat or tongue swelling",
}

# The baseline's own opening checklist (who, how long, how bad), asked in the screen turn and skipped when
# the patient's words already answer it. They are information, not safety items: never raise a severity.
BASICS: dict[str, str] = {
    "b:who": "who this is for and how old they are",
    "b:duration": "how long this has been going on and whether it is getting worse",
    "b:severity": "how bad it is (mild, moderate or severe) and whether they can drink and do normal things",
}
BASIC_IDS: tuple[str, ...] = tuple(BASICS)
BASICS_ONLY_PREFIX = "Please tell me "


# One question about the signs that would make THIS patient's problem more serious, worded by the model for the
# complaint and required by code before the stop. It carries no clinical list: the model words it, code checks that
# it was asked once and answered or declined. The fixed text is the fallback when the model's wording is unusable.
PROBE_ID = "m:probe"
PROBE_QUESTION = "Is there any change in how this feels or how the person is acting that worries you?"

# The fixed ids a report may use; complaint item ids (c:CODE:N) are dynamic and are not listed.
CHECKLIST_IDS: tuple[str, ...] = (
    SCREEN_ID,
    *(f"u:{category}" for category in RED_FLAG_PATTERNS),
    *BASIC_IDS,
    PROBE_ID,
)


def is_grouped_question(text: str) -> bool:
    """True for a message this module composed: the screen (with any basics) or the basics alone."""
    return text.startswith(SCREEN_QUESTION) or text.startswith(BASICS_ONLY_PREFIX)

SAFE_FAILURE_LINE = (
    "I could not confirm every safety question, so an in-person check is the safe choice. "
    "If this is an emergency, call 911. For other health help, call 211."
)


@dataclass(frozen=True)
class RequiredItem:
    item_id: str
    question: str
    source: Literal["universal", "basic", "complaint"]
    ctas_level: int | None


@dataclass(frozen=True)
class VerifiedFact:
    item_id: str
    status: Literal["answered", "declined"]
    quote: str | None
    basis: Literal["quote", "regex", "asked"]


KnownFacts = dict[str, VerifiedFact]


@dataclass(frozen=True)
class Decision:
    action: Literal["classify", "ask", "classify_with_gaps"]
    next_item: RequiredItem | None
    missing: tuple[RequiredItem, ...]


_PROBE_ITEM = RequiredItem(PROBE_ID, PROBE_QUESTION, "complaint", None)


@lru_cache(maxsize=1)
def _load_data() -> list[dict]:
    return json.loads(_DATA_PATH.read_text(encoding="utf-8"))


def required_items(complaint_code: str | None, data: list[dict] | None = None) -> tuple[RequiredItem, ...]:
    items = [RequiredItem(f"u:{c}", UNIVERSAL_QUESTIONS[c], "universal", None) for c in RED_FLAG_PATTERNS]
    items += [RequiredItem(i, text, "basic", None) for i, text in BASICS.items()]
    if not complaint_code:
        return (*items, _PROBE_ITEM)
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
    return (*items, _PROBE_ITEM)


def _valid_id(item_id: object) -> bool:
    if not isinstance(item_id, str):
        return False
    if item_id in (SCREEN_ID, PROBE_ID) or item_id in BASICS:
        return True
    if item_id.startswith("u:"):
        return item_id[2:] in RED_FLAG_PATTERNS
    parts = item_id.split(":")
    return len(parts) == 3 and parts[0] == "c" and bool(parts[1]) and parts[2].isdigit()


def merge_reported(previous: Sequence[dict], current: object) -> list[dict]:
    """Keep earlier reported facts when a later turn omits them; quotes are still verified each turn."""
    curr_list = current.get("facts") if isinstance(current, dict) else current
    merged: dict[str, dict] = {}
    for source in (previous, curr_list if isinstance(curr_list, list) else ()):
        for raw in source:
            if not isinstance(raw, dict):
                continue
            item_id, status, quote = raw.get("item_id"), raw.get("status"), raw.get("quote")
            if not isinstance(item_id, str) or status not in ("answered", "declined") or not isinstance(quote, str) or not quote:
                continue
            existing = merged.get(item_id)
            if existing is not None and existing["status"] == "answered" and status == "declined":
                continue
            merged[item_id] = {"item_id": item_id, "status": status, "quote": quote[:400]}
    return list(merged.values())[:40]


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
        if item_id == SCREEN_ID:  # a verified answer to the grouped screen covers each universal item
            for category in RED_FLAG_PATTERNS:
                known.setdefault(f"u:{category}", VerifiedFact(f"u:{category}", status, quote, "quote"))
            continue
        known[item_id] = VerifiedFact(item_id, status, quote, "quote")
    for category in regex_categories:
        item_id = f"u:{category}"
        if category in RED_FLAG_PATTERNS and (item_id not in known or known[item_id].basis != "regex"):
            known[item_id] = VerifiedFact(item_id, "answered", None, "regex")
    return known


def missing_items(required: Sequence[RequiredItem], known: KnownFacts) -> tuple[RequiredItem, ...]:
    return tuple(i for i in required if i.item_id not in known)


def _grouped_question(gaps: Sequence[RequiredItem]) -> RequiredItem:
    """The screen when any universal item is open, then the open basics, as one message with one question mark."""
    basics = [BASICS[i.item_id] for i in gaps if i.source == "basic"]
    screen = any(i.source == "universal" for i in gaps)
    ask = ("Also, please tell me " + _join(basics) + ".") if basics else ""
    if screen:
        return RequiredItem(SCREEN_ID, f"{SCREEN_QUESTION} {ask}".strip(), "universal", None)
    return RequiredItem(BASIC_IDS[0], f"{BASICS_ONLY_PREFIX}{_join(basics)}?", "basic", None)


def _join(parts: Sequence[str]) -> str:
    return ", ".join(parts[:-1]) + (", and " if len(parts) > 2 else " and ") + parts[-1] if len(parts) > 1 else parts[0]


def decide(missing: Sequence[RequiredItem], user_turns: int, max_followups: int, token_capped: bool) -> Decision:
    gaps = tuple(missing)
    if not gaps:
        return Decision("classify", None, ())
    if token_capped or user_turns >= max_followups:
        return Decision("classify_with_gaps", None, gaps)
    # Universal and basic items are asked together, as one grouped message, never one per turn.
    grouped = gaps[0].source in ("universal", "basic")
    return Decision("ask", _grouped_question(gaps) if grouped else gaps[0], gaps)


def auto_decline_screen(known: KnownFacts, required: Sequence[RequiredItem]) -> KnownFacts:
    """The patient answered the grouped screen but reported nothing verifiable: every universal item
    still open is recorded as declined (never as answered), so it is not asked again and the cap rule sees it."""
    out = dict(known)
    for item in required:
        if item.source in ("universal", "basic") and item.item_id not in out:
            out[item.item_id] = VerifiedFact(item.item_id, "declined", None, "asked")
    return out


def auto_decline_probe(known: KnownFacts, required: Sequence[RequiredItem]) -> KnownFacts:
    """The probe question was asked and the patient replied, but nothing verifiable was reported for it: record it
    as declined (never as answered), so it is not asked twice and the cap rule sees it."""
    if PROBE_ID in known or not any(i.item_id == PROBE_ID for i in required):
        return known
    return {**known, PROBE_ID: VerifiedFact(PROBE_ID, "declined", None, "asked")}


def unconfirmed_items(required: Sequence[RequiredItem], known: KnownFacts) -> tuple[RequiredItem, ...]:
    """Items missing or declined: the ones the patient never actually confirmed."""
    return tuple(
        i for i in required
        if i.source != "basic" and (i.item_id not in known or known[i.item_id].status == "declined")
    )


def unconfirmed_note(items: Sequence[RequiredItem]) -> str:
    """Plain words for the signs that stayed unconfirmed (complaint questions are not named here)."""
    names = [SIGN_NAMES[i.item_id[2:]] for i in items if i.item_id.startswith("u:") and i.item_id[2:] in SIGN_NAMES]
    if not names:
        return "I could not confirm every safety question."
    return f"I could not confirm whether there is any of these: {', '.join(names)}."


def apply_cap_floor(severity: str, unconfirmed: Sequence[RequiredItem]) -> str:
    """Unconfirmed items raise the result one step, never to emergent and never down.

    routine becomes moderate; moderate becomes urgent when a life-threat item (a universal one, or a
    complaint item at CTAS level 1) is unconfirmed. Proposed rule, needs owner sign-off.
    """
    if not unconfirmed:
        return severity
    if severity == "routine":
        return "moderate"
    life_threat = any(i.source == "universal" or i.ctas_level == 1 for i in unconfirmed)
    return "urgent" if severity == "moderate" and life_threat else severity


def state_line(known: KnownFacts, required: Sequence[RequiredItem]) -> str:
    """One compact line of item ids by state: done, open and declined.

    It is model input, so it carries ids only and never a quote or any patient text. The eight universal items
    show as the single screen id while they share one state, and split into their own ids when they differ.
    """
    def state_of(item_id: str) -> str:
        fact = known.get(item_id)
        return "open" if fact is None else ("done" if fact.status == "answered" else "declined")

    universal_states = {state_of(i.item_id) for i in required if i.source == "universal"}
    merge_screen = len(universal_states) == 1
    groups: dict[str, list[str]] = {"done": [], "open": [], "declined": []}
    screen_placed = False
    for item in required:
        if item.source == "universal" and merge_screen:
            if not screen_placed:
                groups[next(iter(universal_states))].append(SCREEN_ID)
                screen_placed = True
            continue
        groups[state_of(item.item_id)].append(item.item_id)
    return "; ".join(f"{name}: {' '.join(ids) if ids else '-'}" for name, ids in groups.items())


@dataclass(frozen=True)
class StopVerdict:
    accepted: bool
    reason: str


def stop_gate(known: KnownFacts, required: Sequence[RequiredItem], capped: bool) -> StopVerdict:
    """Whether a proposed stop may stand.

    The probe never blocks: the model may judge it unnecessary. Only code decides acceptance, because the model's
    own sense of "enough" must not skip the safety screen or the basics.
    """
    if capped:
        return StopVerdict(True, "cap")
    others = [i for i in required if i.item_id != PROBE_ID]
    if any(i.source == "universal" and i.item_id not in known for i in others):
        return StopVerdict(False, "screen_open")
    if any(i.item_id not in known for i in others):
        return StopVerdict(False, "basics_open")
    return StopVerdict(True, "accepted")
