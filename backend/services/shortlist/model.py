from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, Protocol

from models import TravelMode, TravelTimeResult, TravelTimesOutput


@dataclass(frozen=True)
class Home:
    id: str
    name: str

@dataclass(frozen=True)
class Traveller:
    label: str
    start_id: str
    mode: TravelMode

@dataclass(frozen=True)
class ShortlistRequest:
    request_text: str
    travellers: tuple[Traveller, ...]
    limits_minutes: Mapping[str, int]
    facility_type: Literal["long_term_care", "retirement"]

HomeTimes = dict[str, TravelTimeResult]

@dataclass(frozen=True)
class NearMiss:
    home_id: str
    times: HomeTimes

@dataclass
class RunTrace:
    tool_calls: int = 0
    retries: int = 0
    model_calls: int = 0
    tokens: int = 0
    plan_rejected: str | None = None

@dataclass(frozen=True)
class ShortlistResult:
    shortlist: tuple[str, ...]
    near_misses: tuple[NearMiss, ...]
    unverified: tuple[str, ...]
    final_limits: Mapping[str, int]
    unknown_fields: tuple[str, ...]
    questions_asked: tuple[str, ...]
    trace: RunTrace

class ShortlistTools(Protocol):
    """Protocol port for the shortlist tooling layer."""

    def list_homes(self, facility_type: str) -> list[Home]:
        ...

    async def travel_times(
        self, origin_id: str, home_ids: list[str], mode: TravelMode
    ) -> TravelTimesOutput:
        ...
