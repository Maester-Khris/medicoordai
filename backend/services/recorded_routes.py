from __future__ import annotations

import json
from pathlib import Path

from services.routing import RouteFetchOutcome


class RecordedRouteProvider:
    """Replays stored routes so every arm of a comparison sees the same travel times.

    The origin is ignored on purpose: a recorded set is keyed by facility and mode only.
    """

    def __init__(self, path: Path) -> None:
        data = json.loads(Path(path).read_text())
        if not isinstance(data, dict):
            raise ValueError("recorded routes file must contain a JSON object")
        self._routes = data

    async def __call__(
        self, origin: dict, facilities: list[dict], mode: str
    ) -> list[RouteFetchOutcome]:
        outcomes: list[RouteFetchOutcome] = []
        for facility in facilities:
            key = f"{facility['id']}|{mode}"
            route = self._routes.get(key)
            if route is not None:
                outcomes.append(
                    RouteFetchOutcome(route=route, status=None, error_type=None, attempts=1)
                )
            else:
                outcomes.append(
                    RouteFetchOutcome(route=None, status=None, error_type="NoRoute", attempts=1)
                )
        return outcomes
