"""Closed-contract map navigation planner and deterministic plan validator."""
import asyncio
from collections.abc import Mapping, Sequence
from enum import Enum
import json
import logging
import math
import re
from typing import Any, TypedDict
import unicodedata

from pydantic import ValidationError

from config import DOWNTOWN_TORONTO
from llm.base import BaseLLMClient, LLMMessage
from llm.tools import EMIT_MAP_PLAN
from models import (
    CenterViewStep,
    EmphasizeStep,
    Facility,
    FacilityCandidate,
    FacilityCategory,
    FocusFacilityStep,
    LatLng,
    MapNavPlan,
    MapNavResponse,
    SearchFacilitiesStep,
    SetHoursStep,
)
from services.proximity import find_nearest_facilities, haversine_km
from services.red_flags import find_red_flags

logger = logging.getLogger(__name__)

MAP_PLAN_TIMEOUT_SECONDS: float = 6.0  # starting guess to tune

MAP_PLAN_SYSTEM_PROMPT: str = (
    "You are a map navigation planner. You MUST call the `emit_map_plan` tool and NOTHING else.\n"
    "Hard rules:\n"
    "1. Never write conversational or answer text, prose, coordinates (lat/lng), or URLs.\n"
    "2. Never rank, sort, or filter by wait time (`sort` in `search_facilities` is strictly `\"distance\"`).\n"
    "3. For ANY health, medical, symptom, pain, injury, or clinical advice query, emit `{\"steps\": []}`. A request to find or show a KIND of place (hospital, residential care, community health centre, family health team) is a place search, not clinical advice: plan it with the closed actions below.\n"
    "4. Emit 1 to 5 steps using ONLY these closed actions and exact field schemas:\n"
    "   - `{\"action\": \"set_category\", \"category\": \"all\" | \"hospital\" | \"ambulatory\" | \"residential\"}`\n"
    "   - `{\"action\": \"set_hours\", \"filter\": \"open_now\" | \"open_24h\" | \"open_weekends\", \"enabled\": true | false}`\n"
    "   - `{\"action\": \"set_proximity\", \"radius_km\": <int 1..50> | null}`\n"
    "   - `{\"action\": \"clear_filters\"}`\n"
    "   - `{\"action\": \"focus_facility\", \"target\": \"<id from candidates>\" | \"first_result\"}`\n"
    "   - `{\"action\": \"emphasize\", \"targets\": [\"<id>\", ...] (1..10 IDs from candidates) | \"all_results\"}`\n"
    "   - `{\"action\": \"center_view\", \"target\": \"user\" | \"anchor\" | \"downtown\" | \"fit_results\"}`\n"
    "   - `{\"action\": \"search_facilities\", \"category\": \"all\" | \"hospital\" | \"ambulatory\" | \"residential\", "
    "\"open_now\": true | false, \"origin\": \"user\" | \"anchor\", \"radius_km\": <int 1..50>, "
    "\"sort\": \"distance\", \"limit\": <int 1..10>}`\n"
    "5. Only reference facility IDs present in `candidates` (it is empty unless the query names a facility). When the query names a candidate, use `focus_facility` with that ID instead of a search. Never invent IDs or add extra fields.\n"
    "6. Use `\"user\"` only when `has_user_coords` is true; use `\"anchor\"` only when `has_anchor` is true.\n"
    "7. `radius_km` and `limit` in `search_facilities` are always numbers, never null: use 10 and 5 when the user gives no distance or count.\n"
    "8. Include at most one `search_facilities` step, placed before any `\"first_result\"` or `\"all_results\"` reference.\n"
    "9. Place `clear_filters` before any `set_category`, `set_hours`, or `set_proximity` step; never duplicate single-valued "
    "actions or repeat `set_hours` with the same `filter`. If the request cannot be satisfied, emit `{\"steps\": []}`."
)

_FILTER_ACTIONS: frozenset[str] = frozenset({"set_category", "set_hours", "set_proximity"})
_SINGLE_VALUED_ACTIONS: frozenset[str] = frozenset(
    {
        "set_category",
        "set_proximity",
        "clear_filters",
        "focus_facility",
        "emphasize",
        "center_view",
    }
)
_VALID_CATEGORIES: frozenset[str] = frozenset({"hospital", "ambulatory", "residential"})
MAX_CANDIDATES: int = 8
GENERIC_WORDS: frozenset[str] = frozenset(
    {
        "hospital",
        "hospitals",
        "clinic",
        "clinics",
        "health",
        "centre",
        "center",
        "centres",
        "centers",
        "care",
        "home",
        "homes",
        "community",
        "services",
        "service",
        "medical",
        "the",
        "of",
        "and",
        "near",
        "nearest",
        "open",
        "within",
        "show",
        "find",
        "focus",
        "km",
        "for",
        "in",
        "at",
        "to",
        "a",
    }
)


