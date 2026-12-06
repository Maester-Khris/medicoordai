"""Chunk 2a: a per-conversation store of the facts the model reported, so a fact reported in an earlier turn is not
lost when a later turn's report leaves it out."""
import asyncio

from llm.fact_store import InMemoryFactStore, RedisFactStore

FACTS = [{"item_id": "u:screen", "status": "answered", "quote": "none of those"}]


class _Redis:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.ttls: dict[str, int | None] = {}

    def get(self, key: str):
        return self.data.get(key)

    def set(self, key: str, value: str, ex: int | None = None):
        self.data[key] = value
        self.ttls[key] = ex


class _BrokenRedis:
    def get(self, key: str):
        raise ConnectionError("down")

    def set(self, key: str, value: str, ex: int | None = None):
        raise ConnectionError("down")


def _run(coro):
    return asyncio.run(coro)


def test_in_memory_round_trip_and_unknown_conversation() -> None:
    store = InMemoryFactStore()
    assert _run(store.load("c1")) == []
    _run(store.save("c1", FACTS))
    assert _run(store.load("c1")) == FACTS


def test_in_memory_keeps_conversations_apart_and_hands_out_copies() -> None:
    store = InMemoryFactStore()
    _run(store.save("c1", FACTS))
    assert _run(store.load("c2")) == []
    _run(store.load("c1")).append({"item_id": "x"})
    assert _run(store.load("c1")) == FACTS


def test_redis_round_trip_uses_a_namespaced_key_and_a_ttl() -> None:
    client = _Redis()
    store = RedisFactStore(client, ttl_seconds=60)
    _run(store.save("c1", FACTS))
    assert _run(store.load("c1")) == FACTS
    (key,) = client.data
    assert "c1" in key and key != "c1" and client.ttls[key] == 60


def test_redis_unknown_conversation_and_garbage_value_give_an_empty_list() -> None:
    client = _Redis()
    store = RedisFactStore(client)
    assert _run(store.load("nobody")) == []
    _run(store.save("c9", FACTS))
    client.data = {key: "not json" for key in client.data}
    assert _run(store.load("c9")) == []


def test_redis_errors_never_raise() -> None:
    store = RedisFactStore(_BrokenRedis())
    assert _run(store.load("c1")) == []
    _run(store.save("c1", FACTS))  # must not raise
