"""Demo-mode switch and constants. Read through functions so tests can flip the environment."""
import json
import logging
import os
from typing import Literal

logger = logging.getLogger(__name__)

DOWNTOWN_TORONTO: dict[str, float] = {"lat": 43.6532, "lng": -79.3832}
ALL_MODES: list[str] = ["car", "bike", "bus", "walk"]
DEMO_MODES: list[str] = ["car", "bike", "bus", "walk"]  # every mode is a real route since sprint 21

DEFAULT_STARTER_PROMPTS: list[str] = [
    "I have a fever and sore throat",
    "Chest pain and shortness of breath",
    "Twisted my ankle — it's swollen",
]


def demo_mode() -> bool:
    return os.environ.get("DEMO_MODE", "").strip().lower() in ("1", "true")


def modes_enabled() -> list[str]:
    return DEMO_MODES if demo_mode() else ALL_MODES


def starter_prompts() -> list[str]:
    raw = os.environ.get("DEMO_STARTER_PROMPTS", "").strip()
    if not raw:
        return DEFAULT_STARTER_PROMPTS
    try:
        parsed = json.loads(raw)
    except ValueError:
        return DEFAULT_STARTER_PROMPTS
    if not isinstance(parsed, list) or not parsed:
        return DEFAULT_STARTER_PROMPTS
    if not all(isinstance(p, str) and p.strip() for p in parsed):
        return DEFAULT_STARTER_PROMPTS
    return parsed


def internal_token() -> str:
    return os.environ.get("DEMO_INTERNAL_TOKEN", "").strip()


