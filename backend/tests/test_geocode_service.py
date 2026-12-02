import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import httpx
import pytest

from services import geocode as geocode_service

NOW = datetime(2026, 11, 23, 12, 0, tzinfo=timezone.utc).timestamp()
HIT_TTL = 30 * 86400
NOT_FOUND_TTL = 3600
CREDITS_KEY = "geocode:credits:20261123"


class FakeRedis:
    def __init__(self, down: bool = False) -> None:
        self.store: dict[str, str] = {}
        self.ttls: dict[str, int] = {}
        self.down = down

    def _check(self) -> None:
        if self.down:
            raise ConnectionError("redis down")

    def get(self, key: str) -> str | None:
        self._check()
        return self.store.get(key)

    def set(self, key: str, value: str, ex: int | None = None) -> None:
        self._check()
        self.store[key] = value
        if ex is not None:
            self.ttls[key] = ex

    def incr(self, key: str) -> int:
        self._check()
        self.store[key] = str(int(self.store.get(key, "0")) + 1)
        return int(self.store[key])

    def expire(self, key: str, seconds: int) -> None:
        self._check()
        self.ttls[key] = seconds


class Geoapify:
    """Mock transport: records requests, answers with the configured payload."""

    def __init__(self, payload: dict | None = None, status: int = 200, error: Exception | None = None) -> None:
        self.requests: list[httpx.Request] = []
        self.payload = payload if payload is not None else {
            "results": [{"lat": 43.6525, "lon": -79.3841, "formatted": "100 Queen St W, Toronto, ON",
                         "rank": {"confidence": 1.0}}]
        }
        self.status = status
        self.error = error

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            if self.error:
                raise self.error
            return httpx.Response(self.status, json=self.payload)
        return httpx.MockTransport(handler)

    def params(self) -> dict[str, list[str]]:
        return parse_qs(urlparse(str(self.requests[0].url)).query)


@pytest.fixture(autouse=True)
def env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEOAPIFY_API_KEY", "test-key")
    monkeypatch.delenv("GEOAPIFY_BASE_URL", raising=False)
    monkeypatch.delenv("LOOKUP_BBOX", raising=False)
    monkeypatch.delenv("LOOKUP_DAILY_CAP", raising=False)
    monkeypatch.delenv("LOOKUP_MIN_CONFIDENCE_PERCENT", raising=False)


@pytest.fixture()
def fake_redis():
    fake = FakeRedis()
    with patch.object(geocode_service, "redis_client", fake):
        yield fake


def run(text: str, api: Geoapify):
    return asyncio.run(geocode_service.geocode(text, transport=api.transport(), now=NOW))


def test_normalize_query_lowercases_strips_punctuation_and_collapses_spaces() -> None:
    assert geocode_service.normalize_query("  100  Queen St. W,  ") == "100 queen st w"
    assert geocode_service.normalize_query("?!. ,") == ""


def test_miss_calls_geoapify_once_and_caches_30_days(fake_redis: FakeRedis) -> None:
    api = Geoapify()
    result, from_cache = run("100 Queen St W", api)
    assert (result.lat, result.lng, result.label) == (43.6525, -79.3841, "100 Queen St W, Toronto, ON")
    assert from_cache is False
    assert len(api.requests) == 1
    cache_keys = [k for k in fake_redis.store if k.startswith("geocode:cache:")]
    assert len(cache_keys) == 1
    assert fake_redis.ttls[cache_keys[0]] == HIT_TTL
    assert fake_redis.store[CREDITS_KEY] == "1"
    assert fake_redis.ttls[CREDITS_KEY] == 2 * 86400


def test_hit_returns_cached_and_spends_nothing(fake_redis: FakeRedis) -> None:
    run("100 Queen St W", Geoapify())
    api = Geoapify()
    result, from_cache = run("100 Queen St W", api)
    assert from_cache is True
    assert result.label == "100 Queen St W, Toronto, ON"
    assert api.requests == []
    assert fake_redis.store[CREDITS_KEY] == "1"


def test_case_and_spacing_variants_share_one_credit(fake_redis: FakeRedis) -> None:
    run("100 Queen St W", Geoapify())
    api = Geoapify()
    _, from_cache = run("  100  QUEEN st. w ", api)
    assert from_cache is True
    assert api.requests == []
    assert fake_redis.store[CREDITS_KEY] == "1"


def test_punctuation_only_query_raises_value_error_with_no_call(fake_redis: FakeRedis) -> None:
    api = Geoapify()
    with pytest.raises(ValueError):
        run("?!. ,", api)
    assert api.requests == []
    assert CREDITS_KEY not in fake_redis.store


def test_result_outside_bbox_is_not_found_and_cached_one_hour(fake_redis: FakeRedis) -> None:
    api = Geoapify({"results": [{"lat": 48.8566, "lon": 2.3522, "formatted": "Paris"}]})
    with pytest.raises(geocode_service.GeocodeFailure) as exc:
        run("1 rue de Rivoli", api)
    assert exc.value.code == "not_found"
    cache_key = next(k for k in fake_redis.store if k.startswith("geocode:cache:"))
    assert fake_redis.ttls[cache_key] == NOT_FOUND_TTL
    again = Geoapify()
    with pytest.raises(geocode_service.GeocodeFailure) as exc2:
        run("1 rue de Rivoli", again)
    assert exc2.value.code == "not_found"
    assert again.requests == []


