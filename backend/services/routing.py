"""Travel routes from one origin to a few candidate facilities.

One Geoapify Routing call per candidate, all awaited together on one async client. Route Matrix
is not used: it rejects the transit mode, and one Routing call already returns time, distance and
the road shape. A candidate whose call fails comes back with nulls; it never fails the others.

The API key travels in the query string, so an httpx error message contains it. Nothing here logs
an exception's text, only its type, and httpx's own request log is raised to WARNING.
"""
import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
import logging
import os
import random
from typing import TYPE_CHECKING

import httpx

from metrics import ROUTING_CALL_DURATION, timed
from services import geoapify_limiter, travel_time
from services.proximity import haversine_km

if TYPE_CHECKING:
    from llm.retry import RetryBudget

logger = logging.getLogger(__name__)
# httpx logs every request URL at INFO, and the Geoapify key is in the query string.
logging.getLogger("httpx").setLevel(logging.WARNING)


def routing_url() -> str:
    """
    Returns the Geoapify routing endpoint URL.
    Exists so a load test can point at a mock and is never set for guests.
    """
    # A blank value means "not set": it must not turn the address into a bare path.
    base = (os.environ.get("GEOAPIFY_BASE_URL", "").strip() or "https://api.geoapify.com").rstrip("/")
    return f"{base}/v1/routing"


GEOAPIFY_MODES: dict[str, str] = {"car": "drive", "bike": "bicycle", "walk": "walk", "bus": "transit"}
ROUTE_TIMEOUT = httpx.Timeout(8.0, connect=3.0)  # slowest observed call (transit) was 2.9 s

NO_ROUTE: dict[str, None] = {"eta_minutes": None, "distance_km": None, "geometry": None}


class RoutingNotConfigured(RuntimeError):
    """GEOAPIFY_API_KEY is not set."""


def _has_transit_step(properties: dict) -> bool:
    """Return True if any route step has a Transit* type; HTTP 200 under mode=transit is not evidence of transit."""
    if not isinstance(properties, dict):
        return False
    legs = properties.get("legs")
    if not isinstance(legs, list):
        return False
    for leg in legs:
        if not isinstance(leg, dict):
            continue
        steps = leg.get("steps")
        if not isinstance(steps, list):
            continue
        for step in steps:
            if not isinstance(step, dict):
                continue
            instruction = step.get("instruction")
            if isinstance(instruction, dict) and "type" in instruction:
                step_type = instruction["type"]
            else:
                step_type = step.get("type")
            if isinstance(step_type, str) and step_type.startswith("Transit"):
                return True
    return False


def _route_params(origin: dict[str, float], facility: dict, mode: str, key: str) -> dict[str, str]:
    params = {
        "waypoints": f"{origin['lat']},{origin['lng']}|{facility['lat']},{facility['lng']}",
        "mode": GEOAPIFY_MODES[mode],
        "apiKey": key,
    }
    if mode == "bus":
        params["details"] = "instruction_details"
    return params


def parse_route(payload: dict, *, mode: str | None = None) -> dict | None:
    """Geoapify Routing response -> eta, distance and [lat, lng] points, or None if unusable."""
    features = payload.get("features") or []
    if not features:
        return None
    properties = features[0].get("properties") or {}
    geometry = features[0].get("geometry") or {}

    if geometry.get("type") == "MultiLineString":
        lines = geometry.get("coordinates") or []
    elif geometry.get("type") == "LineString":
        lines = [geometry.get("coordinates") or []]
    else:
        lines = []
    points = [[point[1], point[0]] for line in lines for point in line]  # Geoapify sends [lng, lat]

    time_s = properties.get("time")
    distance_m = properties.get("distance")
    if len(points) < 2 or time_s is None or distance_m is None:
        return None
    route: dict = {
        "eta_minutes": round(time_s / 60),
        "distance_km": round(distance_m / 1000, 1),
        "geometry": points,
    }
    if mode == "bus":
        route["transit_step"] = _has_transit_step(properties)
    return route


