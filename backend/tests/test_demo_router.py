import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from middleware.auth import get_actor
from routers import demo

GUEST = "3f2b1c9e-8a47-4d1e-9c55-0a1b2c3d4e5f"
SID = "00000000-0000-0000-0000-0000000000a1"
MID = "00000000-0000-0000-0000-0000000000a2"


class _Guest:
    id = GUEST
    email = None
    is_guest = True


class _User:
    id = "u-1"
    email = "a@b.c"
    is_guest = False


def _client(actor: object = _Guest) -> TestClient:
    app = FastAPI()
    app.dependency_overrides[get_actor] = lambda: actor()
    app.include_router(demo.router)
    return TestClient(app)


def test_config_in_demo_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.delenv("DEMO_STARTER_PROMPTS", raising=False)
    body = _client().get("/config").json()
    assert body["demo_mode"] is True and body["modes_enabled"] == ["car", "bike", "bus", "walk"]
    assert body["downtown_fallback"] == {"lat": 43.6532, "lng": -79.3832}
    assert len(body["starter_prompts"]) == 3


def test_config_with_flag_off_enables_every_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEMO_MODE", raising=False)
    body = _client().get("/config").json()
    assert body["demo_mode"] is False and body["modes_enabled"] == ["car", "bike", "bus", "walk"]


