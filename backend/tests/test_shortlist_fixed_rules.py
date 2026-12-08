from __future__ import annotations

import asyncio

from services.shortlist.fixed_rules import run_fixed_rules
from tests.shortlist_case_checks import (
    non_held_out_cases,
    request_from_case,
    rule_failures,
)
from tests.shortlist_world_tools import tools_for_case


async def _run_case(case: dict):
    tools = tools_for_case(case)
    request = request_from_case(case)
    return await run_fixed_rules(tools, request)

def test_fixed_rules_passes_its_classes():
    for scenario_class in ("too_few_firm", "fault_recoverable", "fault_permanent", "control_fixed_rules"):
        for case in non_held_out_cases(scenario_class):
            result = asyncio.run(_run_case(case))
            assert rule_failures(result, case) == [], f"{case['id']}: {rule_failures(result, case)}"

def test_fixed_rules_never_loosens_or_asks():
    for case in non_held_out_cases("too_few_flexible"):
        result = asyncio.run(_run_case(case))
        assert result.final_limits == case["limits_minutes"], case["id"]
        assert result.questions_asked == (), case["id"]

def test_fixed_rules_ignores_the_request_text():
    for case in non_held_out_cases("too_few_flexible"):
        result_a = asyncio.run(_run_case(case))
        altered = dict(case)
        altered["request"] = ""
        result_b = asyncio.run(_run_case(altered))
        assert result_b.shortlist == result_a.shortlist, case["id"]
        assert result_b.near_misses == result_a.near_misses, case["id"]
        assert result_b.unverified == result_a.unverified, case["id"]

ALL_CLASSES = (
    "too_few_flexible", "too_few_firm", "unclear_priority", "fault_recoverable",
    "fault_permanent", "control_fixed_rules", "control_priority_stated", "unknown_fields",
)


def test_held_out_cases_are_never_loaded():
    for scenario_class in ALL_CLASSES:
        for case in non_held_out_cases(scenario_class):
            assert case["held_out"] is False, case["id"]
