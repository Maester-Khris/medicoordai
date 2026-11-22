import os
import sys
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from services import lookup_events

IP = "203.0.113.77"


@pytest.fixture(autouse=True)
def salt(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOOKUP_CALLER_SALT", "pepper")


def test_caller_hash_is_stable_within_a_day_and_changes_across_days() -> None:
    a = lookup_events.caller_hash(IP, "2026-11-23", "pepper")
    assert a == lookup_events.caller_hash(IP, "2026-11-23", "pepper")
    assert a != lookup_events.caller_hash(IP, "2026-11-24", "pepper")
    assert a != lookup_events.caller_hash(IP, "2026-11-23", "other-salt")


def test_caller_hash_does_not_contain_the_ip() -> None:
    value = lookup_events.caller_hash(IP, "2026-11-23", "pepper")
    assert IP not in value and len(value) == 64


def test_record_inserts_day_caller_outcome_only() -> None:
    with patch.object(lookup_events.demo_db, "execute") as execute:
        lookup_events.record(IP, "resolved")
    sql, params = execute.call_args.args
    assert "lookup_events" in sql
    assert len(params) == 3
    day, caller, outcome = params
    assert outcome == "resolved" and len(day) == 10 and len(caller) == 64
    assert IP not in " ".join(str(p) for p in params)


def test_record_without_salt_skips_and_does_not_raise(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LOOKUP_CALLER_SALT", raising=False)
    with patch.object(lookup_events.demo_db, "execute") as execute:
        lookup_events.record(IP, "cache_hit")
    execute.assert_not_called()


def test_record_swallows_database_errors(caplog: pytest.LogCaptureFixture) -> None:
    with patch.object(lookup_events.demo_db, "execute", side_effect=RuntimeError("db down")):
        lookup_events.record(IP, "not_found")
    assert IP not in caplog.text
