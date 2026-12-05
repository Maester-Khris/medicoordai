"""Gate for plan Task 6: with SHARED_TOOLS_ENABLED on, /facilities/nearby has one cache path in every mode."""
import asyncio
import os
import sys
from datetime import datetime, timezone
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import main
from services.wait_cache import WaitSnapshot

ROW = {
    "facility_id": "a", "facility_name": "Test Hospital", "category": "hospital", "address": "1 Main St",
    "phone": None, "is_operational": True, "distance_m": 100,
    "eta_walk_min": 1, "eta_transit_min": 1, "eta_drive_min": 1,
}
SNAP = WaitSnapshot({}, "w1", datetime(2026, 10, 10, 12, 0, tzinfo=timezone.utc))


def _boom(*args: object, **kwargs: object):
    raise AssertionError("must not be called on this path")


def _call(**kw: object):
    return asyncio.run(main.facilities_nearby(lat=43.6, lng=-79.4, **kw))


def test_flag_off_non_demo_still_uses_the_database_rpc() -> None:
    with patch("main.shared_tools_enabled", return_value=False), patch("main.demo_mode", return_value=False), \
         patch("main.ensure_loaded", side_effect=_boom), patch("main.supabase_rpc", return_value=[ROW]) as rpc, \
         patch("main.current_wait", return_value=SNAP):
        assert [r["facility_id"] for r in _call()] == ["a"]
    rpc.assert_called_once()


def test_flag_on_non_demo_uses_the_cache_and_never_the_rpc() -> None:
    with patch("main.shared_tools_enabled", return_value=True), patch("main.demo_mode", return_value=False), \
         patch("main.supabase_rpc", side_effect=_boom), patch("main.ensure_loaded", return_value=[{"id": "a"}]), \
         patch("main.find_facilities_within", return_value=[ROW]) as found, patch("main.current_wait", return_value=SNAP):
        assert [r["facility_id"] for r in _call(radius_m=3000, category="hospital")] == ["a"]
    found.assert_called_once_with(43.6, -79.4, 3000, "hospital")


def test_flag_on_demo_mode_loads_the_cache_first() -> None:
    with patch("main.shared_tools_enabled", return_value=True), patch("main.demo_mode", return_value=True), \
         patch("main.ensure_loaded", return_value=[{"id": "a"}]) as loaded, \
         patch("main.find_facilities_within", return_value=[ROW]), patch("main.current_wait", return_value=SNAP):
        _call()
    loaded.assert_called_once()


def test_flag_on_nothing_loads_gives_503() -> None:
    with patch("main.shared_tools_enabled", return_value=True), patch("main.demo_mode", return_value=False), \
         patch("main.supabase_rpc", side_effect=_boom), patch("main.ensure_loaded", return_value=None):
        with pytest.raises(HTTPException) as err:
            _call()
    assert err.value.status_code == 503


def test_flag_on_post_takes_coordinates_from_the_body_only() -> None:
    with patch("main.shared_tools_enabled", return_value=True), patch("main.demo_mode", return_value=False), \
         patch("main.supabase_rpc", side_effect=_boom), patch("main.ensure_loaded", return_value=[{"id": "a"}]), \
         patch("main.find_facilities_within", return_value=[ROW]) as found, \
         patch("main.current_wait", return_value=SNAP), patch("main.wait_cache.refresh_once"):
        with TestClient(main.app) as client:
            resp = client.post("/facilities/nearby", json={"lat": 43.6, "lng": -79.4})
    assert resp.status_code == 200 and resp.json()[0]["facility_id"] == "a"
    assert "lat=" not in str(resp.request.url)
    found.assert_called_once_with(43.6, -79.4, 5000, None)


def test_flag_on_get_still_works() -> None:
    with patch("main.shared_tools_enabled", return_value=True), patch("main.demo_mode", return_value=False), \
         patch("main.ensure_loaded", return_value=[{"id": "a"}]), \
         patch("main.find_facilities_within", return_value=[ROW]), patch("main.current_wait", return_value=SNAP):
        assert [r["facility_id"] for r in _call()] == ["a"]