async def _fetch_route(
    client: httpx.AsyncClient, key: str, origin: dict[str, float], facility: dict, mode: str
) -> dict | None:
    params = _route_params(origin, facility, mode, key)
    with timed(ROUTING_CALL_DURATION, mode=mode) as timing:
        try:
            response = await client.get(routing_url(), params=params)
            response.raise_for_status()
            parsed = parse_route(response.json(), mode=mode)
        except (httpx.HTTPError, ValueError, TypeError, KeyError, IndexError) as exc:
            timing.outcome = "timeout" if isinstance(exc, httpx.TimeoutException) else "error"
            status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            _log_failure(mode, facility, type(exc).__name__, status)
            return None
        if parsed is None:
            timing.outcome = "no_route"
            _log_failure(mode, facility, "NoRoute")
            return None
        # A 200 under mode=transit can be a walking-only route: never show it as a bus trip.
        # transit_step is internal and never leaves this module (RoutesResponse keeps its keys).
        if parsed.pop("transit_step", True) is not True:
            timing.outcome = "no_route"
            _log_failure(mode, facility, "NoTransitStep")
            return None
        return parsed


def _log_failure(mode: str, facility: dict, error_type: str, status: int | None = None) -> None:
    # The provider's status code is safe to log; its message and URL are not (the key is in the URL).
    logger.warning(
        "routing_candidate_failed",
        extra={"mode": mode, "facility_id": str(facility["id"]), "error_type": error_type, "status": status},
    )


