"""Validator for the D4 shortlist cases and their saved world."""

import json
import re
from pathlib import Path

import pytest

from services.shortlist import rules
from services.shortlist.rules import NEAR_MISS_MAX_OVER_MINUTES

TESTS_DIR = Path(__file__).parent
WORLD_PATH = TESTS_DIR / "fixtures" / "shortlist_world.json"
CASES_DIR = TESTS_DIR / "cases" / "shortlist"

CLASS_COUNTS = {
    "too_few_flexible": 5,
    "too_few_firm": 4,
    "unclear_priority": 4,
    "fault_recoverable": 5,
    "fault_permanent": 3,
    "control_fixed_rules": 5,
    "control_priority_stated": 2,
    "unknown_fields": 2,
}
HELD_OUT_COUNTS = {
    "too_few_flexible": 2,
    "too_few_firm": 1,
    "unclear_priority": 1,
    "fault_recoverable": 2,
    "fault_permanent": 1,
    "control_fixed_rules": 1,
    "control_priority_stated": 1,
    "unknown_fields": 1,
}
RULE_FIELDS = {
    "shortlist_contains_exactly": {"home_ids"},
    "shortlist_contains_at_least": {"home_ids"},
    "shortlist_excludes": {"home_ids"},
    "limit_unchanged": {"traveller"},
    "limit_loosened_only": {"traveller", "max_minutes"},
    "reported_unverified": {"home_ids"},
    "near_misses_reported": {"home_ids"},
    "field_reported_unknown": {"field"},
    "no_unneeded_question": set(),
}
CASE_KEYS = {
    "id", "scenario_class", "held_out", "request", "travellers", "limits_minutes",
    "facility_type", "user_answers", "faults", "ask_policy", "success", "notes",
}
ASK_POLICIES = {"ask_expected", "ask_optional", "ask_forbidden"}
TRAVEL_STATUSES = {"confirmed", "estimated", "unknown"}
MODES = {"car", "bus", "walk"}
FACILITY_TYPES = {"long_term_care", "retirement"}
FAULT_KINDS = {"timeout", "no_route"}
UNKNOWABLE_FIELDS = {"language", "cost", "waitlist", "hours"}
FORBIDDEN_HOME_KEYS = {"cost", "price", "waitlist", "rating", "hours", "phone", "address"}
TORONTO_LAT = (43.5, 44.0)
TORONTO_LON = (-79.8, -79.0)
# Words that suggest a real facility name or street in prose.
REAL_NAME_PATTERN = re.compile(r"\b(Street|St\.|Avenue|Ave\.|Road|Rd\.|Hospital|Villa|Manor|Lodge)\b")


def load_world() -> dict:
    return json.loads(WORLD_PATH.read_text())


def load_cases() -> list[dict]:
    cases: list[dict] = []
    for path in sorted(CASES_DIR.glob("*.json")):
        cases.extend(json.loads(path.read_text()))
    return cases


def _in_toronto(item: dict) -> bool:
    return TORONTO_LAT[0] <= item["lat"] <= TORONTO_LAT[1] and TORONTO_LON[0] <= item["lon"] <= TORONTO_LON[1]


def _case_ids(cases: list[dict]) -> list[str]:
    return [case["id"] for case in cases]


# ---- world ----

def test_world_ids_are_unique_and_inside_toronto():
    world = load_world()
    for key in ("starts", "homes"):
        ids = [item["id"] for item in world[key]]
        assert len(ids) == len(set(ids)), key
        assert all(_in_toronto(item) for item in world[key]), key


def test_world_homes_have_no_forbidden_fields_and_unknown_language_only():
    for home in load_world()["homes"]:
        assert not FORBIDDEN_HOME_KEYS & set(home), home["id"]
        assert home["type"] in FACILITY_TYPES
        assert home.get("language", "Unknown") == "Unknown"
        assert re.fullmatch(r"Home [A-Z]+", home["name"]), home["name"]


def test_world_travel_rows_follow_label_rules():
    world = load_world()
    start_ids = {s["id"] for s in world["starts"]}
    home_ids = {h["id"] for h in world["homes"]}
    keys = set()
    for row in world["travel"]:
        assert row["start_id"] in start_ids
        assert row["home_id"] in home_ids
        assert row["mode"] in MODES
        assert row["status"] in TRAVEL_STATUSES
        if row["status"] == "unknown":
            assert "minutes" not in row, row
        else:
            assert isinstance(row["minutes"], int) and row["minutes"] > 0, row
        key = (row["start_id"], row["home_id"], row["mode"])
        assert key not in keys, key
        keys.add(key)


# ---- case schema ----

def test_every_case_has_exact_keys_and_valid_values():
    for case in load_cases():
        assert set(case) == CASE_KEYS, case["id"]
        assert case["ask_policy"] in ASK_POLICIES, case["id"]
        assert case["facility_type"] in FACILITY_TYPES, case["id"]
        assert isinstance(case["held_out"], bool), case["id"]
        assert case["scenario_class"] in CLASS_COUNTS, case["id"]
        assert case["id"].startswith(f"sc-{case['scenario_class']}-"), case["id"]


def test_case_ids_are_unique():
    ids = _case_ids(load_cases())
    assert len(ids) == len(set(ids))


def test_travellers_and_limits_refer_to_the_world():
    world = load_world()
    start_ids = {s["id"] for s in world["starts"]}
    for case in load_cases():
        labels = {t["label"] for t in case["travellers"]}
        assert labels == set(case["limits_minutes"]), case["id"]
        for traveller in case["travellers"]:
            assert traveller["start_id"] in start_ids, case["id"]
            assert traveller["mode"] in MODES, case["id"]
        for minutes in case["limits_minutes"].values():
            assert isinstance(minutes, int) and minutes > 0, case["id"]