def _result_with(rank: object) -> dict:
    entry: dict = {"lat": 43.7, "lon": -79.4, "formatted": "Dibitchi Pintin, Toronto, ON"}
    if rank is not None:
        entry["rank"] = rank
    return {"results": [entry]}


@pytest.mark.parametrize("rank", [{"confidence": 0.2}, {"confidence": 0.5}, {"confidence": 0.69}, {}, None, {"confidence": "high"}])
def test_low_or_missing_confidence_is_not_found_and_cached_one_hour(fake_redis: FakeRedis, rank: object) -> None:
    with pytest.raises(geocode_service.GeocodeFailure) as exc:
        run("dibitchi pintin", Geoapify(_result_with(rank)))
    assert exc.value.code == "not_found"
    cache_key = next(k for k in fake_redis.store if k.startswith("geocode:cache:"))
    assert fake_redis.ttls[cache_key] == NOT_FOUND_TTL


def test_confidence_at_the_threshold_is_accepted_and_the_threshold_is_configurable(
    fake_redis: FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, _ = run("danforth", Geoapify(_result_with({"confidence": 0.7})))
    assert result.label.startswith("Dibitchi")
    monkeypatch.setenv("LOOKUP_MIN_CONFIDENCE_PERCENT", "90")
    with pytest.raises(geocode_service.GeocodeFailure) as exc:
        run("another place", Geoapify(_result_with({"confidence": 0.8})))
    assert exc.value.code == "not_found"


def test_empty_results_is_not_found(fake_redis: FakeRedis) -> None:
    with pytest.raises(geocode_service.GeocodeFailure) as exc:
        run("nowhere at all", Geoapify({"results": []}))
    assert exc.value.code == "not_found"


def test_daily_cap_blocks_a_miss_but_still_serves_a_cached_query(
    fake_redis: FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOOKUP_DAILY_CAP", "2")
    run("100 Queen St W", Geoapify())
    run("200 Bay St", Geoapify())
    api = Geoapify()
    with pytest.raises(geocode_service.GeocodeFailure) as exc:
        run("300 King St W", api)
    assert exc.value.code == "daily_cap"
    assert api.requests == []
    _, from_cache = run("100 Queen St W", Geoapify())
    assert from_cache is True


def test_redis_down_on_miss_raises_unavailable_without_http_call() -> None:
    api = Geoapify()
    with patch.object(geocode_service, "redis_client", FakeRedis(down=True)):
        with pytest.raises(geocode_service.GeocodeFailure) as exc:
            run("100 Queen St W", api)
    assert exc.value.code == "unavailable"
    assert api.requests == []


@pytest.mark.parametrize("api", [
    Geoapify(status=500),
    Geoapify(error=httpx.ConnectTimeout("slow")),
])
def test_geoapify_timeout_or_5xx_raises_unavailable_and_caches_nothing(fake_redis: FakeRedis, api: Geoapify) -> None:
    with pytest.raises(geocode_service.GeocodeFailure) as exc:
        run("100 Queen St W", api)
    assert exc.value.code == "unavailable"
    assert not [k for k in fake_redis.store if k.startswith("geocode:cache:")]


def test_one_timeout_is_retried_once_and_costs_two_credits(fake_redis: FakeRedis) -> None:
    api = Geoapify(error=httpx.ReadTimeout("slow"))
    with pytest.raises(geocode_service.GeocodeFailure) as exc:
        run("100 Queen St W", api)
    assert exc.value.code == "unavailable"
    assert len(api.requests) == 2
    assert [v for k, v in fake_redis.store.items() if k.startswith("geocode:credits:")] == ["2"]


def test_missing_api_key_raises_unavailable_without_http_call(
    fake_redis: FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GEOAPIFY_API_KEY", raising=False)
    api = Geoapify()
    with pytest.raises(geocode_service.GeocodeFailure) as exc:
        run("100 Queen St W", api)
    assert exc.value.code == "unavailable"
    assert api.requests == []


def test_request_carries_limit_1_bbox_filter_and_proximity_bias(fake_redis: FakeRedis) -> None:
    api = Geoapify()
    run("100 Queen St W", api)
    assert api.requests[0].url.path == "/v1/geocode/search"
    params = api.params()
    assert params["limit"] == ["1"]
    assert params["format"] == ["json"]
    assert params["filter"] == ["rect:-80.2,43.4,-78.8,44.1"]
    assert params["bias"] == ["proximity:-79.3832,43.6532"]
    assert params["apiKey"] == ["test-key"]
    assert "100" in params["text"][0]


def test_query_text_is_never_logged(fake_redis: FakeRedis, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG")
    run("77 Secret Lane", Geoapify())
    assert "secret lane" not in caplog.text.lower()
