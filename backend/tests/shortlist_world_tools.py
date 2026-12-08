from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from models import TravelMode, TravelTimeResult, TravelTimesOutput
from services.shortlist.model import Home

_FAULT_REASON_BY_KIND = {
    "timeout": "provider_timeout",
    "no_route": "no_route",
}

def load_world() -> dict:
    path = Path(__file__).parent / "fixtures" / "shortlist_world.json"
    with path.open() as fh:
        return json.load(fh)

class WorldShortlistTools:
    def __init__(
        self,
        world: dict,
        faults: list[dict],
        traveller_by_start: Mapping[str, str],
    ) -> None:
        self._world = world
        self._faults = list(faults)
        self._traveller_by_start = dict(traveller_by_start)
        self.calls: Counter[tuple[str, str]] = Counter()
        self._travel_index: dict[tuple[str, str, str], dict[str, Any]] = {}
        for row in world.get("travel", []):
            key = (row["start_id"], row["home_id"], row["mode"])
            self._travel_index[key] = row

    def list_homes(self, facility_type: str) -> list[Home]:
        return [
            Home(id=h["id"], name=h["name"])
            for h in self._world.get("homes", [])
            if h.get("type") == facility_type
        ]

    async def travel_times(
        self, origin_id: str, home_ids: list[str], mode: TravelMode
    ) -> TravelTimesOutput:
        traveller = self._traveller_by_start.get(origin_id)
        if traveller is None:
            raise KeyError(f"no traveller mapped to start {origin_id!r}")

        results: list[TravelTimeResult] = []
        for home_id in home_ids:
            self.calls[(home_id, traveller)] += 1
            result = self._lookup(home_id, traveller, mode)
            results.append(result)

        return TravelTimesOutput(mode=mode, results=results, degraded=False)

    def _lookup(self, home_id: str, traveller: str, mode: TravelMode) -> TravelTimeResult:
        fault = self._matching_fault(home_id, traveller)
        if fault is not None:
            kind = fault["kind"]
            reason = _FAULT_REASON_BY_KIND[kind]
            if fault.get("recovers_on_retry", False):
                if self.calls[(home_id, traveller)] == 1:
                    return TravelTimeResult(
                        facility_id=home_id,
                        minutes=None,
                        status="unknown",
                        source="unavailable",
                        reason=reason,
                        attempts=1,
                    )
            else:
                return TravelTimeResult(
                    facility_id=home_id,
                    minutes=None,
                    status="unknown",
                    source="unavailable",
                    reason=reason,
                    attempts=1,
                )

        start_id = self._start_for_traveller(traveller)
        row = self._travel_index.get((start_id, home_id, mode))
        if row is None:
            raise KeyError(f"no travel row for start={start_id!r} home={home_id!r} mode={mode!r}")

        status = row.get("status", "unknown")
        minutes = row.get("minutes")
        if status == "unknown":
            minutes = None
            reason = "no_route"
        else:
            reason = "ok"

        return TravelTimeResult(
            facility_id=home_id,
            minutes=minutes,
            status=status,
            source="recorded",
            reason=reason,
            attempts=1,
        )

    def _matching_fault(self, home_id: str, traveller: str) -> dict | None:
        for fault in self._faults:
            if fault.get("home_id") == home_id and fault.get("traveller") == traveller:
                return fault
        return None

    def _start_for_traveller(self, traveller: str) -> str:
        for start_id, label in self._traveller_by_start.items():
            if label == traveller:
                return start_id
        raise KeyError(f"no start mapped to traveller {traveller!r}")

def tools_for_case(case: dict) -> WorldShortlistTools:
    world = load_world()
    faults = case.get("faults", [])
    travellers = case.get("travellers", [])
    traveller_by_start = {t["start_id"]: t["label"] for t in travellers}
    return WorldShortlistTools(world=world, faults=faults, traveller_by_start=traveller_by_start)
