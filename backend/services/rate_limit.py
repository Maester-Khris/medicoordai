"""Fixed-window rate limit for the demo: chat (LLM quota) and routes (Geoapify quota), one bucket each.

Per guest and per IP, in Redis. The IP is hashed before it becomes a key and the key lives one
window; it is never written to Postgres or to logs. If Redis is unreachable the limiter allows
the request: a broken limiter must not take the demo down.
"""
import hashlib
import logging
import time

import sentry_sdk
from fastapi.responses import JSONResponse
from starlette.requests import Request

from config import env_int, trusted_ip_header
from services.wait_times import redis_client

logger = logging.getLogger(__name__)

WINDOW_SECONDS = 600
GUEST_LIMIT = 10
IP_LIMIT = 30
# One conversation can change travel mode several times, so routes get six times the chat allowance.
ROUTES_GUEST_LIMIT = 60
ROUTES_IP_LIMIT = 180
LLM_BUSY_RETRY_SECONDS = 60
# Public address lookup: a typist retries within seconds, so a minute-long window recovers faster than 600 s.
LOOKUP_WINDOW_SECONDS = 60
LOOKUP_IP_LIMIT = 20


def client_ip(request: Request) -> str:
    """The caller's address for rate limits. Trusts exactly one proxy-set header (TRUSTED_IP_HEADER), because a
    client can type any other: by default the right-most X-Forwarded-For hop, which our proxy appends."""
    if trusted_ip_header() == "x-real-ip":
        real_ip = request.headers.get("x-real-ip", "").strip()
        if real_ip:
            return real_ip
    else:
        forwarded = [part.strip() for part in request.headers.get("x-forwarded-for", "").split(",") if part.strip()]
        if forwarded:
            return forwarded[-1]
    return request.client.host if request.client else "unknown"


# bucket -> (guest setting, guest default, IP setting, IP default)
_BUCKET_SETTINGS: dict[str, tuple[str, int, str, int]] = {
    "chat": ("RATE_LIMIT_CHAT_GUEST", GUEST_LIMIT, "RATE_LIMIT_CHAT_IP", IP_LIMIT),
    "routes": ("RATE_LIMIT_ROUTES_GUEST", ROUTES_GUEST_LIMIT, "RATE_LIMIT_ROUTES_IP", ROUTES_IP_LIMIT),
    "lookup": ("", 0, "RATE_LIMIT_LOOKUP_IP", LOOKUP_IP_LIMIT),  # no guest: the route is public
    "map_plan": ("RATE_LIMIT_MAP_PLAN_GUEST", 30, "RATE_LIMIT_MAP_PLAN_IP", 90),  # guesses, tune after the shadow run
}


def window_seconds(bucket: str) -> int:
    return LOOKUP_WINDOW_SECONDS if bucket == "lookup" else WINDOW_SECONDS


def limits_for(bucket: str) -> tuple[int, int]:
    """(guest limit, IP limit) for a bucket: the constants above unless the environment overrides
    them. The overrides exist for load tests on staging; guests keep the defaults."""
    guest_setting, guest_default, ip_setting, ip_default = _BUCKET_SETTINGS.get(bucket, _BUCKET_SETTINGS["chat"])
    guest_limit = env_int(guest_setting, guest_default) if guest_setting else guest_default
    return guest_limit, env_int(ip_setting, ip_default)


def check_rate_limit(
    guest_id: str | None,
    ip: str,
    now: float | None = None,
    *,
    bucket: str = "chat",
    guest_limit: int | None = None,
    ip_limit: int | None = None,
) -> int | None:
    """Counts this request in `bucket`. Returns seconds until the window ends when over a limit, else None.

    Limits come from `limits_for(bucket)` unless passed explicitly.
    """
    default_guest_limit, default_ip_limit = limits_for(bucket)
    guest_limit = default_guest_limit if guest_limit is None else guest_limit
    ip_limit = default_ip_limit if ip_limit is None else ip_limit
    now = time.time() if now is None else now
    seconds = window_seconds(bucket)
    window = int(now // seconds)
    ip_hash = hashlib.sha256(ip.encode()).hexdigest()[:32]
    limits = [(f"rl:{bucket}:ip:{ip_hash}:{window}", ip_limit)]
    if guest_id is not None:
        limits.insert(0, (f"rl:{bucket}:guest:{guest_id}:{window}", guest_limit))
    try:
        pipe = redis_client.pipeline()
        for key, _ in limits:
            pipe.incr(key)
            pipe.expire(key, seconds)
        counts = pipe.execute()[0::2]
    except Exception as exc:
        logger.warning("rate_limit_unavailable", extra={"error_type": type(exc).__name__})
        sentry_sdk.capture_message("rate limiter unavailable, allowing requests", level="warning")
        return None

    if any(count > limit for count, (_, limit) in zip(counts, limits)):
        return seconds - int(now % seconds)
    return None


def busy_response(retry_after: int) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={"code": "busy", "retry_after": retry_after},
        headers={"Retry-After": str(retry_after)},
    )