async def routes_for(
    origin: dict[str, float],
    facilities: list[dict],
    mode: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[dict]:
    """One entry per facility, in the same order. `transport` exists for tests."""
    key = os.environ.get("GEOAPIFY_API_KEY", "").strip()
    if not key:
        raise RoutingNotConfigured("GEOAPIFY_API_KEY is not set")

    async with httpx.AsyncClient(timeout=ROUTE_TIMEOUT, transport=transport) as client:
        results = await asyncio.gather(
            *(_fetch_route(client, key, origin, facility, mode) for facility in facilities),
            return_exceptions=True,
        )

    routes: list[dict] = []
    for facility, result in zip(facilities, results):
        if isinstance(result, BaseException):  # anything _fetch_route did not expect
            _log_failure(mode, facility, type(result).__name__)
        found = result if isinstance(result, dict) else NO_ROUTE
        routes.append({"facility_id": str(facility["id"]), **found})
    return routes


def fastest_facility_id(routes: list[dict]) -> str | None:
    routed = [route for route in routes if route["eta_minutes"] is not None]
    if not routed:
        return None
    return min(routed, key=lambda route: route["eta_minutes"])["facility_id"]  # min keeps the first on a tie


def estimated_route(origin: dict[str, float], facility: dict, mode: str) -> dict:
    """
    Computes a degraded straight-line route estimate when the Geoapify request budget is spent,
    providing non-zero ETA and distance so callers can still rank and display options.
    """
    dist_km = haversine_km(origin["lat"], origin["lng"], facility["lat"], facility["lng"])
    eta_min = max(1, round(travel_time.estimate_minutes(dist_km, mode)))
    return {
        "facility_id": str(facility["id"]),
        "eta_minutes": eta_min,
        "distance_km": round(dist_km, 1),
        "geometry": None,
        "estimated": True,
    }


@dataclass(frozen=True)
class RouteFetchOutcome:
    """Typed outcome of a bounded-retry route fetch so callers distinguish failure kinds."""

    route: dict | None
    status: int | None
    error_type: str | None
    attempts: int


def _is_retryable_failure(error_type: str | None, status: int | None) -> bool:
    """Retry only transient 429/5xx/transport errors; client errors and timeouts repeat waste."""
    if error_type == "Transport":
        return True
    return error_type == "HTTPStatus" and status is not None and (status == 429 or status >= 500)


def _retry_delay(retry_after: str | None) -> float:
    """Cap retry backoff at 1s with jitter to prevent synchronized retry storms."""
    if retry_after is not None:
        try:
            seconds = float(retry_after)
        except ValueError:
            seconds = None
        if seconds is not None and 0.0 <= seconds <= 1.0:
            return min(1.0, seconds)
    return min(1.0, random.uniform(0, 0.5))


async def _attempt_route(
    client: httpx.AsyncClient,
    key: str,
    origin: dict[str, float],
    facility: dict,
    mode: str,
) -> tuple[dict | None, int | None, str | None, str | None]:
    """Execute one Geoapify Routing call and classify failures without logging secrets."""
    params = _route_params(origin, facility, mode, key)
    with timed(ROUTING_CALL_DURATION, mode=mode) as timing:  # keep latency metric consistent with _fetch_route
        try:
            response = await client.get(routing_url(), params=params)  # same routing_url() helper as _fetch_route
            response.raise_for_status()
            parsed = parse_route(response.json(), mode=mode)
        except httpx.TimeoutException:
            timing.outcome = "timeout"
            _log_failure(mode, facility, "Timeout")
            return None, None, "Timeout", None
        except httpx.HTTPStatusError as exc:
            timing.outcome = "error"
            status = exc.response.status_code
            _log_failure(mode, facility, "HTTPStatus", status)
            return None, status, "HTTPStatus", exc.response.headers.get("Retry-After")
        except (httpx.ConnectError, httpx.RemoteProtocolError, httpx.TransportError):
            timing.outcome = "error"
            _log_failure(mode, facility, "Transport")
            return None, None, "Transport", None
        except (ValueError, TypeError, KeyError, IndexError):
            timing.outcome = "no_route"
            _log_failure(mode, facility, "NoRoute")
            return None, None, "NoRoute", None
        if parsed is None:
            timing.outcome = "no_route"
            _log_failure(mode, facility, "NoRoute")
            return None, None, "NoRoute", None
        return parsed, None, None, None


async def _fetch_route_with_meta(
    client: httpx.AsyncClient,
    key: str,
    origin: dict[str, float],
    facility: dict,
    mode: str,
    *,
    priority: bool,
    retry_budget: "RetryBudget",
    sleep: Callable[[float], Awaitable[None]],
) -> RouteFetchOutcome:
    """Fetch one candidate route with token-gated, budget-capped single retry against retry storms."""
    # Gate every attempt on the token bucket so retries cannot exceed the Geoapify plan rate.
    if not geoapify_limiter.take(1, priority):
        _log_failure(mode, facility, "RateLimited")
        return RouteFetchOutcome(None, None, "RateLimited", 0)

    retry_budget.record_call()
    route, status, error_type, retry_after = await _attempt_route(client, key, origin, facility, mode)
    if error_type is None:
        return RouteFetchOutcome(route, None, None, 1)

    if not _is_retryable_failure(error_type, status):
        return RouteFetchOutcome(None, status, error_type, 1)

    # Require both process-wide retry budget and a fresh limiter token before retrying once.
    if not (retry_budget.allow_retry() and geoapify_limiter.take(1, priority)):
        return RouteFetchOutcome(None, status, error_type, 1)

    await sleep(_retry_delay(retry_after))
    route, status, error_type, _ = await _attempt_route(client, key, origin, facility, mode)
    return RouteFetchOutcome(route, status, error_type, 2)


async def routes_with_meta(
    origin: dict[str, float],
    facilities: list[dict],
    mode: str,
    *,
    priority: bool,
    retry_budget: "RetryBudget",
    transport: httpx.AsyncBaseTransport | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> list[RouteFetchOutcome]:
    """Fetch candidate routes concurrently while bounding retries and exposing failure reasons."""
    key = os.environ.get("GEOAPIFY_API_KEY", "").strip()
    if not key:
        raise RoutingNotConfigured("GEOAPIFY_API_KEY is not set")

    async with httpx.AsyncClient(timeout=ROUTE_TIMEOUT, transport=transport) as client:  # same ROUTE_TIMEOUT as routes_for
        results = await asyncio.gather(
            *(
                _fetch_route_with_meta(
                    client,
                    key,
                    origin,
                    facility,
                    mode,
                    priority=priority,
                    retry_budget=retry_budget,
                    sleep=sleep,
                )
                for facility in facilities
            ),
            return_exceptions=True,
        )

    outcomes: list[RouteFetchOutcome] = []
    for facility, result in zip(facilities, results):
        if isinstance(result, BaseException):
            _log_failure(mode, facility, type(result).__name__)
            outcomes.append(RouteFetchOutcome(None, None, "Transport", 1))
        else:
            outcomes.append(result)
    return outcomes