class IndexEntry(TypedDict):
    id: str
    name: str
    category: str
    address: str


def _enum_str(value: Any) -> str:
    if isinstance(value, Enum):
        return str(value.value)
    return str(value) if value is not None else ""


def _index_entry(item: Facility | Mapping[str, Any]) -> IndexEntry | None:
    if isinstance(item, Facility):
        raw_id: Any = item.id
        name = item.name
        raw_category: Any = item.category
        address = item.address
    elif isinstance(item, Mapping):
        raw_id = item.get("id")
        name = str(item.get("name") or "")
        raw_category = item.get("category")
        address = str(item.get("address") or "")
    else:
        return None

    if raw_id is None:
        return None
    fid = str(raw_id)
    if not fid:
        return None

    return IndexEntry(
        id=fid,
        name=name,
        category=_enum_str(raw_category),
        address=address,
    )


def _words(text: str) -> list[str]:
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()
    cleaned = "".join(ch if ch.isalnum() else " " for ch in stripped)
    return cleaned.split()


def select_candidates(
    query: str,
    facilities: Sequence[Facility | Mapping[str, Any]],
    limit: int = MAX_CANDIDATES,
) -> list[IndexEntry]:
    """Select facilities matching distinctive query words, ignoring generic words so broad queries like "hospitals within 3 km" match nothing."""
    if limit < 1:
        return []

    query_words = set(_words(query))
    if not query_words:
        return []

    scored: list[tuple[int, str, str, IndexEntry]] = []
    for item in facilities:
        entry = _index_entry(item)
        if entry is None:
            continue
        distinctive = set(_words(entry["name"])) - GENERIC_WORDS
        if not distinctive:
            continue
        matched = distinctive & query_words
        if matched and len(matched) * 2 >= len(distinctive):
            scored.append((-len(matched), entry["name"], entry["id"], entry))

    scored.sort(key=lambda row: (row[0], row[1], row[2]))
    return [row[3] for row in scored[:limit]]


def _failure_reason(exc: Exception) -> dict[str, Any]:
    """Class name and integer status only: a provider message can carry account details."""
    reason: dict[str, Any] = {"reason": type(exc).__name__}
    status = getattr(exc, "status_code", None)
    if isinstance(status, int) and not isinstance(status, bool):
        reason["status_code"] = status
    return reason


_DEFAULT_SEARCH_RADIUS_KM = 10
_DEFAULT_SEARCH_LIMIT = 5


def _fill_search_defaults(decoded: object) -> object:
    """Repairs model output before parse_plan: the model sometimes sends null for a radius or limit it was never given.

    parse_plan stays strict (rule 8: a null search radius is out_of_range); only this boundary treats null as "use the default".
    """
    if not isinstance(decoded, dict) or not isinstance(decoded.get("steps"), list):
        return decoded
    filled: list[Any] = []
    for step in decoded["steps"]:
        if isinstance(step, dict) and step.get("action") == "search_facilities":
            step = dict(step)
            if step.get("radius_km", 0) is None:
                step["radius_km"] = _DEFAULT_SEARCH_RADIUS_KM
            if step.get("limit", 0) is None:
                step["limit"] = _DEFAULT_SEARCH_LIMIT
        filled.append(step)
    return {**decoded, "steps": filled}


