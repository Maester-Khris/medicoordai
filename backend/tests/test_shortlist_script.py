from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field

from models import TravelMode, TravelTimeResult, TravelTimesOutput
from services.shortlist.model import (
    Home,
    HomeTimes,
    NearMiss,
    RunTrace,
    ShortlistRequest,
    Traveller,
)
from services.shortlist.script import (
    MAX_HOMES_PER_CALL,
    RETRYABLE_REASONS,
    classify,
    collect_times,
)


@dataclass
class FakeTools:
    homes: list[Home]
    travellers: Mapping[str, str]
    answers: Mapping[tuple[str, str, str], list[TravelTimeResult]] = field(default_factory=dict)
    drop_home_id: str | None = None
    drop_on_first_call: set[str] | None = None
    fault_once: Mapping[tuple[str, str], str] = field(default_factory=dict)
    permanent_fault: Mapping[tuple[str, str], str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.call_counts: dict[tuple[str, str], int] = {}
        self.tool_calls = 0
        self.batch_sizes: list[int] = []

    def list_homes(self, facility_type: str) -> list[Home]:
        return self.homes

    async def travel_times(
        self, origin_id: str, home_ids: list[str], mode: TravelMode
    ) -> TravelTimesOutput:
        self.tool_calls += 1
        self.batch_sizes.append(len(home_ids))
        traveller = self.travellers[origin_id]
        results: list[TravelTimeResult] = []
        for home_id in home_ids:
            key = (home_id, traveller)
            self.call_counts[key] = self.call_counts.get(key, 0) + 1
            if home_id == self.drop_home_id:
                continue
            if self.drop_on_first_call is not None and home_id in self.drop_on_first_call:
                self.drop_on_first_call.discard(home_id)
                continue
            if key in self.permanent_fault:
                results.append(self._fault_result(home_id, self.permanent_fault[key]))
                continue
            if key in self.fault_once and self.call_counts[key] == 1:
                results.append(self._fault_result(home_id, self.fault_once[key]))
                continue
            answers = self.answers.get((origin_id, home_id, mode), [])
            match = next((r for r in answers if r.facility_id == home_id), None)
            if match is None:
                match = TravelTimeResult(
                    facility_id=home_id,
                    minutes=5,
                    status="confirmed",
                    source="recorded",
                    reason="ok",
                    attempts=1,
                )
            results.append(match)
        return TravelTimesOutput(mode=mode, results=results, degraded=False)

    def _fault_result(self, home_id: str, reason: str) -> TravelTimeResult:
        return TravelTimeResult(
            facility_id=home_id,
            minutes=None,
            status="unknown",
            source="unavailable",
            reason=reason,
            attempts=1,
        )

def _make_request(
    travellers: tuple[Traveller, ...],
    limits: Mapping[str, int] | None = None,
    facility_type: str = "retirement",
) -> ShortlistRequest:
    return ShortlistRequest(
        request_text="find care",
        travellers=travellers,
        limits_minutes=limits or {},
        facility_type=facility_type,
    )

def _result(
    minutes: int | None,
    status: str,
    reason: str = "ok",
    source: str = "recorded",
) -> TravelTimeResult:
    return TravelTimeResult(
        facility_id="x",
        minutes=minutes,
        status=status,
        source=source,
        reason=reason,
        attempts=1,
    )

def test_batches_travel_time_calls_at_five() -> None:
    homes = [Home(id=f"h{i}", name=f"Home {i}") for i in range(12)]
    traveller = Traveller(label="alice", start_id="s1", mode="car")
    tools = FakeTools(homes=homes, travellers={"s1": "alice"})
    request = _make_request(travellers=(traveller,), limits={"alice": 30})
    trace = RunTrace()

    asyncio.run(collect_times(tools, request, trace))

    assert trace.tool_calls == 3
    assert all(size <= MAX_HOMES_PER_CALL for size in tools.batch_sizes)

def test_no_homes_makes_no_call() -> None:
    traveller = Traveller(label="alice", start_id="s1", mode="car")
    tools = FakeTools(homes=[], travellers={"s1": "alice"})
    request = _make_request(travellers=(traveller,), limits={"alice": 30})
    trace = RunTrace()

    result = asyncio.run(collect_times(tools, request, trace))

    assert result == {}
    assert trace.tool_calls == 0

def test_short_answer_counts_missing_homes_as_unknown() -> None:
    homes = [Home(id="h1", name="One"), Home(id="h2", name="Two")]
    traveller = Traveller(label="alice", start_id="s1", mode="car")
    tools = FakeTools(homes=homes, travellers={"s1": "alice"}, drop_home_id="h2")
    request = _make_request(travellers=(traveller,), limits={"alice": 30})
    trace = RunTrace()

    result = asyncio.run(collect_times(tools, request, trace))

    assert result["h2"]["alice"].status == "unknown"
    assert result["h2"]["alice"].reason == "provider_error"
    assert result["h1"]["alice"].status == "confirmed"

def test_missing_home_is_retried_once() -> None:
    homes = [Home(id="h1", name="One"), Home(id="h2", name="Two")]
    traveller = Traveller(label="alice", start_id="s1", mode="car")
    tools = FakeTools(
        homes=homes,
        travellers={"s1": "alice"},
        drop_on_first_call={"h2"},
        answers={
            ("s1", "h2", "car"): [
                TravelTimeResult(
                    facility_id="h2",
                    minutes=5,
                    status="confirmed",
                    source="recorded",
                    reason="ok",
                    attempts=1,
                )
            ]
        },
    )
    request = _make_request(travellers=(traveller,), limits={"alice": 30})
    trace = RunTrace()

    result = asyncio.run(collect_times(tools, request, trace))

    assert result["h2"]["alice"].status == "confirmed"
    assert result["h2"]["alice"].minutes == 5
    assert trace.retries == 1

def test_retries_a_timeout_once() -> None:
    homes = [Home(id="h1", name="One")]
    traveller = Traveller(label="alice", start_id="s1", mode="car")
    tools = FakeTools(
        homes=homes,
        travellers={"s1": "alice"},
        fault_once={("h1", "alice"): "provider_timeout"},
        answers={
            ("s1", "h1", "car"): [
                TravelTimeResult(
                    facility_id="h1",
                    minutes=5,
                    status="confirmed",
                    source="recorded",
                    reason="ok",
                    attempts=1,
                )
            ]
        },
    )
    request = _make_request(travellers=(traveller,), limits={"alice": 30})
    trace = RunTrace()

    result = asyncio.run(collect_times(tools, request, trace))

    assert result["h1"]["alice"].status == "confirmed"
    assert result["h1"]["alice"].minutes == 5
    assert trace.retries == 1

def test_no_route_is_not_retried() -> None:
    homes = [Home(id="h1", name="One")]
    traveller = Traveller(label="alice", start_id="s1", mode="car")
    tools = FakeTools(
        homes=homes,
        travellers={"s1": "alice"},
        permanent_fault={("h1", "alice"): "no_route"},
    )
    request = _make_request(travellers=(traveller,), limits={"alice": 30})
    trace = RunTrace()

    result = asyncio.run(collect_times(tools, request, trace))

    assert result["h1"]["alice"].status == "unknown"
    assert result["h1"]["alice"].reason == "no_route"
    assert tools.call_counts[("h1", "alice")] == 1

def test_classify_splits_fit_near_miss_unverified() -> None:
    fit_home = HomeTimes({"alice": _result(5, "confirmed")})
    near_home = HomeTimes({"alice": _result(18, "confirmed")})
    unknown_home = HomeTimes({"alice": _result(None, "unknown", reason="provider_error")})
    times = {"fit": fit_home, "near": near_home, "unknown": unknown_home}
    limits = {"alice": 10}

    shortlist, near_misses, unverified = classify(times, limits)

    assert shortlist == ("fit",)
    assert near_misses == (NearMiss(home_id="near", times=near_home),)
    assert unverified == ("unknown",)

def test_retryable_reasons_contains_expected() -> None:
    assert RETRYABLE_REASONS == frozenset({"provider_timeout", "provider_error", "rate_limited"})
