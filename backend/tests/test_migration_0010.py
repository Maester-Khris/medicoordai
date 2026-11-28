"""Migration 0010 only widens the events rules for the three funnel events (lookup and taps)."""
import importlib.util
from pathlib import Path

import pytest

MIGRATION = Path(__file__).resolve().parents[2] / "migrations" / "postgres" / "versions" / "20261128_0010_funnel_events.py"
OLD_TYPES = (
    "session_started", "recommendation_shown", "route_drawn", "mode_changed",
    "slot_asked", "answer_tapped", "summary_shown", "summary_link_tapped",
)
NEW_TYPES = ("lookup_shown", "directions_tapped", "call_911_tapped")


class _RecordingOp:
    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(self, sql: str) -> None:
        self.statements.append(" ".join(sql.split()))


@pytest.fixture()
def migration(monkeypatch: pytest.MonkeyPatch):
    spec = importlib.util.spec_from_file_location("migration_0010", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    recorder = _RecordingOp()
    monkeypatch.setattr(module, "op", recorder)
    module.recorder = recorder
    return module


def _added(sql: list[str], name: str) -> str:
    found = [s for s in sql if s.startswith(f"alter table events add constraint {name} ")]
    assert len(found) == 1, name
    return found[0]


def test_it_revises_0009(migration) -> None:
    assert (migration.revision, migration.down_revision) == ("0010", "0009")


def test_upgrade_keeps_every_old_type_and_adds_the_three_new_ones(migration) -> None:
    migration.upgrade()
    check = _added(migration.recorder.statements, "events_type_check")
    assert all(f"'{t}'" in check for t in OLD_TYPES + NEW_TYPES)


def test_upgrade_allows_a_duration_on_lookup_shown_and_requires_it(migration) -> None:
    migration.upgrade()
    sql = migration.recorder.statements
    assert "alter table events drop constraint events_duration_only_on_mode_changed" in sql
    timed = _added(sql, "events_duration_only_on_timed_events")
    assert "duration_ms is null or type in ('mode_changed', 'lookup_shown')" in timed
    fields = _added(sql, "events_lookup_shown_fields")
    assert "type <> 'lookup_shown' or (session_id is null and duration_ms is not null)" in fields


def test_upgrade_removes_no_data_column_or_index(migration) -> None:
    migration.upgrade()
    banned = ("drop column", "drop table", "drop index", "delete ", "update ")
    assert not any(word in s for s in migration.recorder.statements for word in banned)


def test_downgrade_deletes_the_new_rows_first_then_restores_the_old_checks(migration) -> None:
    migration.downgrade()
    sql = migration.recorder.statements
    assert sql[0].startswith("delete from events where type in")
    assert all(f"'{t}'" in sql[0] for t in NEW_TYPES)
    restored = _added(sql, "events_type_check")
    assert not any(f"'{t}'" in restored for t in NEW_TYPES)
    assert "duration_ms is null or type = 'mode_changed'" in _added(sql, "events_duration_only_on_mode_changed")
