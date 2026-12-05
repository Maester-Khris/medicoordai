"""Gate for plan Task 2: routes_with_meta, a route fetch with bounded retries."""
import logging
import os
import sys

import httpx
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from llm.retry import RetryBudget
from services import geoapify_limiter, routing

ORIGIN = {"lat": 43.7000, "lng": -79.4000}
A = {"id": "a", "lat": 43.7100, "lng": -79.4100}
B = {"id": "b", "lat": 43.7224, "lng": -79.3763}
KEY = "test-key-do-not-log"
LINE = {"type": "LineString", "coordinates": [[-79.40, 43.70], [-79.41, 43.71]]}
OK_BODY = {"features": [{"properties": {"time": 600, "distance": 5000}, "geometry": LINE}]}


@pytest.fixture(autouse=True)
def _key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEOAPIFY_API_KEY", KEY)
    geoapify_limiter.reset_for_tests()


class Sleeps:
    def __init__(self) -> None:
        self.seen: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.seen.append(seconds)


def _budget() -> RetryBudget:
    return RetryBudget(percent=100, floor=5)


async def _run(handler, facilities=None, *, priority=False, budget=None, sleeps=None):
    sleeps = sleeps if sleeps is not None else Sleeps()
    out = await routing.routes_with_meta(
        ORIGIN, facilities or [A], "car",
        priority=priority, retry_budget=budget or _budget(),
        transport=httpx.MockTransport(handler), sleep=sleeps,
    )
    return out, sleeps


@pytest.mark.asyncio
async def test_success_first_attempt() -> None:
    out, sleeps = await _run(lambda r: httpx.Response(200, json=OK_BODY))
    assert len(out) == 1
    assert out[0].attempts == 1 and out[0].error_type is None and out[0].status is None
    assert out[0].route is not None and out[0].route["eta_minutes"] == 10
    assert sleeps.seen == []


@pytest.mark.asyncio
async def test_429_then_200_retries_once_and_succeeds() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(429) if calls["n"] == 1 else httpx.Response(200, json=OK_BODY)

    out, sleeps = await _run(handler)
    assert out[0].attempts == 2 and out[0].route is not None
    assert len(sleeps.seen) == 1 and 0 <= sleeps.seen[0] <= 1.0


@pytest.mark.asyncio
async def test_429_twice_gives_up_after_one_retry() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(429)

    out, _ = await _run(handler)
    assert calls["n"] == 2
    assert out[0].route is None and out[0].attempts == 2
    assert out[0].status == 429 and out[0].error_type == "HTTPStatus"


@pytest.mark.asyncio
async def test_503_is_retried() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(503) if calls["n"] == 1 else httpx.Response(200, json=OK_BODY)

    out, _ = await _run(handler)
    assert out[0].attempts == 2 and out[0].route is not None


@pytest.mark.asyncio
async def test_connect_error_is_retried() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectError("boom", request=request)
        return httpx.Response(200, json=OK_BODY)

    out, _ = await _run(handler)
    assert out[0].attempts == 2 and out[0].route is not None


@pytest.mark.asyncio
async def test_400_is_not_retried() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(400)

    out, _ = await _run(handler)
    assert calls["n"] == 1 and out[0].attempts == 1
    assert out[0].status == 400 and out[0].error_type == "HTTPStatus"


@pytest.mark.asyncio
async def test_timeout_is_not_retried() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ReadTimeout("slow", request=request)

    out, _ = await _run(handler)
    assert calls["n"] == 1 and out[0].attempts == 1 and out[0].error_type == "Timeout"


@pytest.mark.asyncio
async def test_no_route_is_not_retried() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, json={"features": []})

    out, _ = await _run(handler)
    assert calls["n"] == 1 and out[0].attempts == 1
    assert out[0].route is None and out[0].error_type == "NoRoute"


@pytest.mark.asyncio
async def test_each_attempt_takes_one_limiter_token_with_the_given_priority(monkeypatch: pytest.MonkeyPatch) -> None:
    taken: list[tuple[int, bool]] = []
    monkeypatch.setattr(geoapify_limiter, "take", lambda count, priority, now=None: taken.append((count, priority)) or True)
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(429) if calls["n"] == 1 else httpx.Response(200, json=OK_BODY)

    await _run(handler, priority=True)
    assert taken == [(1, True), (1, True)]


@pytest.mark.asyncio
async def test_non_priority_refused_by_limiter_makes_no_http_call(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(geoapify_limiter, "take", lambda count, priority, now=None: False)
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, json=OK_BODY)

    out, _ = await _run(handler)
    assert calls["n"] == 0
    assert out[0].route is None and out[0].attempts == 0 and out[0].error_type == "RateLimited"


@pytest.mark.asyncio
async def test_retry_refused_by_limiter_stops_after_first_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = iter([True, False])
    monkeypatch.setattr(geoapify_limiter, "take", lambda count, priority, now=None: next(answers))
    out, _ = await _run(lambda r: httpx.Response(429))
    assert out[0].attempts == 1 and out[0].status == 429


@pytest.mark.asyncio
async def test_exhausted_retry_budget_blocks_the_retry() -> None:
    budget = RetryBudget(percent=1, floor=1)
    assert budget.allow_retry() is True  # consume the only floor retry
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(429)

    out, sleeps = await _run(handler, budget=budget)
    assert calls["n"] == 1 and out[0].attempts == 1 and sleeps.seen == []


@pytest.mark.asyncio
async def test_candidates_are_independent_and_keep_order() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400) if "43.7224" in str(request.url.params["waypoints"]) else httpx.Response(200, json=OK_BODY)

    out, _ = await _run(handler, facilities=[A, B])
    assert [o.route is not None for o in out] == [True, False]
    assert out[1].status == 400


@pytest.mark.asyncio
async def test_missing_key_raises_routing_not_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEOAPIFY_API_KEY", raising=False)
    with pytest.raises(routing.RoutingNotConfigured):
        await _run(lambda r: httpx.Response(200, json=OK_BODY))


@pytest.mark.asyncio
async def test_failure_logs_never_contain_the_key_or_the_origin(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG):
        await _run(lambda r: httpx.Response(500))
    assert KEY not in caplog.text
    assert "43.7000" not in caplog.text and "-79.4000" not in caplog.text
