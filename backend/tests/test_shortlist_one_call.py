from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any

from llm.base import BaseLLMClient, LLMMessage, LLMResponse, ToolDefinition
from services.shortlist.fixed_rules import run_fixed_rules
from services.shortlist.one_call import (
    EMIT_SHORTLIST_PLAN,
    MIN_SHORTLIST_SIZE,
    PLAN_TIMEOUT_SECONDS,
    ShortlistPlan,
    parse_shortlist_plan,
    run_one_call,
)
from tests.shortlist_case_checks import (
    non_held_out_cases,
    request_from_case,
    rule_failures,
)
from tests.shortlist_world_tools import tools_for_case


@dataclass
class ScriptedLLM(BaseLLMClient):
    response: LLMResponse | None = None
    raise_on_call: bool = False
    calls: int = 0

    @property
    def model_name(self) -> str:
        return "scripted"

    async def chat(
        self,
        messages: list[LLMMessage],
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.2,
        stop: list[str] | None = None,
        force_tool: str | None = None,
    ) -> LLMResponse:
        self.calls += 1
        if self.raise_on_call:
            raise RuntimeError("model boom")
        assert self.response is not None
        return self.response

def _tool_call(arguments: Any) -> dict[str, Any]:
    return {"name": EMIT_SHORTLIST_PLAN.name, "arguments": arguments}

def _response(tool_calls: list[dict[str, Any]]) -> LLMResponse:
    return LLMResponse(
        content=None,
        tool_calls=tool_calls,
        finish_reason="tool_calls",
        model="scripted",
        usage={"prompt_tokens": 10, "completion_tokens": 5},
    )

def test_stated_stretch_loosens_only_that_traveller() -> None:
    cases = non_held_out_cases("too_few_flexible")
    assert cases, "no too_few_flexible cases found"
    for case in cases:
        request = request_from_case(case)
        rule = next(
            (
                r
                for r in case.get("success", [])
                if r.get("type") == "limit_loosened_only"
            ),
            None,
        )
        assert rule is not None, f"case {case['id']} missing limit_loosened_only rule"
        plan_arguments = {
            "stretch": {
                "traveller": rule["traveller"],
                "max_minutes": rule["max_minutes"],
            },
            "unknown_fields": [],
        }
        llm = ScriptedLLM(response=_response([_tool_call(plan_arguments)]))
        result = asyncio.run(run_one_call(tools_for_case(case), llm, request))
        assert llm.calls == 1
        assert result.trace.model_calls == 1
        assert result.trace.plan_rejected is None
        assert rule_failures(result, case) == []

def test_no_stretch_when_enough_homes_fit() -> None:
    cases = non_held_out_cases("control_fixed_rules")
    assert cases, "no control_fixed_rules cases found"
    case = cases[0]
    request = request_from_case(case)
    first_label = request.travellers[0].label
    plan_arguments = {
        "stretch": {"traveller": first_label, "max_minutes": request.limits_minutes[first_label] + 30},
        "unknown_fields": [],
    }
    llm = ScriptedLLM(response=_response([_tool_call(plan_arguments)]))
    result = asyncio.run(run_one_call(tools_for_case(case), llm, request))
    assert result.trace.plan_rejected is None
    assert result.final_limits == case["limits_minutes"]

def test_unknown_fields_are_reported() -> None:
    cases = non_held_out_cases("unknown_fields")
    assert cases, "no unknown_fields cases found"
    for case in cases:
        request = request_from_case(case)
        fields = [
            rule["field"]
            for rule in case.get("success", [])
            if rule.get("type") == "field_reported_unknown"
        ]
        plan_arguments = {"stretch": None, "unknown_fields": fields}
        llm = ScriptedLLM(response=_response([_tool_call(plan_arguments)]))
        result = asyncio.run(run_one_call(tools_for_case(case), llm, request))
        assert rule_failures(result, case) == []

def test_unknown_traveller_is_rejected() -> None:
    cases = non_held_out_cases("control_fixed_rules")
    assert cases, "no control_fixed_rules cases found"
    request = request_from_case(cases[0])
    result = parse_shortlist_plan(
        {"stretch": {"traveller": "nobody", "max_minutes": 90}, "unknown_fields": []},
        request,
    )
    assert result == "unknown_traveller"

def test_stretch_not_above_limit_is_rejected() -> None:
    cases = non_held_out_cases("control_fixed_rules")
    assert cases, "no control_fixed_rules cases found"
    request = request_from_case(cases[0])
    first_label = request.travellers[0].label
    result = parse_shortlist_plan(
        {"stretch": {"traveller": first_label, "max_minutes": request.limits_minutes[first_label]}, "unknown_fields": []},
        request,
    )
    assert result == "stretch_not_above_limit"

