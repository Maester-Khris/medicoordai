import json
import os
import sys
from typing import Any
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BACKEND_DIR = os.path.join(os.path.dirname(__file__), "..", "..")
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from llm.base import BaseLLMClient, LLMMessage, LLMResponse, ToolDefinition
from routers import demo, map_plan

GUEST = "3f2b1c9e-8a47-4d1e-9c55-0a1b2c3d4e5f"
SAMPLE_FACILITIES = [
    {
        "id": "fac-1",
        "name": "Toronto General Hospital",
        "category": "hospital",
        "source_facility_type": "general",
        "accepted_severity": ["routine", "moderate", "urgent", "emergent"],
        "address": "200 Elizabeth St",
        "lat": 43.659,
        "lng": -79.3887,
    }
]


class _FakeLLMClient(BaseLLMClient):
    def __init__(self, steps: list[dict[str, Any]] | None = None) -> None:
        self._steps = (
            steps
            if steps is not None
            else [{"action": "set_category", "category": "hospital"}]
        )
        self.calls: int = 0

    @property
    def model_name(self) -> str:
        return "fake-model"

    async def chat(
        self,
        messages: list[LLMMessage],
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.2,
        stop: list[str] | None = None,
        force_tool: str | None = None,
    ) -> LLMResponse:
        self.calls += 1
        return LLMResponse(
            content=None,
            tool_calls=[
                {
                    "id": "call-1",
                    "name": "emit_map_plan",
                    "arguments": json.dumps({"steps": self._steps}),
                }
            ],
            finish_reason="tool_calls",
            model="fake-model",
            usage={"prompt_tokens": 10, "completion_tokens": 5},
        )


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(demo.router)
    app.include_router(map_plan.router)
    return TestClient(app)


def test_off_returns_404_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MAP_NAV_MODE", raising=False)
    resp = _client().post("/map/plan", json={"query": "show hospitals"})
    assert resp.status_code == 404
    assert resp.json() == {"code": "disabled"}

    monkeypatch.setenv("MAP_NAV_MODE", "off")
    resp2 = _client().post("/map/plan", json={"query": "show hospitals"})
    assert resp2.status_code == 404
    assert resp2.json() == {"code": "disabled"}


def test_rate_limited_returns_busy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAP_NAV_MODE", "enforce")
    with patch.object(map_plan, "check_rate_limit", return_value=42) as mock_rl:
        resp = _client().post(
            "/map/plan",
            headers={"X-Guest-Id": GUEST},
            json={"query": "show hospitals"},
        )
    assert resp.status_code == 429
    assert resp.json() == {"code": "busy", "retry_after": 42}
    assert resp.headers.get("Retry-After") == "42"
    assert mock_rl.call_args.args[0] == GUEST
    assert mock_rl.call_args.kwargs.get("bucket") == "map_plan"


def test_shadow_does_not_expose_plan_to_guest_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAP_NAV_MODE", "shadow")
    monkeypatch.setenv("DEMO_INTERNAL_TOKEN", "test-secret-tok")
    fake_llm = _FakeLLMClient()

    with (
        patch.object(map_plan, "check_rate_limit", return_value=None),
        patch.object(map_plan, "get_cached_facilities", return_value=(SAMPLE_FACILITIES, None)),
        patch.object(map_plan, "get_map_plan_llm", return_value=fake_llm),
    ):
        guest_resp = _client().post(
            "/map/plan",
            headers={"X-Guest-Id": GUEST},
            json={"query": "show hospitals"},
        )
        wrong_tok_resp = _client().post(
            "/map/plan",
            headers={"X-Guest-Id": GUEST, "X-Internal": "wrong"},
            json={"query": "show hospitals"},
        )
        internal_resp = _client().post(
            "/map/plan",
            headers={"X-Guest-Id": GUEST, "X-Internal": "test-secret-tok"},
            json={"query": "show hospitals"},
        )

    assert fake_llm.calls == 3
    assert guest_resp.status_code == 404
    assert guest_resp.json() == {"code": "disabled"}
    assert wrong_tok_resp.status_code == 404
    assert wrong_tok_resp.json() == {"code": "disabled"}
    assert internal_resp.status_code == 200
    body = internal_resp.json()
    assert body["outcome"] == "plan"
    assert body["plan"] == {"steps": [{"action": "set_category", "category": "hospital"}]}


def test_enforce_returns_plan_for_valid_query(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAP_NAV_MODE", "enforce")
    fake_llm = _FakeLLMClient()

    with (
        patch.object(map_plan, "check_rate_limit", return_value=None),
        patch.object(map_plan, "get_cached_facilities", return_value=(SAMPLE_FACILITIES, None)),
        patch.object(map_plan, "get_map_plan_llm", return_value=fake_llm),
    ):
        resp = _client().post(
            "/map/plan",
            headers={"X-Guest-Id": GUEST},
            json={"query": "show hospitals"},
        )

    assert resp.status_code == 200
    assert resp.json() == {
        "outcome": "plan",
        "plan": {"steps": [{"action": "set_category", "category": "hospital"}]},
        "nearby_hospitals": [],
        "reason": None,
    }


def test_config_exposes_both_modes_default_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MAP_NAV_MODE", raising=False)
    monkeypatch.delenv("CHAT_RESTORE_MODE", raising=False)
    body = _client().get("/config").json()
    assert body["map_nav_mode"] == "off"
    assert body["chat_restore_mode"] == "off"

    monkeypatch.setenv("MAP_NAV_MODE", "shadow")
    monkeypatch.setenv("CHAT_RESTORE_MODE", "enforce")
    body2 = _client().get("/config").json()
    assert body2["map_nav_mode"] == "shadow"
    assert body2["chat_restore_mode"] == "enforce"


def _post_user_origin_plan(extra: dict[str, Any]) -> dict[str, Any]:
    fake_llm = _FakeLLMClient(steps=[{"action": "search_facilities", "category": "hospital", "open_now": False, "origin": "user", "radius_km": 3, "sort": "distance", "limit": 5}])
    with (
        patch.object(map_plan, "check_rate_limit", return_value=None),
        patch.object(map_plan, "get_cached_facilities", return_value=(SAMPLE_FACILITIES, None)),
        patch.object(map_plan, "get_map_plan_llm", return_value=fake_llm),
    ):
        resp = _client().post(
            "/map/plan",
            headers={"X-Guest-Id": GUEST},
            json={"query": "hospitals within 3 km", **extra},
        )
    assert resp.status_code == 200
    return resp.json()


def test_request_without_gps_flag_never_yields_a_user_origin_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAP_NAV_MODE", "enforce")
    assert _post_user_origin_plan({})["outcome"] == "empty"
    assert _post_user_origin_plan({"has_user_coords": False})["outcome"] == "empty"


def test_request_with_gps_flag_allows_a_user_origin_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAP_NAV_MODE", "enforce")
    assert _post_user_origin_plan({"has_user_coords": True})["outcome"] == "plan"
