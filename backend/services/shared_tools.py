"""Shared tool runtime: facility search, details, and travel times.

Why this exists: every tool call must respect a per-run call cap and deadline,
record a small trace that never leaks location data, share one verification
rule, and strictly label confirmed vs estimated vs unknown travel times.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from starlette.concurrency import run_in_threadpool

import config
from llm.retry import RetryBudget
from models import (
    FacilityDetail,
    FacilityDetailsInput,
    FacilityDetailsOutput,
    FacilitySearchHit,
    SearchFacilitiesInput,
    SearchFacilitiesOutput,
    TravelTimeReason,
    TravelTimeResult,
    TravelTimesInput,
    TravelTimeSource,
    TravelTimesOutput,
)
from services import routing, travel_time
from services.facilities import ensure_loaded
from services.proximity import haversine_km
from services.recorded_routes import RecordedRouteProvider
from services.routing import RouteFetchOutcome, RoutingNotConfigured
from services.wait_cache import current_wait


class ToolCapExceeded(RuntimeError):
    """Raised when the per-run tool call cap is reached."""


class ToolDeadlineExceeded(RuntimeError):
    """Raised when the per-run deadline has passed."""


class FacilitiesUnavailable(RuntimeError):
    """Raised when the facility cache cannot be loaded."""


RouteProvider = Callable[[dict, list[dict], str], Awaitable[list[RouteFetchOutcome]]]

_ERROR_REASON_MAP: dict[str, TravelTimeReason] = {
    "RateLimited": "rate_limited",
    "Timeout": "provider_timeout",
    "NoRoute": "no_route",
}


@dataclass(frozen=True)
class ToolCallTrace:
    """Immutable record of one tool call.

    Holds no coordinates, distances, or minutes so traces never leak where a
    person is.
    """

    tool: str
    origin_present: bool
    facility_ids: tuple[str, ...]
    status_counts: dict[str, int]
    attempts: int
    retries: int
    duration_ms: int


@dataclass
class ToolContext:
    """Per-run tool context. One context per run; arms never share counters."""

    max_tool_calls: int
    max_route_calls: int
    deadline_s: float
    priority: bool = False
    route_provider: RouteProvider | None = None
    retry_budget: RetryBudget = field(
        default_factory=lambda: RetryBudget(percent=config.retry_budget_percent())
    )
    clock: Callable[[], float] = time.monotonic
    traces: list[ToolCallTrace] = field(default_factory=list)

    tool_calls_used: int = 0
    route_calls_used: int = 0
    started_at: float = field(init=False)

    def __post_init__(self) -> None:
        self.started_at = self.clock()


class ToolRuntime:
    """Shared tool runtime for facility search, details, and travel times."""

    def __init__(self, ctx: ToolContext) -> None:
        self.ctx = ctx

    # -- private helpers -------------------------------------------------

    def _begin(self, tool: str) -> float:
        """Enforce deadline and cap, then count the call and return start time."""
        if self.ctx.clock() - self.ctx.started_at > self.ctx.deadline_s:
            raise ToolDeadlineExceeded(f"deadline exceeded for {tool}")
        if self.ctx.tool_calls_used >= self.ctx.max_tool_calls:
            raise ToolCapExceeded(f"tool cap exceeded for {tool}")
        self.ctx.tool_calls_used += 1
        return self.ctx.clock()

    def _record(
        self,
        start: float,
        tool: str,
        origin_present: bool,
        facility_ids: tuple[str, ...],
        status_counts: dict[str, int],
        attempts: int,
        retries: int,
    ) -> None:
        duration_ms = int((self.ctx.clock() - start) * 1000)
        self.ctx.traces.append(
            ToolCallTrace(
                tool=tool,
                origin_present=origin_present,
                facility_ids=facility_ids,
                status_counts=status_counts,
                attempts=attempts,
                retries=retries,
                duration_ms=duration_ms,
            )
        )

    @staticmethod
    def _verification(row: dict) -> tuple[str, str | None]:
        """verified when phone is truthy or weekday_hours is non-empty."""
        phone = row.get("phone")
        hours = row.get("weekday_hours") or []
        if phone or hours:
            return "verified", None
        return "unverified", "missing_contact_and_hours"

    @staticmethod
    def _fallback_result(
        facility_id: str,
        origin: dict[str, float],
        row: dict,
        mode: str,
        allow_estimate_fallback: bool,
        reason: TravelTimeReason,
        attempts: int,
    ) -> TravelTimeResult:
        """Build an estimated or unknown travel-time result without reading any H3 cache."""
        if not allow_estimate_fallback:
            return TravelTimeResult(
                facility_id=facility_id,
                minutes=None,
                status="unknown",
                source="unavailable",
                reason=reason,
                attempts=attempts,
            )
        dist_km = haversine_km(origin["lat"], origin["lng"], row["lat"], row["lng"])
        minutes = max(1, round(travel_time.estimate_minutes(dist_km, mode)))
        return TravelTimeResult(
            facility_id=facility_id,
            minutes=minutes,
            status="estimated",
            source="haversine_fallback",
            reason=reason,
            attempts=attempts,
        )

    async def _call_route_provider(
        self,
        origin: dict[str, float],
        facilities: list[dict],
        mode: str,
    ) -> tuple[list[RouteFetchOutcome], TravelTimeSource]:
        """Enforce the per-run route cap and invoke the configured or default provider."""
        if self.ctx.route_calls_used >= self.ctx.max_route_calls:
            raise ToolCapExceeded("route call cap exceeded for get_travel_times")
        self.ctx.route_calls_used += 1

        provider = self.ctx.route_provider
        if provider is not None:
            source: TravelTimeSource = (
                "recorded" if isinstance(provider, RecordedRouteProvider) else "geoapify_live"
            )
            outcomes = await provider(origin, facilities, mode)
            return outcomes, source

        outcomes = await routing.routes_with_meta(
            origin,
            facilities,
            mode,
            priority=self.ctx.priority,
            retry_budget=self.ctx.retry_budget,
        )
        return outcomes, "geoapify_live"

    @classmethod
    def _result_from_outcome(
        cls,
        facility_id: str,
        origin: dict[str, float],
        row: dict,
        mode: str,
        allow_estimate_fallback: bool,
        outcome: RouteFetchOutcome,
        confirmed_source: TravelTimeSource,
    ) -> TravelTimeResult:
        """Convert one provider outcome into a confirmed, estimated, or unknown result."""
        if outcome.route is not None and outcome.route.get("eta_minutes") is not None:
            if mode == "bus" and outcome.route.get("transit_step") is not True:
                return cls._fallback_result(
                    facility_id=facility_id,
                    origin=origin,
                    row=row,
                    mode=mode,
                    allow_estimate_fallback=allow_estimate_fallback,
                    reason="no_transit_step",
                    attempts=outcome.attempts,
                )
            return TravelTimeResult(
                facility_id=facility_id,
                minutes=outcome.route["eta_minutes"],
                status="confirmed",
                source=confirmed_source,
                reason="ok",
                attempts=outcome.attempts,
            )
        # Geoapify returns HTTP 400 ("No path could be found") when no route exists.
        if outcome.error_type == "HTTPStatus" and outcome.status == 400:
            reason: TravelTimeReason = "no_route"
        else:
            reason = _ERROR_REASON_MAP.get(outcome.error_type or "", "provider_error")
        return cls._fallback_result(
            facility_id=facility_id,
            origin=origin,
            row=row,
            mode=mode,
            allow_estimate_fallback=allow_estimate_fallback,
            reason=reason,
            attempts=outcome.attempts,
        )

    # -- public tools ----------------------------------------------------

    def search_facilities(self, inp: SearchFacilitiesInput) -> SearchFacilitiesOutput:
        """Search facilities near an origin, filtered by radius/category/wait."""
        start = self._begin("search_facilities")
        facility_ids: list[str] = []
        status_counts: dict[str, int] = {}
        try:
            rows = ensure_loaded()
            if rows is None:
                raise FacilitiesUnavailable("facility cache is not loaded")

            hits: list[FacilitySearchHit] = []

            wait_map = current_wait().wait_map

            for row in rows:
                lat = row.get("lat")
                lng = row.get("lng")
                if lat is None or lng is None:
                    continue

                distance_km = haversine_km(inp.origin.lat, inp.origin.lng, lat, lng)
                if distance_km > inp.radius_km:
                    continue
                if inp.category != "all" and row.get("category") != inp.category:
                    continue

                wait_entry = wait_map.get(str(row.get("id")), {})
                wait_minutes = wait_entry.get("wait_minutes")
                if inp.max_wait_minutes is not None and wait_minutes is not None and wait_minutes > inp.max_wait_minutes:
                    continue

                status, _ = self._verification(row)
                status_counts[status] = status_counts.get(status, 0) + 1

                facility_ids.append(str(row.get("id")))
                hits.append(
                    FacilitySearchHit(
                        facility_id=str(row.get("id")),
                        name=row.get("name", ""),
                        category=row.get("category"),
                        address=row.get("address", ""),
                        phone=row.get("phone"),
                        distance_km=round(distance_km, 2),
                        wait_minutes=wait_minutes,
                        verification_status=status,
                    )
                )

            total_matched = len(hits)
            limited = hits[: inp.limit]
            truncated = total_matched > inp.limit

            return SearchFacilitiesOutput(
                facilities=limited,
                total_matched=total_matched,
                truncated=truncated,
            )
        finally:
            self._record(
                start=start,
                tool="search_facilities",
                origin_present=True,
                facility_ids=tuple(facility_ids),
                status_counts=status_counts,
                attempts=1,
                retries=0,
            )

    def get_facility_details(self, inp: FacilityDetailsInput) -> FacilityDetailsOutput:
        """Return facility details in input order, reporting unknown ids."""
        start = self._begin("get_facility_details")
        facility_ids: list[str] = []
        status_counts: dict[str, int] = {}
        try:
            rows = ensure_loaded()
            if rows is None:
                raise FacilitiesUnavailable("facility cache is not loaded")

            by_id = {str(row.get("id")): row for row in rows}
            wait_map = current_wait().wait_map
            details: list[FacilityDetail] = []
            not_found_ids: list[str] = []

            for fid in inp.facility_ids:
                facility_ids.append(fid)
                row = by_id.get(fid)
                # A row without coordinates cannot fill the contract (lat and lng are numbers):
                # report it as not found instead of inventing a position.
                if row is None or row.get("lat") is None or row.get("lng") is None:
                    not_found_ids.append(fid)
                    continue

                status, reason = self._verification(row)
                status_counts[status] = status_counts.get(status, 0) + 1

                details.append(
                    FacilityDetail(
                        facility_id=str(row.get("id")),
                        name=row.get("name", ""),
                        category=row.get("category"),
                        address=row.get("address", ""),
                        phone=row.get("phone"),
                        wait_minutes=wait_map.get(fid, {}).get("wait_minutes"),
                        verification_status=status,
                        lat=row.get("lat", 0.0),
                        lng=row.get("lng", 0.0),
                        weekday_hours=list(row.get("weekday_hours") or []),
                        open_now=None,
                        unverified_reason=reason,
                    )
                )

            return FacilityDetailsOutput(
                facilities=details,
                not_found_ids=not_found_ids,
            )
        finally:
            self._record(
                start=start,
                tool="get_facility_details",
                origin_present=False,
                facility_ids=tuple(facility_ids),
                status_counts=status_counts,
                attempts=1,
                retries=0,
            )

    async def get_travel_times(self, inp: TravelTimesInput) -> TravelTimesOutput:
        """Fetch confirmed or fallback travel times in input order with strict labelling."""
        start = self._begin("get_travel_times")
        facility_ids = tuple(inp.facility_ids)
        status_counts: dict[str, int] = {}
        attempts = 0
        retries = 0
        try:
            # A cold cache reads the database: keep that blocking read off the event loop.
            rows = await run_in_threadpool(ensure_loaded)
            if rows is None:
                raise FacilitiesUnavailable("facility cache is not loaded")

            by_id = {str(row.get("id")): row for row in rows}
            origin_dict = {"lat": inp.origin.lat, "lng": inp.origin.lng}

            results_by_id: dict[str, TravelTimeResult] = {}
            routable: list[tuple[str, dict]] = []
            for fid in inp.facility_ids:
                row = by_id.get(fid)
                if row is None or row.get("lat") is None or row.get("lng") is None:
                    results_by_id[fid] = TravelTimeResult(
                        facility_id=fid,
                        minutes=None,
                        status="unknown",
                        source="unavailable",
                        reason="missing_coords",
                        attempts=0,
                    )
                else:
                    routable.append((fid, row))

            if routable:
                if inp.mode == "bus" and not config.geoapify_transit_confirmed():
                    for fid, row in routable:
                        results_by_id[fid] = self._fallback_result(
                            facility_id=fid,
                            origin=origin_dict,
                            row=row,
                            mode=inp.mode,
                            allow_estimate_fallback=inp.allow_estimate_fallback,
                            reason="mode_unverified",
                            attempts=0,
                        )
                else:
                    routable_rows = [row for _, row in routable]
                    try:
                        outcomes, confirmed_source = await self._call_route_provider(
                            origin_dict, routable_rows, inp.mode
                        )
                    except RoutingNotConfigured:
                        for fid, row in routable:
                            results_by_id[fid] = self._fallback_result(
                                facility_id=fid,
                                origin=origin_dict,
                                row=row,
                                mode=inp.mode,
                                allow_estimate_fallback=inp.allow_estimate_fallback,
                                reason="not_configured",
                                attempts=0,
                            )
                    else:
                        # An injected provider must return one outcome per facility; a short answer
                        # becomes provider_error for the rest instead of a KeyError.
                        missing = len(routable) - len(outcomes)
                        if missing > 0:
                            outcomes = [*outcomes, *[RouteFetchOutcome(None, None, "BadProvider", 0)] * missing]
                        for (fid, row), outcome in zip(routable, outcomes, strict=False):
                            results_by_id[fid] = self._result_from_outcome(
                                facility_id=fid,
                                origin=origin_dict,
                                row=row,
                                mode=inp.mode,
                                allow_estimate_fallback=inp.allow_estimate_fallback,
                                outcome=outcome,
                                confirmed_source=confirmed_source,
                            )

            results = [results_by_id[fid] for fid in inp.facility_ids]
            for res in results:
                status_counts[res.status] = status_counts.get(res.status, 0) + 1
                attempts += res.attempts
                retries += max(0, res.attempts - 1)

            degraded = any(res.status != "confirmed" for res in results)
            return TravelTimesOutput(mode=inp.mode, results=results, degraded=degraded)
        finally:
            self._record(
                start=start,
                tool="get_travel_times",
                origin_present=True,
                facility_ids=facility_ids,
                status_counts=status_counts,
                attempts=attempts,
                retries=retries,
            )