def env_int(name: str, default: int, minimum: int = 1, maximum: int | None = None) -> int:
    """An integer setting from the environment. A missing, malformed or out-of-range value
    falls back to `default` with one warning: a bad setting must never stop the API from starting."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        logger.warning("env_setting_invalid", extra={"setting": name, "reason": "not an integer"})
        return default
    if value < minimum or (maximum is not None and value > maximum):
        logger.warning("env_setting_invalid", extra={"setting": name, "reason": "out of range"})
        return default
    return value


def llm_timeout_seconds() -> int:
    return env_int("LLM_TIMEOUT_SECONDS", 30, minimum=1, maximum=300)


def llm_provider_chain() -> list[str]:
    """Ordered provider names from LLM_PROVIDER_CHAIN ("groq,openai,anthropic"); empty when unset."""
    raw = os.environ.get("LLM_PROVIDER_CHAIN", "")
    return [name.strip().lower() for name in raw.split(",") if name.strip()]


def llm_retry_attempts() -> int:
    return env_int("LLM_RETRY_ATTEMPTS", 2, minimum=1, maximum=5)


def retry_budget_percent() -> int:
    return env_int("RETRY_BUDGET_PERCENT", 10, minimum=1, maximum=100)


def llm_breaker_failures() -> int:
    return env_int("LLM_BREAKER_FAILURES", 5, minimum=1)


def llm_breaker_cooldown_seconds() -> int:
    return env_int("LLM_BREAKER_COOLDOWN_SECONDS", 30, minimum=1)


def llm_conversation_token_cap() -> int:
    # 2x the largest conversation measured (Sprint 24 baseline: max 7.2k, Sprint 23: about 11k).
    return env_int("LLM_CONVERSATION_TOKEN_CAP", 22000, minimum=1)


GUARD_MODES: tuple[str, ...] = ("off", "shadow", "enforce")


def guard_mode(name: str, default: str = "shadow") -> str:
    """A safety guard's mode from the environment: off, shadow (log what it would do) or enforce.
    A missing value uses `default`; an unknown value uses `default` with one warning, so a typo
    never turns a guard off or stops the API from starting."""
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    if raw not in GUARD_MODES:
        logger.warning("env_setting_invalid", extra={"setting": name, "reason": "not a guard mode"})
        return default
    return raw


def red_flag_floor_mode() -> str:
    return guard_mode("RED_FLAG_FLOOR_MODE", "shadow")


def triage_sufficiency_mode() -> str:
    """Sufficiency stop rule: off (fixed-turn behaviour), shadow (log only) or enforce."""
    return guard_mode("TRIAGE_SUFFICIENCY", "off")


def emergency_mismatch_mode() -> str:
    return guard_mode("EMERGENCY_MISMATCH_MODE", "shadow")


def groundedness_guard_mode() -> str:
    return guard_mode("GROUNDEDNESS_GUARD_MODE", "enforce")


def map_nav_mode() -> str:
    return guard_mode("MAP_NAV_MODE", "off")


def chat_restore_mode() -> Literal["off", "enforce"]:
    """CHAT_RESTORE_MODE: `enforce` only when set exactly so; anything else is `off`."""
    return "enforce" if os.environ.get("CHAT_RESTORE_MODE", "").strip().lower() == "enforce" else "off"


def followup_style() -> Literal["legacy", "natural"]:
    """Follow-up wording style. Anything but `natural` is `legacy`, with one warning for a bad value."""
    raw = os.environ.get("FOLLOWUP_STYLE", "").strip().lower()
    if raw == "natural":
        return "natural"
    if raw and raw != "legacy":
        logger.warning("env_setting_invalid", extra={"setting": "FOLLOWUP_STYLE", "reason": "unknown style"})
    return "legacy"


def slot_buttons_enabled() -> bool:
    return os.environ.get("SLOT_BUTTONS_ENABLED", "").strip().lower() in ("1", "true")


def situation_summary_enabled() -> bool:
    return os.environ.get("SITUATION_SUMMARY_ENABLED", "").strip().lower() in ("1", "true")


def summary_timeout_seconds() -> float:
    """Timeout in seconds for the extra situation-summary model call. Defaults to 4.0 so a slow call
    is dropped before delaying the triage reply; invalid or non-positive values log one warning."""
    raw = os.environ.get("SUMMARY_TIMEOUT_SECONDS", "").strip()
    if not raw:
        return 4.0
    try:
        value = float(raw)
    except ValueError:
        logger.warning("env_setting_invalid", extra={"setting": "SUMMARY_TIMEOUT_SECONDS", "reason": "not a float"})
        return 4.0
    if value <= 0.0:
        logger.warning("env_setting_invalid", extra={"setting": "SUMMARY_TIMEOUT_SECONDS", "reason": "out of range"})
        return 4.0
    return value


def load_aware_routing() -> bool:
    """
    Whether facility load counters influence candidate scoring and routing.
    Enabled by default so recommendation pressure balances across facilities,
    unless explicitly disabled by setting LOAD_AWARE_ROUTING to 0, off, false, or no.
    """
    raw = os.environ.get("LOAD_AWARE_ROUTING")
    if raw is None:
        return True
    return raw.strip().lower() not in ("0", "off", "false", "no")


def routes_up_front() -> int:
    """
    How many candidate facilities the web app requests routes for up front before the guest asks.
    Defaults to 1 and is clamped between 1 and 3 to bound initial routing latency and provider rate limits.
    """
    return env_int("ROUTES_UP_FRONT", 1, minimum=1, maximum=3)


def stubbed_providers() -> list[str]:
    """
    Names of external providers overridden with mock base URLs, in the order groq, geoapify.
    Set on the staging service only, for load tests against a mock so tests don't consume quotas or hit external APIs.
    """
    return [name for name in ("groq", "geoapify") if os.environ.get(f"{name.upper()}_BASE_URL", "").strip()]


def admission_control_enabled() -> bool:
    """Whether admission control enforces MAX_TURNS_IN_FLIGHT.

    MAX_TURNS_IN_FLIGHT=0 means "no limit", so ADMISSION_CONTROL=off lets operators
    switch a measured limit off without forgetting the configured number.
    """
    raw = os.environ.get("ADMISSION_CONTROL", "").strip().lower()
    if not raw or raw == "on":
        return True
    if raw == "off":
        return False
    logger.warning("env_setting_invalid", extra={"setting": "ADMISSION_CONTROL", "reason": "not on or off"})
    return True


_DEFAULT_LOOKUP_BBOX: tuple[float, float, float, float] = (-80.2, 43.4, -78.8, 44.1)


def lookup_enabled() -> bool:
    """On unless LOOKUP_ENABLED is set to an explicit off value (the route is public, capped and rate limited)."""
    return os.environ.get("LOOKUP_ENABLED", "").strip().lower() not in ("0", "false", "no", "off")


def lookup_daily_cap() -> int:
    return env_int("LOOKUP_DAILY_CAP", 1000, minimum=1)


def lookup_bbox() -> tuple[float, float, float, float]:
    """Lookup area as lng_min, lat_min, lng_max, lat_max. Malformed input falls back with one warning."""
    raw = os.environ.get("LOOKUP_BBOX", "").strip()
    if not raw:
        return _DEFAULT_LOOKUP_BBOX
    try:
        lng1, lat1, lng2, lat2 = (float(part) for part in raw.split(","))
    except ValueError:
        lng1 = lat1 = lng2 = lat2 = 0.0
    if not (-180 <= lng1 < lng2 <= 180 and -90 <= lat1 < lat2 <= 90):
        logger.warning("env_setting_invalid", extra={"setting": "LOOKUP_BBOX", "reason": "malformed"})
        return _DEFAULT_LOOKUP_BBOX
    return (lng1, lat1, lng2, lat2)


def lookup_min_confidence() -> float:
    """Lowest Geoapify rank.confidence (0 to 1) a lookup result may have. Below it the text is treated as not found,
    so nonsense or half-matching text does not drop the map on a fuzzy best guess."""
    return env_int("LOOKUP_MIN_CONFIDENCE_PERCENT", 70, minimum=1, maximum=100) / 100


def lookup_caller_salt() -> str | None:
    return os.environ.get("LOOKUP_CALLER_SALT", "").strip() or None


def trusted_ip_header() -> str:
    """The one request header the rate limiter takes the caller's address from: x-forwarded-for (default, the
    right-most hop) or x-real-ip, for a proxy that overwrites it. Anything else falls back to the default."""
    value = os.environ.get("TRUSTED_IP_HEADER", "").strip().lower()
    return value if value in ("x-forwarded-for", "x-real-ip") else "x-forwarded-for"


def shared_tools_enabled() -> bool:
    """Shared tools (path B) are off unless SHARED_TOOLS_ENABLED is 1 or true: off keeps today's behaviour."""
    return os.environ.get("SHARED_TOOLS_ENABLED", "").strip().lower() in ("1", "true")


def geoapify_transit_confirmed() -> bool:
    """Transit times count as confirmed only after the Geoapify transit check (D5); until then they are estimates."""
    return os.environ.get("GEOAPIFY_TRANSIT_CONFIRMED_ENABLED", "").strip().lower() in ("1", "true")