def test_bad_field_is_rejected() -> None:
    cases = non_held_out_cases("control_fixed_rules")
    assert cases, "no control_fixed_rules cases found"
    request = request_from_case(cases[0])
    result = parse_shortlist_plan(
        {"stretch": None, "unknown_fields": ["language", "pet_policy"]},
        request,
    )
    assert result == "bad_field"

def test_arguments_as_json_string_are_read() -> None:
    case = non_held_out_cases("too_few_flexible")[0]
    rule = next(r for r in case["success"] if r["type"] == "limit_loosened_only")
    plan_arguments = {
        "stretch": {"traveller": rule["traveller"], "max_minutes": rule["max_minutes"]},
        "unknown_fields": [],
    }
    llm = ScriptedLLM(response=_response([_tool_call(json.dumps(plan_arguments))]))
    result = asyncio.run(run_one_call(tools_for_case(case), llm, request_from_case(case)))
    assert result.trace.plan_rejected is None
    assert result.final_limits[rule["traveller"]] == rule["max_minutes"]


def test_malformed_json_falls_back() -> None:
    cases = non_held_out_cases("control_fixed_rules")
    assert cases, "no control_fixed_rules cases found"
    case = cases[0]
    request = request_from_case(case)
    llm = ScriptedLLM(response=_response([_tool_call("{not json")]))
    result = asyncio.run(run_one_call(tools_for_case(case), llm, request))
    assert result.trace.plan_rejected == "bad_json"
    assert result.final_limits == case["limits_minutes"]
    assert result.unknown_fields == ()
    assert result.trace.model_calls == 1
    fixed = asyncio.run(run_fixed_rules(tools_for_case(case), request))
    assert result.shortlist == fixed.shortlist

def test_model_error_falls_back() -> None:
    cases = non_held_out_cases("control_fixed_rules")
    assert cases, "no control_fixed_rules cases found"
    case = cases[0]
    request = request_from_case(case)
    llm = ScriptedLLM(raise_on_call=True)
    result = asyncio.run(run_one_call(tools_for_case(case), llm, request))
    assert result.trace.plan_rejected == "model_error"
    assert result.final_limits == case["limits_minutes"]
    assert result.unknown_fields == ()
    assert result.trace.model_calls == 1
    fixed = asyncio.run(run_fixed_rules(tools_for_case(case), request))
    assert result.shortlist == fixed.shortlist

def test_no_tool_call_falls_back() -> None:
    cases = non_held_out_cases("control_fixed_rules")
    assert cases, "no control_fixed_rules cases found"
    case = cases[0]
    request = request_from_case(case)
    llm = ScriptedLLM(response=_response([]))
    result = asyncio.run(run_one_call(tools_for_case(case), llm, request))
    assert result.trace.plan_rejected == "no_tool_call"
    assert result.final_limits == case["limits_minutes"]
    assert result.unknown_fields == ()
    assert result.trace.model_calls == 1
    fixed = asyncio.run(run_fixed_rules(tools_for_case(case), request))
    assert result.shortlist == fixed.shortlist

def test_exactly_one_model_call() -> None:
    cases = non_held_out_cases("control_fixed_rules")
    assert cases, "no control_fixed_rules cases found"
    case = cases[0]
    request = request_from_case(case)
    llm = ScriptedLLM(response=_response([_tool_call({"stretch": None, "unknown_fields": []})]))
    result = asyncio.run(run_one_call(tools_for_case(case), llm, request))
    assert llm.calls == 1
    assert result.trace.model_calls == 1

def test_constants() -> None:
    assert MIN_SHORTLIST_SIZE == 3
    assert PLAN_TIMEOUT_SECONDS == 20
    assert EMIT_SHORTLIST_PLAN.name == "emit_shortlist_plan"

def test_parse_returns_plan() -> None:
    cases = non_held_out_cases("control_fixed_rules")
    assert cases, "no control_fixed_rules cases found"
    request = request_from_case(cases[0])
    plan = parse_shortlist_plan(
        {"stretch": {"traveller": request.travellers[0].label, "max_minutes": 60}, "unknown_fields": ["cost"]},
        request,
    )
    assert isinstance(plan, ShortlistPlan)
    assert plan.stretch_traveller == request.travellers[0].label
    assert plan.stretch_max_minutes == 60
    assert plan.unknown_fields == ("cost",)
