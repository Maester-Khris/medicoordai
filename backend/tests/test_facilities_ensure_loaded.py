"""Gate for plan Task 4a: services.facilities.ensure_loaded, the cache self-heal as a function."""
import os
import sys

import pytest
from fastapi import HTTPException

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import cache
from services import facilities

ROWS = [{"id": "f1", "name": "Made Up Clinic", "lat": 43.7, "lng": -79.4}]


@pytest.fixture(autouse=True)
def _restore_cache():
    saved = dict(cache._cache)
    yield
    cache._cache.update(saved)


def _boom(*args: object, **kwargs: object) -> list[dict]:
    raise AssertionError("the database must not be read when the cache is warm")


def test_warm_cache_is_returned_without_a_database_read(monkeypatch: pytest.MonkeyPatch) -> None:
    cache.set_cached_facilities(ROWS)
    monkeypatch.setattr(facilities, "get_all_facilities", _boom)
    assert facilities.ensure_loaded() == ROWS


@pytest.mark.parametrize("empty", [None, []])
def test_empty_cache_is_reloaded_and_stored(monkeypatch: pytest.MonkeyPatch, empty: list | None) -> None:
    cache._cache["facilities"] = empty
    seen: dict = {}

    def fake(category=None, severity=None) -> list[dict]:
        seen.update(category=category, severity=severity)
        return ROWS

    monkeypatch.setattr(facilities, "get_all_facilities", fake)
    assert facilities.ensure_loaded() == ROWS
    assert seen == {"category": None, "severity": None}
    assert cache.get_cached_facilities()[0] == ROWS


def test_still_empty_after_reload_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    cache._cache["facilities"] = None
    monkeypatch.setattr(facilities, "get_all_facilities", lambda category=None, severity=None: [])
    assert facilities.ensure_loaded() is None


def test_database_error_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    cache._cache["facilities"] = None

    def down(category=None, severity=None) -> list[dict]:
        raise HTTPException(status_code=503, detail="Database unavailable")

    monkeypatch.setattr(facilities, "get_all_facilities", down)
    with pytest.raises(HTTPException) as err:
        facilities.ensure_loaded()
    assert err.value.status_code == 503
