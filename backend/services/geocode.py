"""Public landing-page address geocoding backed by Geoapify and a Redis cache/credit pool.

Credits are a shared daily budget: cache hits are free, misses count against the daily cap
before any outbound call is made, and Redis failures fail closed so we never spend Geoapify
credits uncapped.
"""

import hashlib
import json
import logging
import math
import os
import re
import time
from datetime import datetime, timezone
from typing import Literal

import httpx

from config import DOWNTOWN_TORONTO, lookup_bbox, lookup_daily_cap, lookup_min_confidence
from models import GeocodeResult
from services.wait_times import redis_client

logger = logging.getLogger(__name__)
# httpx logs every request URL at INFO, and the Geoapify key and query text are in the query string.
logging.getLogger("httpx").setLevel(logging.WARNING)

GeocodeFailureCode = Literal["not_found", "daily_cap", "unavailable"]

HIT_TTL_SECONDS = 30 * 86400
NOT_FOUND_TTL_SECONDS = 3600
CREDITS_TTL_SECONDS = 2 * 86400
# Geoapify answers in 0.8 to 4 s depending on the minute (measured 2026-12-01), so 3 s failed valid queries.
GEOCODE_TIMEOUT_SECONDS = 5.0
GEOCODE_ATTEMPTS = 2  # one retry, on a timeout only; each attempt counts as a credit

_NON_WORD_OR_SPACE_RE = re.compile(r"[^\w\s]")


class GeocodeFailure(Exception):
    def __init__(self, code: GeocodeFailureCode) -> None:
        self.code: GeocodeFailureCode = code
        super().__init__(code)


def normalize_query(text: str) -> str:
    return " ".join(_NON_WORD_OR_SPACE_RE.sub(" ", text.lower()).split())


def _cache_key(normalized: str) -> str:
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:32]
    return f"geocode:cache:{digest}"


def _credits_key(now: float) -> str:
    day = datetime.fromtimestamp(now, tz=timezone.utc).strftime("%Y%m%d")
    return f"geocode:credits:{day}"


def _geocode_url() -> str:
    base = (os.environ.get("GEOAPIFY_BASE_URL", "").strip() or "https://api.geoapify.com").rstrip("/")
    return f"{base}/v1/geocode/search"


def _in_bbox(lat: float, lng: float, bbox: tuple[float, float, float, float]) -> bool:
    """Re-check bounds locally because Geoapify's rect filter is only a hint."""
    lng1, lat1, lng2, lat2 = bbox
    return lng1 <= lng <= lng2 and lat1 <= lat <= lat2


def _confident_enough(entry: dict[str, object]) -> bool:
    """Geoapify always returns a best guess; rank.confidence says how well it fits the text. Missing or malformed
    counts as not confident, so a changed response shape fails towards 'not found' and not towards a wrong pin."""
    rank = entry.get("rank")
    confidence = rank.get("confidence") if isinstance(rank, dict) else None
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
        return False
    return confidence >= lookup_min_confidence()


def _store_cache(key: str, payload: dict[str, object], ttl: int) -> None:
    try:
        redis_client.set(key, json.dumps(payload), ex=ttl)
    except Exception as exc:
        logger.warning("geocode_cache_write_failed", extra={"error_type": type(exc).__name__})


def _parse_cached(raw: str) -> GeocodeResult | Literal["not_found"] | None:
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    if data.get("not_found") is True:
        return "not_found"
    if "lat" in data and "lng" in data and "label" in data:
        try:
            return GeocodeResult(
                lat=data["lat"],
                lng=data["lng"],
                label=data["label"],
            )
        except (ValueError, TypeError):
            return None
    return None


