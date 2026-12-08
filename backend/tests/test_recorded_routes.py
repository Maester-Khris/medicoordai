"""Gate for plan Task 5a: replaying recorded routes so every arm of a comparison sees the same travel times."""
import json
import os
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.recorded_routes import RecordedRouteProvider
from services.routing import RouteFetchOutcome

SHIPPED = Path(__file__).resolve().parent / "fixtures" / "recorded_routes.json"
ROUTE = {"eta_minutes": 12, "distance_km": 3.4, "geometry": [[43.70, -79.40], [43.71, -79.41]]}
A, B = {"id": "f1", "lat": 43.71, "lng": -79.41}, {"id": 2, "lat": 43.72, "lng": -79.42}


def _provider(tmp_path: Path, data: object) -> RecordedRouteProvider:
    path = tmp_path / "routes.json"
    path.write_text(json.dumps(data))
    return RecordedRouteProvider(path)


@pytest.mark.asyncio
async def test_known_routes_are_replayed_in_order(tmp_path: Path) -> None:
    provider = _provider(tmp_path, {"f1|car": ROUTE, "2|car": {**ROUTE, "eta_minutes": 20}})
    out = await provider({"lat": 43.7, "lng": -79.4}, [A, B], "car")
    assert [o.route["eta_minutes"] for o in out] == [12, 20]
    assert all(o == RouteFetchOutcome(o.route, None, None, 1) for o in out)


@pytest.mark.asyncio
async def test_missing_key_is_a_no_route_outcome(tmp_path: Path) -> None:
    provider = _provider(tmp_path, {"f1|car": ROUTE})
    out = await provider({"lat": 43.7, "lng": -79.4}, [A, B], "walk")
    assert [(o.route, o.error_type, o.attempts) for o in out] == [(None, "NoRoute", 1), (None, "NoRoute", 1)]


@pytest.mark.asyncio
async def test_the_origin_does_not_change_the_replay(tmp_path: Path) -> None:
    provider = _provider(tmp_path, {"f1|car": ROUTE})
    first = await provider({"lat": 43.7, "lng": -79.4}, [A], "car")
    second = await provider({"lat": 43.9, "lng": -79.1}, [A], "car")
    assert first == second


def test_a_file_that_is_not_an_object_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        _provider(tmp_path, [ROUTE])


def test_the_shipped_fixture_is_well_formed() -> None:
    data = json.loads(SHIPPED.read_text())
    assert len(data) >= 2
    for key, route in data.items():
        assert re.fullmatch(r"[A-Za-z0-9_-]+\|(car|bike|bus|walk)", key), key
        assert isinstance(route["eta_minutes"], int) and route["eta_minutes"] >= 0
        assert isinstance(route["distance_km"], (int, float))
        assert len(route["geometry"]) >= 2 and all(len(p) == 2 for p in route["geometry"])
