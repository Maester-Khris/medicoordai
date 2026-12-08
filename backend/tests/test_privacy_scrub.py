"""Gate for plan Task 3: coordinates never reach logs or error events."""
import logging
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import observability
from observability import CoordinateScrubFilter, _scrub_coordinates


def test_dict_keys_are_redacted_at_any_depth() -> None:
    event = {
        "request": {"origin": {"lat": 43.7001, "lng": -79.4002}},
        "items": [{"user_lat": 43.7, "user_lng": -79.4, "facility_id": "f1", "minutes": 12}],
        "lat": 43.7001,
        "lng": -79.4002,
    }
    out = _scrub_coordinates(event)
    assert out["request"]["origin"] == "[removed]"
    assert out["items"][0]["user_lat"] == "[removed]" and out["items"][0]["user_lng"] == "[removed]"
    assert out["lat"] == "[removed]" and out["lng"] == "[removed]"
    assert out["items"][0]["facility_id"] == "f1" and out["items"][0]["minutes"] == 12


def test_json_text_is_redacted() -> None:
    for text in ('{"lat": 43.7001, "lng": -79.4002, "id": 5}', '{"lat":43.7001,"lng":-79.4002,"id":5}'):
        out = _scrub_coordinates(text)
        assert "43.7001" not in out and "79.4002" not in out
        assert '"id"' in out and "5" in out


def test_query_string_scrub_still_works() -> None:
    out = _scrub_coordinates("GET /facilities/nearby?lat=43.7001&lng=-79.4002&radius_m=500 HTTP/1.1")
    assert "43.7001" not in out and "79.4002" not in out
    assert "radius_m=500" in out and "lat=[removed]" in out


def test_other_numbers_and_text_are_untouched() -> None:
    assert _scrub_coordinates("facility_id=12 minutes=15 latency=3") == "facility_id=12 minutes=15 latency=3"
    assert _scrub_coordinates(42) == 42


def test_filter_scrubs_message_args_and_extra() -> None:
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "routing %s", ('{"lat": 43.7001}',), None)
    record.origin = {"lat": 43.7001, "lng": -79.4002}
    record.facility_id = "f1"
    assert CoordinateScrubFilter().filter(record) is True
    assert "43.7001" not in str(record.args)
    assert record.origin == "[removed]"
    assert record.facility_id == "f1"


def test_filter_scrubs_a_json_message() -> None:
    record = logging.LogRecord("t", logging.INFO, __file__, 1, '{"lat": 43.7001, "lng": -79.4002}', (), None)
    CoordinateScrubFilter().filter(record)
    assert "43.7001" not in record.getMessage() and "79.4002" not in record.getMessage()


def test_init_logging_puts_the_filter_on_every_root_handler() -> None:
    root = logging.getLogger()
    saved_handlers, saved_level = list(root.handlers), root.level
    try:
        observability.init_logging()
        assert root.handlers
        assert all(any(isinstance(f, CoordinateScrubFilter) for f in h.filters) for h in root.handlers)
    finally:
        root.handlers = saved_handlers
        root.setLevel(saved_level)


def test_free_text_coordinates_are_redacted_but_look_alike_words_are_not() -> None:
    out = _scrub_coordinates("routing for lat=43.7001, lng=-79.4002 and user_lat=43.7 done")
    assert "43.7001" not in out and "79.4002" not in out and "user_lat=[removed]" in out
    assert _scrub_coordinates("latency=3 flat=4 plat=5") == "latency=3 flat=4 plat=5"
