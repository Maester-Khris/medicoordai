from __future__ import annotations

from collections.abc import Mapping

from models import TravelTimeResult
from services.shortlist.model import (
    HomeTimes,
    NearMiss,
    RunTrace,
    ShortlistRequest,
    ShortlistTools,
)
from services.shortlist.rules import fits, is_near_miss

MAX_HOMES_PER_CALL = 5
RETRYABLE_REASONS = frozenset({"provider_timeout", "provider_error", "rate_limited"})

def _chunk(ids: list[str], size: int) -> list[list[str]]:
    return [ids[i : i + size] for i in range(0, len(ids), size)]

async def collect_times(
    tools: ShortlistTools,
    request: ShortlistRequest,
    trace: RunTrace,
) -> dict[str, HomeTimes]:
    homes = tools.list_homes(request.facility_type)
    home_ids = [home.id for home in homes]
    times: dict[str, HomeTimes] = {home_id: {} for home_id in home_ids}

    for traveller in request.travellers:
        origin_id = traveller.start_id
        mode = traveller.mode
        label = traveller.label

        for batch in _chunk(home_ids, MAX_HOMES_PER_CALL):
            trace.tool_calls += 1
            output = await tools.travel_times(origin_id, batch, mode)
            for result in output.results:
                times[result.facility_id][label] = result

        retry_candidates: list[str] = []
        for home_id in home_ids:
            result = times[home_id].get(label)
            if result is None:
                times[home_id][label] = TravelTimeResult(
                    facility_id=home_id,
                    minutes=None,
                    status="unknown",
                    source="unavailable",
                    reason="provider_error",
                    attempts=0,
                )
                retry_candidates.append(home_id)
            elif result.status == "unknown" and result.reason in RETRYABLE_REASONS:
                retry_candidates.append(home_id)

        for batch in _chunk(retry_candidates, MAX_HOMES_PER_CALL):
            trace.tool_calls += 1
            output = await tools.travel_times(origin_id, batch, mode)
            trace.retries += len(batch)
            for result in output.results:
                times[result.facility_id][label] = result


    return times

def classify(
    times: dict[str, HomeTimes],
    limits: Mapping[str, int],
) -> tuple[tuple[str, ...], tuple[NearMiss, ...], tuple[str, ...]]:
    shortlist: list[str] = []
    near_misses: list[NearMiss] = []
    unverified: list[str] = []

    for home_id in sorted(times):
        home_times = times[home_id]
        if any(result.status == "unknown" for result in home_times.values()):
            unverified.append(home_id)
            continue
        if fits(home_times, limits):
            shortlist.append(home_id)
        elif is_near_miss(home_times, limits):
            near_misses.append(NearMiss(home_id=home_id, times=home_times))

    return tuple(shortlist), tuple(near_misses), tuple(unverified)