def parse_plan(
    raw: object,
    known_ids: frozenset[str],
    *,
    has_user_coords: bool = True,
    has_anchor: bool = True,
) -> MapNavPlan | None:
    if not isinstance(raw, dict) or set(raw.keys()) != {"steps"}:
        return None
    steps_raw = raw["steps"]
    if not isinstance(steps_raw, list) or any(not isinstance(step, dict) for step in steps_raw):
        return None

    try:
        plan = MapNavPlan.model_validate(raw, strict=True)
    except ValidationError:
        return None

    seen_search = False
    seen_filter = False
    seen_single: set[str] = set()
    seen_hours_filters: set[str] = set()

    for step in plan.steps:
        action = step.action

        if action in _SINGLE_VALUED_ACTIONS:
            if action in seen_single:
                return None
            seen_single.add(action)

        if isinstance(step, SetHoursStep):
            if step.filter in seen_hours_filters:
                return None
            seen_hours_filters.add(step.filter)

        if action == "clear_filters":
            if seen_filter:
                return None
        elif action in _FILTER_ACTIONS:
            seen_filter = True

        if isinstance(step, SearchFacilitiesStep):
            if seen_search:
                return None
            if step.origin == "user" and not has_user_coords:
                return None
            if step.origin == "anchor" and not has_anchor:
                return None
            seen_search = True
        elif isinstance(step, CenterViewStep):
            if step.target == "user" and not has_user_coords:
                return None
            if step.target == "anchor" and not has_anchor:
                return None
        elif isinstance(step, FocusFacilityStep):
            if step.target == "all_results":
                return None
            if step.target == "first_result":
                if not seen_search:
                    return None
            elif not step.target or step.target not in known_ids:
                return None
        elif isinstance(step, EmphasizeStep):
            if step.targets == "all_results":
                if not seen_search:
                    return None
            else:
                if not (1 <= len(step.targets) <= 10):
                    return None
                for tid in step.targets:
                    if not tid or tid in ("first_result", "all_results") or tid not in known_ids:
                        return None

    return plan


def _nearest_emergent_hospitals(
    origin_lat: float,
    origin_lng: float,
    facilities: Sequence[Facility | Mapping[str, Any]],
    has_anchor: bool,
) -> list[FacilityCandidate]:
    source: Sequence[Facility | Mapping[str, Any]] = facilities
    if not source and has_anchor:
        cached = find_nearest_facilities(origin_lat, origin_lng, severity="emergent", top_n=3)
        if cached:
            source = cached

    emergent_entries: list[tuple[float, int, FacilityCandidate]] = []
    for idx, item in enumerate(source):
        if isinstance(item, Facility):
            raw_id: Any = item.id
            name = item.name
            cat_str = _enum_str(item.category)
            accepted = [_enum_str(sev) for sev in item.accepted_severity]
            address = item.address
            lat: float | None = item.lat
            lng: float | None = item.lng
        elif isinstance(item, Mapping):
            raw_id = item.get("id")
            name = str(item.get("name") or "")
            cat_str = _enum_str(item.get("category"))
            raw_accepted = item.get("accepted_severity") or []
            accepted = (
                [_enum_str(sev) for sev in raw_accepted]
                if isinstance(raw_accepted, (list, tuple, set, frozenset))
                else []
            )
            address = str(item.get("address") or "")
            raw_lat = item.get("lat")
            raw_lng = item.get("lng")
            lat = float(raw_lat) if isinstance(raw_lat, (int, float)) and not isinstance(raw_lat, bool) else None
            lng = float(raw_lng) if isinstance(raw_lng, (int, float)) and not isinstance(raw_lng, bool) else None
        else:
            continue

        if raw_id is None:
            continue
        fid = str(raw_id)
        if (
            not fid
            or lat is None
            or lng is None
            or not (math.isfinite(lat) and math.isfinite(lng))
            or cat_str not in _VALID_CATEGORIES
        ):
            continue
        if "emergent" not in accepted:
            continue

        dist_km = round(haversine_km(origin_lat, origin_lng, lat, lng), 2)
        candidate = FacilityCandidate(
            id=fid,
            name=name,
            category=FacilityCategory(cat_str),
            address=address,
            lat=lat,
            lng=lng,
            distanceKm=dist_km,
        )
        emergent_entries.append((dist_km, idx, candidate))

    hospital_entries = [e for e in emergent_entries if e[2].category == FacilityCategory.hospital]
    selected = hospital_entries if hospital_entries else emergent_entries
    selected.sort(key=lambda entry: (entry[0], entry[1]))
    return [entry[2] for entry in selected[:3]]


# ponytail: keyword list, so "hospital next to a pharmacy" is also refused; widen the list or move to a category check
# when the map gains a real pharmacy category.
_UNSUPPORTED_PLACE = re.compile(r"\b(pharmac\w*|drug\s?stores?|dentists?|dental|optometrists?|opticians?|physiotherap\w*)\b", re.IGNORECASE)

