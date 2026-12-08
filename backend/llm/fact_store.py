"""Per-conversation store of raw model-reported facts.

Why fail open:
A broken Redis connection must never block a triage turn; same rule as spend.py.
Every loaded entry is still quote-checked against patient text by triage_state.verify_facts,
so an unavailable store degrades cleanly to single-turn verification.

Why never log payloads:
Reported facts hold verbatim patient quotes. Logs record only the exception class name.
"""
import json
import logging
from typing import Any, Protocol, runtime_checkable

from starlette.concurrency import run_in_threadpool

logger = logging.getLogger(__name__)

__all__ = [
    "FactStore",
    "InMemoryFactStore",
    "RedisFactStore",
]


@runtime_checkable
class FactStore(Protocol):
    """Per-conversation raw reported-facts ledger."""

    async def load(self, conversation_id: str) -> list[dict]:
        ...

    async def save(self, conversation_id: str, facts: list[dict]) -> None:
        ...


class InMemoryFactStore:
    """In-memory fact store for tests and eval harness."""

    def __init__(self) -> None:
        self._facts: dict[str, list[dict]] = {}

    async def load(self, conversation_id: str) -> list[dict]:
        return [dict(fact) for fact in self._facts.get(conversation_id, [])]

    async def save(self, conversation_id: str, facts: list[dict]) -> None:
        self._facts[conversation_id] = [dict(fact) for fact in facts]


class RedisFactStore:
    """Redis-backed fact store with a 24 h default expiry so conversation keys never accumulate."""

    def __init__(self, client: Any, ttl_seconds: int = 86400) -> None:
        self._client = client
        self._ttl_seconds = ttl_seconds

    async def load(self, conversation_id: str) -> list[dict]:
        key = f"triage_facts:{conversation_id}"
        try:
            raw = await run_in_threadpool(self._client.get, key)
            if raw is None:
                return []
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, list) else []
        except Exception as exc:
            logger.warning("fact_store_load_failed", extra={"error_type": type(exc).__name__})
            return []

    async def save(self, conversation_id: str, facts: list[dict]) -> None:
        key = f"triage_facts:{conversation_id}"
        try:
            payload = json.dumps(facts)
            await run_in_threadpool(self._client.set, key, payload, ex=self._ttl_seconds)
        except Exception as exc:
            logger.warning("fact_store_save_failed", extra={"error_type": type(exc).__name__})
