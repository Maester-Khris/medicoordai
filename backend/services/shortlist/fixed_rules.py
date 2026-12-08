from __future__ import annotations

from services.shortlist.model import (
    RunTrace,
    ShortlistRequest,
    ShortlistResult,
    ShortlistTools,
)
from services.shortlist.script import classify, collect_times


async def run_fixed_rules(
    tools: ShortlistTools,
    request: ShortlistRequest,
) -> ShortlistResult:
    """Run the fixed-rule shortlist method: collect, classify, no model, no questions."""
    trace = RunTrace()
    times = await collect_times(tools, request, trace)
    shortlist, near_misses, unverified = classify(times, request.limits_minutes)
    return ShortlistResult(
        shortlist=shortlist,
        near_misses=near_misses,
        unverified=unverified,
        final_limits=dict(request.limits_minutes),
        unknown_fields=(),
        questions_asked=(),
        trace=trace,
    )