def test_config_says_how_many_routes_to_request_up_front(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ROUTES_UP_FRONT", raising=False)
    assert _client().get("/config").json()["routes_up_front"] == 1
    monkeypatch.setenv("ROUTES_UP_FRONT", "3")
    assert _client().get("/config").json()["routes_up_front"] == 3


def test_config_needs_no_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_MODE", "true")
    app = FastAPI()
    app.include_router(demo.router)  # no get_actor override: the route must not depend on it
    assert TestClient(app).get("/config").status_code == 200


def test_feedback_is_stored() -> None:
    with patch.object(demo.guest_store, "upsert_feedback", return_value=True) as upsert:
        resp = _client().post("/feedback", json={"session_id": SID, "message_id": MID,
                                                 "thumb": "down", "comment": "  wrong place  "})
    assert resp.status_code == 204 and resp.content == b""
    upsert.assert_called_once_with(GUEST, SID, MID, "down", "wrong place")


def test_blank_comment_is_stored_as_null() -> None:
    with patch.object(demo.guest_store, "upsert_feedback", return_value=True) as upsert:
        _client().post("/feedback", json={"session_id": SID, "message_id": MID, "thumb": "up", "comment": "   "})
    assert upsert.call_args.args[4] is None


def test_feedback_for_unknown_message_is_404() -> None:
    with patch.object(demo.guest_store, "upsert_feedback", return_value=False):
        resp = _client().post("/feedback", json={"session_id": SID, "message_id": MID, "thumb": "up"})
    assert resp.status_code == 404


def test_feedback_validates_the_body() -> None:
    assert _client().post("/feedback", json={"session_id": SID, "message_id": MID, "thumb": "meh"}).status_code == 422
    assert _client().post("/feedback", json={"session_id": "x", "message_id": MID, "thumb": "up"}).status_code == 422


def test_signed_in_users_cannot_post_guest_feedback_or_events() -> None:
    client = _client(_User)
    assert client.post("/feedback", json={"session_id": SID, "message_id": MID, "thumb": "up"}).status_code == 404
    assert client.post("/events", json={"type": "route_drawn", "session_id": SID}).status_code == 404


def test_route_drawn_event_is_recorded() -> None:
    with patch.object(demo.guest_store, "record_event", return_value=True) as record:
        resp = _client().post("/events", json={"type": "route_drawn", "session_id": SID, "mode": "bus"})
    assert resp.status_code == 204
    record.assert_called_once_with(GUEST, "route_drawn", SID, "bus", None)


def test_route_drawn_without_a_mode_is_still_accepted() -> None:
    with patch.object(demo.guest_store, "record_event", return_value=True) as record:
        resp = _client().post("/events", json={"type": "route_drawn", "session_id": SID})
    assert resp.status_code == 204
    record.assert_called_once_with(GUEST, "route_drawn", SID, None, None)


def test_mode_changed_event_is_recorded_with_its_duration() -> None:
    with patch.object(demo.guest_store, "record_event", return_value=True) as record:
        resp = _client().post(
            "/events", json={"type": "mode_changed", "session_id": SID, "mode": "walk", "duration_ms": 1234}
        )
    assert resp.status_code == 204
    record.assert_called_once_with(GUEST, "mode_changed", SID, "walk", 1234)


def test_mode_changed_without_a_mode_is_422() -> None:
    assert _client().post("/events", json={"type": "mode_changed", "session_id": SID}).status_code == 422


def test_event_for_foreign_session_is_404() -> None:
    with patch.object(demo.guest_store, "record_event", return_value=False):
        assert _client().post("/events", json={"type": "route_drawn", "session_id": SID}).status_code == 404


def test_clients_cannot_post_server_side_events() -> None:
    resp = _client().post("/events", json={"type": "recommendation_shown", "session_id": SID})
    assert resp.status_code == 422


def test_summary_link_tapped_is_recorded_with_its_element_id() -> None:
    with patch.object(demo.guest_store, "record_summary_event", return_value=True) as record:
        resp = _client().post("/events", json={"type": "summary_link_tapped", "session_id": SID, "element_id": "003.1"})
    assert resp.status_code == 204
    record.assert_called_once_with(GUEST, "summary_link_tapped", SID, None, "003.1")


def test_summary_link_tapped_accepts_a_complaint_id_without_an_indicator() -> None:
    with patch.object(demo.guest_store, "record_summary_event", return_value=True):
        resp = _client().post("/events", json={"type": "summary_link_tapped", "session_id": SID, "element_id": "003"})
    assert resp.status_code == 204


@pytest.mark.parametrize("body", [
    {"type": "summary_link_tapped"},                                  # no element id
    {"type": "summary_link_tapped", "element_id": "chest pain"},      # outside the pattern
    {"type": "summary_link_tapped", "element_id": "3.1"},             # outside the pattern
    {"type": "summary_link_tapped", "element_id": "003.1", "mode": "walk"},
    {"type": "route_drawn", "element_id": "003.1"},                   # id only on a tap
    {"type": "summary_shown"},                                        # server-only, not postable
])
def test_summary_events_with_bad_fields_are_422(body: dict) -> None:
    assert _client().post("/events", json={"session_id": SID, **body}).status_code == 422


def test_an_unowned_session_for_a_summary_tap_is_404() -> None:
    with patch.object(demo.guest_store, "record_summary_event", return_value=False):
        resp = _client().post("/events", json={"type": "summary_link_tapped", "session_id": SID, "element_id": "003.1"})
    assert resp.status_code == 404


@pytest.mark.parametrize("body, expected", [
    ({"type": "lookup_shown", "duration_ms": 900}, (GUEST, "lookup_shown", None, None, 900)),
    ({"type": "directions_tapped"}, (GUEST, "directions_tapped", None, None, None)),
    ({"type": "call_911_tapped"}, (GUEST, "call_911_tapped", None, None, None)),
    ({"type": "directions_tapped", "session_id": SID}, (GUEST, "directions_tapped", SID, None, None)),
    ({"type": "call_911_tapped", "session_id": SID}, (GUEST, "call_911_tapped", SID, None, None)),
])
def test_funnel_events_are_recorded(body: dict, expected: tuple) -> None:
    with patch.object(demo.guest_store, "record_event", return_value=True) as record:
        resp = _client().post("/events", json=body)
    assert resp.status_code == 204
    record.assert_called_once_with(*expected)  # a missing session stays None, never the text "None"


@pytest.mark.parametrize("body", [
    {"type": "lookup_shown"},                                                    # duration is required
    {"type": "lookup_shown", "duration_ms": 900, "session_id": SID},             # never tied to a chat
    {"type": "lookup_shown", "duration_ms": 900, "mode": "walk"},
    {"type": "lookup_shown", "duration_ms": 900, "element_id": "003"},
    {"type": "lookup_shown", "duration_ms": -1},
    {"type": "lookup_shown", "duration_ms": 120001},
    {"type": "directions_tapped", "duration_ms": 5},
    {"type": "directions_tapped", "mode": "car"},
    {"type": "directions_tapped", "element_id": "003"},
    {"type": "call_911_tapped", "duration_ms": 5},
    {"type": "call_911_tapped", "mode": "car"},
    {"type": "call_911_tapped", "element_id": "003"},
    {"type": "route_drawn"},                                                     # session still required
    {"type": "mode_changed", "mode": "walk"},                                    # session still required
    {"type": "summary_link_tapped", "element_id": "003.1"},                      # session still required
])
def test_funnel_events_with_bad_fields_are_422(body: dict) -> None:
    with patch.object(demo.guest_store, "record_event", return_value=True) as record:
        assert _client().post("/events", json=body).status_code == 422
    record.assert_not_called()


def test_a_tap_for_an_unowned_session_is_404() -> None:
    with patch.object(demo.guest_store, "record_event", return_value=False):
        resp = _client().post("/events", json={"type": "directions_tapped", "session_id": SID})
    assert resp.status_code == 404
