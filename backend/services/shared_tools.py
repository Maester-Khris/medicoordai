"""Shared tool runtime: facility search and details.

Why this exists: every tool call must respect a per-run call cap and deadline,
record a small trace that never leaks location data, and share one verification
rule. Travel times are intentionally not implemented here (Task 5b).
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import config
from llm.retry import RetryBudget
from models import (
    FacilityDetail,
    FacilityDetailsInput,
    FacilityDetailsOutput,
    FacilitySearchHit,
    SearchFacilitiesInput,
    SearchFacilitiesOutput,
)
from services.facilities import ensure_loaded
from services.proximity import haversine_km
from services.routing import RouteFetchOutcome
from services.wait_cache import current_wait


class ToolCapExceeded(RuntimeError):
    """Raised when the per-run tool call cap is reached."""


class ToolDeadlineExceeded(RuntimeError):
    """Raised when the per-run deadline has passed."""


class FacilitiesUnavailable(RuntimeError):
    """Raised when the facility cache cannot be loaded."""


RouteProvider = Callable[[dict, list[dict], str], Awaitable[list[RouteFetchOutcome]]]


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
    """Synchronous shared tool runtime for search and details."""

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
                if row is None:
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

    # Placeholder for Task 5b: get_travel_times is intentionally not implemented here.
    # def get_travel_times(self, inp: TravelTimesInput) -> TravelTimesOutput:
    #     raise NotImplementedError("travel times are added in Task 5b")
