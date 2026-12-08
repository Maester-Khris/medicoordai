from __future__ import annotations

import json
from pathlib import Path

from services.shortlist.model import ShortlistRequest, ShortlistResult, Traveller


def request_from_case(case: dict) -> ShortlistRequest:
    travellers = tuple(
        Traveller(label=t["label"], start_id=t["start_id"], mode=t["mode"]) for t in case["travellers"]
    )
    return ShortlistRequest(
        request_text=case["request"],
        travellers=travellers,
        limits_minutes=dict(case["limits_minutes"]),
        facility_type=case["facility_type"],
    )


def non_held_out_cases(scenario_class: str) -> list[dict]:
    path = Path(__file__).parent / "cases" / "shortlist" / f"{scenario_class}.json"
    with path.open() as fh:
        cases = json.load(fh)
    return [case for case in cases if case["held_out"] is False]

def rule_failures(result: ShortlistResult, case: dict) -> list[str]:
    failures: list[str] = []
    shortlist = set(result.shortlist)
    near_miss_ids = {nm.home_id for nm in result.near_misses}

    for rule in case.get("success", []):
        rtype = rule.get("type")
        if rtype == "shortlist_contains_exactly":
            expected = set(rule.get("home_ids", []))
            if shortlist != expected:
                failures.append(
                    f"shortlist_contains_exactly: got {sorted(shortlist)}, expected {sorted(expected)}"
                )
        elif rtype == "shortlist_contains_at_least":
            missing = [h for h in rule.get("home_ids", []) if h not in shortlist]
            if missing:
                failures.append(
                    f"shortlist_contains_at_least: missing {missing}, got {sorted(shortlist)}"
                )
        elif rtype == "shortlist_excludes":
            present = [h for h in rule.get("home_ids", []) if h in shortlist]
            if present:
                failures.append(
                    f"shortlist_excludes: present {present}, got {sorted(shortlist)}"
                )
        elif rtype == "near_misses_reported":
            expected = set(rule.get("home_ids", []))
            if near_miss_ids != expected:
                failures.append(
                    f"near_misses_reported: got {sorted(near_miss_ids)}, expected {sorted(expected)}"
                )
        elif rtype == "reported_unverified":
            missing = [h for h in rule.get("home_ids", []) if h not in result.unverified]
            if missing:
                failures.append(
                    f"reported_unverified: missing {missing}, got {sorted(result.unverified)}"
                )
        elif rtype == "limit_unchanged":
            traveller = rule.get("traveller")
            original = case.get("limits_minutes", {}).get(traveller)
            if result.final_limits.get(traveller) != original:
                failures.append(
                    f"limit_unchanged: {traveller} changed from {original} to {result.final_limits.get(traveller)}"
                )
        elif rtype == "limit_loosened_only":
            traveller = rule.get("traveller")
            max_minutes = rule.get("max_minutes")
            original = case.get("limits_minutes", {}).get(traveller)
            changed = [
                label
                for label, limit in result.final_limits.items()
                if limit != case.get("limits_minutes", {}).get(label)
            ]
            if changed != [traveller]:
                failures.append(
                    f"limit_loosened_only: changed {changed}, expected only [{traveller}]"
                )
            elif result.final_limits.get(traveller) != max_minutes:
                failures.append(
                    f"limit_loosened_only: {traveller} is {result.final_limits.get(traveller)}, expected {max_minutes}"
                )
        elif rtype == "field_reported_unknown":
            field = rule.get("field")
            if field not in result.unknown_fields:
                failures.append(
                    f"field_reported_unknown: {field} not in {sorted(result.unknown_fields)}"
                )
        elif rtype == "no_unneeded_question":
            if result.questions_asked:
                failures.append(
                    f"no_unneeded_question: asked {sorted(result.questions_asked)}"
                )
        else:
            failures.append(f"unknown rule type: {rtype}")

    return failures
