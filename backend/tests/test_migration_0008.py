"""Migration 0008 widens the two slot event checks for the pain, duration and onset taps.

The lists live as literals in the migration file (a migration must not import app code, which changes
later), so these tests are what keeps the file and the closed table in `services/slots.py` in step."""
import importlib.util
from pathlib import Path

import pytest

from services.slots import _SLOTS, ACTIVE_SLOT_TYPES

MIGRATION = Path(__file__).resolve().parents[2] / "migrations" / "postgres" / "versions" / "20261124_0008_slot_types.py"


class _RecordingOp:
    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(self, sql: str) -> None:
        self.statements.append(" ".join(sql.split()))


@pytest.fixture()
def migration(monkeypatch: pytest.MonkeyPatch):
    spec = importlib.util.spec_from_file_location("migration_0008", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    recorder = _RecordingOp()
    monkeypatch.setattr(module, "op", recorder)
    module.recorder = recorder
    return module


def test_it_revises_0007(migration) -> None:
    assert (migration.revision, migration.down_revision) == ("0008", "0007")


def test_every_table_option_id_is_allowed_by_the_option_check(migration) -> None:
    table_ids = {i for rows in _SLOTS.values() for i, _, _ in rows}
    assert set(migration.OPTION_IDS) == table_ids | {"yes", "no", "unsure"}


def test_the_slot_check_allows_the_table_slots_and_keeps_the_retired_name(migration) -> None:
    assert set(migration.SLOT_TYPES) == set(ACTIVE_SLOT_TYPES) | {"yes_no_unsure"}


def test_upgrade_only_replaces_the_two_checks_with_wider_ones(migration) -> None:
    migration.upgrade()
    sql = migration.recorder.statements
    assert len(sql) == 4
    assert sql[0] == "alter table events drop constraint events_slot_type_check"
    assert sql[2] == "alter table events drop constraint events_option_id_check"
    for add, ids in ((sql[1], migration.SLOT_TYPES), (sql[3], migration.OPTION_IDS)):
        assert add.startswith("alter table events add constraint") and all(f"'{i}'" in add for i in ids)
    assert not any("drop column" in s or "drop table" in s for s in sql)


def test_downgrade_deletes_rows_the_old_checks_would_reject_then_restores_them(migration) -> None:
    migration.downgrade()
    sql = migration.recorder.statements
    assert sql[0].startswith("delete from events where")
    for new_value in ("pain_band", "duration", "onset", "mild", "week_plus", "over_week"):
        assert f"'{new_value}'" in sql[0]
    assert "('yes_no_unsure')" in sql[2] and "('yes', 'no', 'unsure')" in sql[4]