async def geocode(
    text: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    now: float | None = None,
) -> tuple[GeocodeResult, bool]:
    """Resolve an address to a GeocodeResult and whether it came from cache.

    Fails closed when Redis is unreachable (never falls through to Geoapify uncounted) and
    increments the daily credit counter before making the HTTP request so concurrent misses
    cannot overrun the cap.
    """
    normalized = normalize_query(text)
    if not normalized:
        raise ValueError("geocode query is empty after normalization")

    cache_key = _cache_key(normalized)
    try:
        cached_raw = redis_client.get(cache_key)
    except Exception as exc:
        logger.warning("geocode_cache_read_failed", extra={"error_type": type(exc).__name__})
        raise GeocodeFailure("unavailable") from None

    if cached_raw is not None:
        cached = _parse_cached(cached_raw)
        if cached == "not_found":
            raise GeocodeFailure("not_found")
        if isinstance(cached, GeocodeResult):
            return (cached, True)

    api_key = os.environ.get("GEOAPIFY_API_KEY", "").strip()
    if not api_key:
        raise GeocodeFailure("unavailable")

    ts = time.time() if now is None else now
    credits_key = _credits_key(ts)

    def spend_credit() -> None:
        try:
            used_credits = redis_client.incr(credits_key)
            redis_client.expire(credits_key, CREDITS_TTL_SECONDS)
        except Exception as exc:
            logger.warning("geocode_credit_check_failed", extra={"error_type": type(exc).__name__})
            raise GeocodeFailure("unavailable") from None
        if used_credits > lookup_daily_cap():
            raise GeocodeFailure("daily_cap")

    bbox = lookup_bbox()
    params = {
        "text": normalized,
        "limit": "1",
        "format": "json",
        "filter": "rect:" + ",".join(str(coord) for coord in bbox),
        "bias": f"proximity:{DOWNTOWN_TORONTO['lng']},{DOWNTOWN_TORONTO['lat']}",
        "apiKey": api_key,
    }

    payload: object = None
    for attempt in range(GEOCODE_ATTEMPTS):
        spend_credit()
        try:
            async with httpx.AsyncClient(timeout=GEOCODE_TIMEOUT_SECONDS, transport=transport) as client:
                response = await client.get(_geocode_url(), params=params)
                response.raise_for_status()
                payload = response.json()
            break
        except (httpx.HTTPError, ValueError) as exc:
            status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            logger.warning(
                "geocode_request_failed",
                extra={"error_type": type(exc).__name__, "status": status, "attempt": attempt + 1},
            )
            if isinstance(exc, httpx.TimeoutException) and attempt + 1 < GEOCODE_ATTEMPTS:
                continue
            raise GeocodeFailure("unavailable") from None

    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        logger.warning("geocode_response_invalid", extra={"reason": "unexpected_shape"})
        raise GeocodeFailure("unavailable")

    results = payload["results"]
    if not results:
        _store_cache(cache_key, {"not_found": True}, NOT_FOUND_TTL_SECONDS)
        raise GeocodeFailure("not_found")

    first = results[0]
    if not isinstance(first, dict):
        logger.warning("geocode_response_invalid", extra={"reason": "unexpected_entry"})
        raise GeocodeFailure("unavailable")

    if not _confident_enough(first):
        _store_cache(cache_key, {"not_found": True}, NOT_FOUND_TTL_SECONDS)
        raise GeocodeFailure("not_found")

    try:
        raw_lat = first["lat"]
        raw_lon = first["lon"]
        label = first["formatted"]
        if isinstance(raw_lat, bool) or isinstance(raw_lon, bool) or not isinstance(label, str):
            raise TypeError("invalid field type")
        lat = float(raw_lat)
        lng = float(raw_lon)
        if not (math.isfinite(lat) and math.isfinite(lng)):
            raise ValueError("non-finite coordinates")
        result = GeocodeResult(lat=lat, lng=lng, label=label)
    except (KeyError, TypeError, ValueError):
        logger.warning("geocode_response_invalid", extra={"reason": "invalid_fields"})
        raise GeocodeFailure("unavailable") from None

    if not _in_bbox(result.lat, result.lng, bbox):
        _store_cache(cache_key, {"not_found": True}, NOT_FOUND_TTL_SECONDS)
        raise GeocodeFailure("not_found")

    _store_cache(
        cache_key,
        {"lat": result.lat, "lng": result.lng, "label": result.label},
        HIT_TTL_SECONDS,
    )
    return (result, False)
