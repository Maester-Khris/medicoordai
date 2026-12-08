from __future__ import annotations

from collections.abc import Mapping

from services.shortlist.model import HomeTimes

NEAR_MISS_MAX_OVER_MINUTES = 10

def fits(times: HomeTimes, limits: Mapping[str, int]) -> bool:
    """Every traveller must fit within their limit (estimated counts; unknown never fits)."""
    for label, limit in limits.items():
        result = times.get(label)
        if result is None or result.status == "unknown" or result.minutes is None:
            return False
        if result.minutes > limit:
            return False
    return True

def is_near_miss(times: HomeTimes, limits: Mapping[str, int]) -> bool:
    """Does not fit, but would fit if every limit were raised by the cutoff."""
    if fits(times, limits):
        return False
    raised = {label: limit + NEAR_MISS_MAX_OVER_MINUTES for label, limit in limits.items()}
    return fits(times, raised)
