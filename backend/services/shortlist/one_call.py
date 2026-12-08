from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from dataclasses import dataclass

from llm.base import BaseLLMClient, LLMMessage
from llm.tools import EMIT_SHORTLIST_PLAN
from services.shortlist.model import (
    RunTrace,
    ShortlistRequest,
    ShortlistResult,
    ShortlistTools,
)
from services.shortlist.script import classify, collect_times

MIN_SHORTLIST_SIZE = 3
PLAN_TIMEOUT_SECONDS = 20

KNOWN_FIELDS = ("language", "cost", "waitlist", "hours")

@dataclass(frozen=True)
class ShortlistPlan:
    stretch_traveller: str | None
    stretch_max_minutes: int | None
    unknown_fields: tuple[str, ...]

def parse_shortlist_plan(decoded: object, request: ShortlistRequest) -> ShortlistPlan | str:
    if not isinstance(decoded, Mapping):
        return "not_an_object"

    stretch = decoded.get("stretch")
    unknown_fields = decoded.get("unknown_fields")

    if stretch is not None:
        if not isinstance(stretch, Mapping):
            return "bad_field"
        traveller = stretch.get("traveller")
        max_minutes = stretch.get("max_minutes")
        if not isinstance(traveller, str) or traveller not in request.limits_minutes:
            return "unknown_traveller"
        if not isinstance(max_minutes, int) or isinstance(max_minutes, bool):
            return "stretch_not_above_limit"
        if max_minutes <= request.limits_minutes[traveller]:
            return "stretch_not_above_limit"

    if not isinstance(unknown_fields, list):
        return "bad_field"
    for field in unknown_fields:
        if field not in KNOWN_FIELDS:
            return "bad_field"

    return ShortlistPlan(
        stretch_traveller=stretch.get("traveller") if stretch else None,
        stretch_max_minutes=stretch.get("max_minutes") if stretch else None,
        unknown_fields=tuple(unknown_fields),
    )

async def _ask_for_plan(
    llm: BaseLLMClient,
    request: ShortlistRequest,
    trace: RunTrace,
) -> ShortlistPlan | str:
    traveller_lines = "\n".join(
        f"- {traveller.label}: {request.limits_minutes[traveller.label]} minutes"
        for traveller in request.travellers
    )
    system_prompt = (
        "You are a shortlist planner. Read the family's request once and emit a plan using the "
        "emit_shortlist_plan tool. Set stretch only when the request states a number of minutes one "
        "traveller can go to; otherwise stretch is null. List in unknown_fields every requested detail "
        "among language, cost, waitlist and hours. Never write answer text."
    )
    user_prompt = (
        f"Request: {request.request_text}\n\nTravellers and limits:\n{traveller_lines}"
    )

    trace.model_calls = 1
    try:
        response = await asyncio.wait_for(
            llm.chat(
                messages=[
                    LLMMessage(role="system", content=system_prompt),
                    LLMMessage(role="user", content=user_prompt),
                ],
                tools=[EMIT_SHORTLIST_PLAN],
                temperature=0.0,
                force_tool=EMIT_SHORTLIST_PLAN.name,
            ),
            PLAN_TIMEOUT_SECONDS,
        )
    except Exception:  # noqa: BLE001 - any provider failure means no plan, as in map_plan
        return "model_error"

    trace.tokens = (response.usage or {}).get("prompt_tokens", 0) + (
        response.usage or {}
    ).get("completion_tokens", 0)

    matched_call = None
    if response.tool_calls:
        for call in response.tool_calls:
            if isinstance(call, Mapping) and call.get("name") == EMIT_SHORTLIST_PLAN.name:
                matched_call = call
                break

    if matched_call is None:
        return "no_tool_call"

    raw_arguments = matched_call.get("arguments")
    if isinstance(raw_arguments, str):
        try:
            decoded = json.loads(raw_arguments)
        except ValueError:
            return "bad_json"
    elif isinstance(raw_arguments, dict):
        decoded = raw_arguments
    else:
        return "bad_json"

    return parse_shortlist_plan(decoded, request)

async def run_one_call(
    tools: ShortlistTools,
    llm: BaseLLMClient,
    request: ShortlistRequest,
) -> ShortlistResult:
    trace = RunTrace()
    plan_or_reason = await _ask_for_plan(llm, request, trace)

    plan: ShortlistPlan | None = None
    if isinstance(plan_or_reason, ShortlistPlan):
        plan = plan_or_reason
    else:
        trace.plan_rejected = plan_or_reason

    times = await collect_times(tools, request, trace)
    stated_limits = dict(request.limits_minutes)
    shortlist, near_misses, unverified = classify(times, stated_limits)

    final_limits = stated_limits
    if (
        plan is not None
        and plan.stretch_traveller is not None
        and len(shortlist) < MIN_SHORTLIST_SIZE
    ):
        final_limits = {**stated_limits, plan.stretch_traveller: plan.stretch_max_minutes}
        shortlist, near_misses, unverified = classify(times, final_limits)

    return ShortlistResult(
        shortlist=shortlist,
        near_misses=near_misses,
        unverified=unverified,
        final_limits=final_limits,
        unknown_fields=plan.unknown_fields if plan else (),
        questions_asked=(),
        trace=trace,
    )