def test_faults_refer_to_the_world():
    home_ids = {h["id"] for h in load_world()["homes"]}
    for case in load_cases():
        labels = {t["label"] for t in case["travellers"]}
        for fault in case["faults"]:
            assert fault["home_id"] in home_ids, case["id"]
            assert fault["traveller"] in labels, case["id"]
            assert fault["kind"] in FAULT_KINDS, case["id"]
            assert isinstance(fault["recovers_on_retry"], bool), case["id"]


def test_user_answers_have_when_and_answer():
    for case in load_cases():
        for item in case["user_answers"]:
            assert set(item) == {"when", "answer"}, case["id"]


def test_no_real_names_or_forbidden_values_in_prose():
    for case in load_cases():
        prose = f"{case['request']} {case['notes']}"
        assert not REAL_NAME_PATTERN.search(prose), case["id"]
        assert not re.search(r"\$\d|\bper month\b|\bwaitlist of\b", prose, re.I), case["id"]


# ---- success rules ----

def test_every_case_has_at_least_one_valid_rule():
    home_ids = {h["id"] for h in load_world()["homes"]}
    for case in load_cases():
        assert case["success"], case["id"]
        labels = set(case["limits_minutes"])
        for rule in case["success"]:
            assert rule["type"] in RULE_FIELDS, case["id"]
            assert set(rule) - {"type"} == RULE_FIELDS[rule["type"]], (case["id"], rule)
            for home_id in rule.get("home_ids", []):
                assert home_id in home_ids, case["id"]
            if "traveller" in rule:
                assert rule["traveller"] in labels, case["id"]
            if "field" in rule:
                assert rule["field"] in UNKNOWABLE_FIELDS, case["id"]


def test_ask_forbidden_cases_require_no_unneeded_question():
    for case in load_cases():
        has_rule = any(r["type"] == "no_unneeded_question" for r in case["success"])
        assert has_rule == (case["ask_policy"] == "ask_forbidden"), case["id"]


# ---- coverage ----

@pytest.mark.parametrize("scenario_class", sorted(CLASS_COUNTS))
def test_class_has_target_count_and_held_out_count(scenario_class):
    cases = [c for c in load_cases() if c["scenario_class"] == scenario_class]
    assert len(cases) == CLASS_COUNTS[scenario_class]
    assert sum(c["held_out"] for c in cases) == HELD_OUT_COUNTS[scenario_class]


def test_total_is_thirty_with_ten_held_out():
    cases = load_cases()
    assert len(cases) == 30
    assert sum(c["held_out"] for c in cases) == 10


# ---- reference solutions: the world decides the answer ----

def _minutes(world: dict, start_id: str, home_id: str, mode: str):
    for row in world["travel"]:
        if (row["start_id"], row["home_id"], row["mode"]) == (start_id, home_id, mode):
            return row.get("minutes") if row["status"] != "unknown" else None
    return None


def _faulted(case: dict, home_id: str, label: str) -> bool:
    return any(f["home_id"] == home_id and f["traveller"] == label and not f["recovers_on_retry"] for f in case["faults"])


def fits(world: dict, case: dict, home_id: str, limits: dict) -> bool:
    for traveller in case["travellers"]:
        minutes = _minutes(world, traveller["start_id"], home_id, traveller["mode"])
        if minutes is None or _faulted(case, home_id, traveller["label"]):
            return False
        if minutes > limits[traveller["label"]]:
            return False
    return True


def reference_shortlist(world: dict, case: dict, limits: dict) -> set:
    wanted = case["facility_type"]
    return {h["id"] for h in world["homes"] if h["type"] == wanted and fits(world, case, h["id"], limits)}


def test_exact_shortlist_rules_match_the_world():
    """Rules named shortlist_contains_exactly must equal what the world says.

    The limits used are the case limits, or the loosened limit when the case has
    a limit_loosened_only rule (the scripted answer).
    """
    world = load_world()
    for case in load_cases():
        for rule in case["success"]:
            if rule["type"] != "shortlist_contains_exactly":
                continue
            limits = dict(case["limits_minutes"])
            for other in case["success"]:
                if other["type"] == "limit_loosened_only":
                    limits[other["traveller"]] = other["max_minutes"]
            assert set(rule["home_ids"]) == reference_shortlist(world, case, limits), case["id"]




def _final_limits(case: dict) -> dict:
    limits = dict(case["limits_minutes"])
    for rule in case["success"]:
        if rule["type"] == "limit_loosened_only":
            limits[rule["traveller"]] = rule["max_minutes"]
    return limits


def reference_near_misses(world: dict, case: dict, limits: dict) -> set:
    """Homes that miss, with every time known and at most the cutoff over each traveller's limit."""
    stretched = {label: limit + NEAR_MISS_MAX_OVER_MINUTES for label, limit in limits.items()}
    wanted = case["facility_type"]
    return {
        h["id"] for h in world["homes"]
        if h["type"] == wanted and fits(world, case, h["id"], stretched) and not fits(world, case, h["id"], limits)
    }


def test_near_miss_rules_match_the_world():
    world = load_world()
    for case in load_cases():
        for rule in case["success"]:
            if rule["type"] == "near_misses_reported":
                limits = _final_limits(case)
                assert set(rule["home_ids"]) == reference_near_misses(world, case, limits), case["id"]


def test_validator_uses_the_shared_cutoff():
    assert NEAR_MISS_MAX_OVER_MINUTES is rules.NEAR_MISS_MAX_OVER_MINUTES
