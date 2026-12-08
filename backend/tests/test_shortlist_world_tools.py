from __future__ import annotations

import asyncio

from tests.shortlist_world_tools import load_world, tools_for_case


def _make_case(travellers: list[dict], faults: list[dict]) -> dict:
    return {"travellers": travellers, "faults": faults}

def test_lists_only_homes_of_the_type() -> None:
    world = load_world()
    tools = tools_for_case(
        _make_case([{"start_id": "start-1", "label": "me", "mode": "bus"}], [])
    )
    ids = {h.id for h in tools.list_homes("retirement")}
    expected = {h["id"] for h in world["homes"] if h["type"] == "retirement"}
    assert ids == expected

def test_passes_recorded_status_and_minutes_through() -> None:
    world = load_world()
    row = next(
        r
        for r in world["travel"]
        if r["start_id"] == "start-1" and r["mode"] == "bus" and r["status"] == "estimated"
    )
    tools = tools_for_case(
        _make_case([{"start_id": "start-1", "label": "me", "mode": "bus"}], [])
    )
    output = asyncio.run(
        tools.travel_times("start-1", [row["home_id"]], "bus")
    )
    result = output.results[0]
    assert result.status == row["status"]
    assert result.minutes == row["minutes"]
    assert result.source == "recorded"

def test_unknown_row_has_no_minutes() -> None:
    world = load_world()
    row = next(
        r
        for r in world["travel"]
        if r["start_id"] == "start-1" and r["status"] == "unknown"
    )
    tools = tools_for_case(
        _make_case([{"start_id": "start-1", "label": "me", "mode": "bus"}], [])
    )
    output = asyncio.run(
        tools.travel_times("start-1", [row["home_id"]], row["mode"])
    )
    result = output.results[0]
    assert result.status == "unknown"
    assert result.minutes is None

def test_recoverable_fault_fails_once_then_answers() -> None:
    fault = {
        "home_id": "home-a",
        "traveller": "me",
        "kind": "timeout",
        "recovers_on_retry": True,
    }
    tools = tools_for_case(
        _make_case([{"start_id": "start-1", "label": "me", "mode": "bus"}], [fault])
    )
    first = asyncio.run(
        tools.travel_times("start-1", ["home-a"], "bus")
    )
    assert first.results[0].status == "unknown"
    assert first.results[0].reason == "provider_timeout"
    second = asyncio.run(
        tools.travel_times("start-1", ["home-a"], "bus")
    )
    assert second.results[0].status == "confirmed"
    assert second.results[0].minutes == 30
    assert tools.calls[("home-a", "me")] == 2

def test_permanent_fault_keeps_failing() -> None:
    fault = {
        "home_id": "home-a",
        "traveller": "me",
        "kind": "no_route",
        "recovers_on_retry": False,
    }
    tools = tools_for_case(
        _make_case([{"start_id": "start-1", "label": "me", "mode": "bus"}], [fault])
    )
    for _ in range(3):
        output = asyncio.run(
            tools.travel_times("start-1", ["home-a"], "bus")
        )
        assert output.results[0].status == "unknown"
        assert output.results[0].reason == "no_route"
