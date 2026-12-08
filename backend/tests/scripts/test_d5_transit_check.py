"""Offline gate for the D5 live transit check script. No network, no real key."""
import math
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from scripts.d5_transit_check import MAX_CALLS, PLAN, build_params, classify_route, main

ORIGIN = (43.6453, -79.3806)
DEST = (43.6592, -79.3875)


def _body(step_types, *, start=ORIGIN, end=DEST, seconds=1500, meters=3200):
    """A Geoapify GeoJSON route body: one leg, one step per given type."""
    steps = [{"distance": 100, "time": 60, "instruction": {"type": t, "text": t}} for t in step_types]
    return {
        "features": [
            {
                "geometry": {
                    "type": "MultiLineString",
                    "coordinates": [[[start[1], start[0]], [end[1], end[0]]]],
                },
                "properties": {
                    "time": seconds,
                    "distance": meters,
                    "legs": [{"distance": meters, "time": seconds, "steps": steps}],
                },
            }
        ]
    }


def test_transit_step_is_classified_as_transit():
    result = classify_route(200, _body(["Walk", "Transit", "TransitTransfer"]), ORIGIN, DEST)
    assert result["outcome"] == "transit"
    assert result["has_transit_step"] is True
    assert "Transit" in result["step_types"]
    assert result["minutes"] == 25
    assert result["distance_km"] == 3.2


def test_route_without_transit_step_is_walking_only():
    result = classify_route(200, _body(["Walk", "Walk"]), ORIGIN, DEST)
    assert result["outcome"] == "walking_only"
    assert result["has_transit_step"] is False
    assert result["minutes"] == 25


def test_http_400_no_path_is_no_route():
    body = {"statusCode": 400, "error": "Bad Request", "message": "No path could be found for input"}
    result = classify_route(400, body, ORIGIN, DEST)
    assert result["outcome"] == "no_route"
    assert result["minutes"] is None
    assert "No path could be found" in result["error_message"]


def test_other_http_error_is_http_error():
    result = classify_route(500, {"message": "boom"}, ORIGIN, DEST)
    assert result["outcome"] == "http_error"
    assert result["status"] == 500


def test_empty_features_is_unusable():
    assert classify_route(200, {"features": []}, ORIGIN, DEST)["outcome"] == "unusable"
    assert classify_route(200, None, ORIGIN, DEST)["outcome"] == "unusable"


def test_endpoint_shift_is_measured_in_metres():
    # the route starts about 2 km north of the requested origin
    moved_start = (ORIGIN[0] + 0.018, ORIGIN[1])
    result = classify_route(200, _body(["Transit"], start=moved_start), ORIGIN, DEST)
    assert math.isclose(result["origin_shift_m"], 2000, rel_tol=0.05)
    assert result["dest_shift_m"] < 5


def test_build_params_for_each_mode():
    transit = build_params(ORIGIN, DEST, "transit", "KEY")
    assert transit["waypoints"] == "43.6453,-79.3806|43.6592,-79.3875"
    assert transit["mode"] == "transit"
    assert transit["details"] == "instruction_details"
    assert transit["apiKey"] == "KEY"
    assert build_params(ORIGIN, DEST, "walk", "KEY")["mode"] == "walk"
    assert build_params(ORIGIN, DEST, "drive", "KEY")["mode"] == "drive"
    assert "details" not in build_params(ORIGIN, DEST, "walk", "KEY")


def test_plan_is_small_and_covers_the_cases():
    assert 8 <= len(PLAN) <= MAX_CALLS <= 14
    modes = {item["mode"] for item in PLAN}
    assert modes == {"transit", "walk", "drive"}
    transit = [item for item in PLAN if item["mode"] == "transit"]
    assert len(transit) >= 7
    # at least two far, non-urban origins so a no-transit answer can be seen
    assert sum(1 for item in transit if item["kind"] == "far") >= 2
    for item in PLAN:
        assert {"label", "mode", "kind", "origin", "dest"} <= set(item)


def test_dry_run_makes_no_network_call_and_never_prints_the_key(monkeypatch, capsys):
    import httpx

    def refuse(*args, **kwargs):
        raise AssertionError("network call in dry run")

    monkeypatch.setattr(httpx, "Client", refuse)
    monkeypatch.setenv("GEOAPIFY_API_KEY", "SECRETKEY123")
    assert main(["--dry-run"]) == 0
    out = capsys.readouterr()
    assert "SECRETKEY123" not in out.out + out.err
    assert "transit" in out.out


def test_real_run_needs_the_go_flag(monkeypatch, capsys):
    monkeypatch.setenv("GEOAPIFY_API_KEY", "SECRETKEY123")
    assert main([]) != 0
    assert "--go" in capsys.readouterr().err
