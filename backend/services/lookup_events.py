"""Counters for the public address lookup: one row per request, never the query text.

The caller is a salted hash of the IP and the UTC day, so a person can be counted within one day
(how many different callers used lookup) but not followed across days or traced back to an IP.
Recording must never break a lookup: any failure is logged and dropped.
"""
import hashlib
import logging
from datetime import datetime, timezone
from typing import Literal

import demo_db
from config import lookup_caller_salt

logger = logging.getLogger(__name__)

Outcome = Literal["resolved", "cache_hit", "not_found", "busy", "daily_cap"]


def caller_hash(ip: str, day: str, salt: str) -> str:
    return hashlib.sha256(f"{salt}|{day}|{ip}".encode()).hexdigest()


def record(ip: str, outcome: Outcome) -> None:
    salt = lookup_caller_salt()
    if salt is None:
        logger.warning("lookup_event_skipped", extra={"reason": "LOOKUP_CALLER_SALT not set"})
        return
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    try:
        demo_db.execute(
            "insert into lookup_events (day, caller, outcome) values (%s, %s, %s)",
            (day, caller_hash(ip, day, salt), outcome),
        )
    except Exception as exc:  # a counter must not fail the request it counts
        logger.warning("lookup_event_failed", extra={"error_type": type(exc).__name__})