# ponytail: keyword lists, kinds the data lacks (no walk-in clinic type exists); replaced by a subtype alias table in Sprint 27.
_KIND_TRIGGER = re.compile(r"\b(walk[- ]?ins?|walking clinics?|urgent[- ]?care|clinics?)\b", re.IGNORECASE)
_OTHER_PLACE_KIND = re.compile(r"\b(hospitals?|residential|long[- ]term|retirement|care home|community|health cent(?:re|er)s?|family health|family (?:doctor|physician|practice)|nurse practitioner|mental|addiction|rehab\w*|ambulatory)\b", re.IGNORECASE)


async def plan_map_request(
    query: str,
    anchor: LatLng | None,
    facilities: Sequence[Facility | Mapping[str, Any]],
    llm: BaseLLMClient,
    *,
    has_user_coords: bool = False,
    timeout_seconds: float = MAP_PLAN_TIMEOUT_SECONDS,
) -> MapNavResponse:
    if find_red_flags([query]):
        if anchor is not None:
            origin_lat, origin_lng = anchor.lat, anchor.lng
        else:
            origin_lat, origin_lng = DOWNTOWN_TORONTO["lat"], DOWNTOWN_TORONTO["lng"]
        hospitals = _nearest_emergent_hospitals(
            origin_lat,
            origin_lng,
            facilities,
            has_anchor=anchor is not None,
        )
        logger.info("map_plan_outcome", extra={"outcome": "red_flag"})
        return MapNavResponse(outcome="red_flag", plan=None, nearby_hospitals=hospitals)

    if _UNSUPPORTED_PLACE.search(query):
        logger.info("map_plan_outcome", extra={"outcome": "empty", "reason": "unsupported_place"})
        return MapNavResponse(outcome="empty", plan=None, nearby_hospitals=[], reason="unsupported_place")

    candidates = select_candidates(query, facilities)
    known_ids = frozenset(entry["id"] for entry in candidates)

    if _KIND_TRIGGER.search(query) and not _OTHER_PLACE_KIND.search(query) and not candidates:
        logger.info("map_plan_outcome", extra={"outcome": "empty", "reason": "kind_not_in_data"})
        return MapNavResponse(outcome="empty", plan=None, nearby_hospitals=[], reason="kind_not_in_data")

    user_payload = json.dumps(
        {
            "query": query,
            "has_user_coords": has_user_coords,
            "has_anchor": anchor is not None,
            "candidates": candidates,
        }
    )
    messages = [
        LLMMessage(role="system", content=MAP_PLAN_SYSTEM_PROMPT),
        LLMMessage(role="user", content=user_payload),
    ]

    try:
        resp = await asyncio.wait_for(
            llm.chat(
                messages=messages,
                tools=[EMIT_MAP_PLAN],
                temperature=0.0,
                force_tool=EMIT_MAP_PLAN.name,
            ),
            timeout=timeout_seconds,
        )
    except Exception as exc:
        logger.info("map_plan_outcome", extra={"outcome": "unavailable", **_failure_reason(exc)})
        return MapNavResponse(outcome="unavailable", plan=None, nearby_hospitals=[])

    matched_call: Mapping[str, Any] | None = None
    if resp.tool_calls:
        for call in resp.tool_calls:
            if isinstance(call, Mapping) and call.get("name") == EMIT_MAP_PLAN.name:
                matched_call = call
                break

    if matched_call is None:
        logger.info("map_plan_outcome", extra={"outcome": "empty"})
        return MapNavResponse(outcome="empty", plan=None, nearby_hospitals=[])

    raw_arguments = matched_call.get("arguments")
    if isinstance(raw_arguments, str):
        try:
            decoded: object = json.loads(raw_arguments)
        except ValueError:
            logger.info("map_plan_outcome", extra={"outcome": "empty"})
            return MapNavResponse(outcome="empty", plan=None, nearby_hospitals=[])
    elif isinstance(raw_arguments, dict):
        decoded = raw_arguments
    else:
        logger.info("map_plan_outcome", extra={"outcome": "empty"})
        return MapNavResponse(outcome="empty", plan=None, nearby_hospitals=[])

    parsed = parse_plan(
        _fill_search_defaults(decoded),
        known_ids,
        has_user_coords=has_user_coords,
        has_anchor=anchor is not None,
    )
    if parsed is None:
        logger.info("map_plan_outcome", extra={"outcome": "empty"})
        return MapNavResponse(outcome="empty", plan=None, nearby_hospitals=[])

    logger.info("map_plan_outcome", extra={"outcome": "plan"})
    return MapNavResponse(outcome="plan", plan=parsed, nearby_hospitals=[])
