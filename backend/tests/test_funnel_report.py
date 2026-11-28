"""scripts/funnel_report.sql against the local rehearsal DB (revision 0010).

The rows are dated in 2099 and the report starts there, so other local rows cannot change the numbers.
Skipped when the container is not running.
"""
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

LOCAL_DSN = "postgresql://postgres:postgres@localhost:5433/medicoord_demo"
REPORT = Path(__file__).resolve().parents[1] / "scripts" / "funnel_report.sql"
SINCE = "2099-03-01"


@pytest.fixture()
def db():
    try:
        conn = psycopg.connect(LOCAL_DSN, connect_timeout=3, autocommit=True, row_factory=dict_row)
    except psycopg.OperationalError:
        pytest.skip("local rehearsal DB not running")
    guests: list[str] = []
    conn.guests = guests  # type: ignore[attr-defined]
    yield conn
    for table in ("feedback", "events"):
        conn.execute(f"delete from {table} where guest_id = any(%s::uuid[])", (guests,))
    conn.execute("delete from guests where id = any(%s::uuid[])", (guests,))
    conn.close()


def _guest(db, internal: bool = False) -> str:
    gid = str(uuid.uuid4())
    db.execute("insert into guests (id, is_internal) values (%s, %s)", (gid, internal))
    db.guests.append(gid)
    return gid


def _event(db, guest: str, kind: str, at: str, session: str | None = None, duration: int | None = None) -> None:
    db.execute(
        "insert into events (guest_id, session_id, type, duration_ms, created_at) values (%s, %s, %s, %s, %s)",
        (guest, session, kind, duration, f"{at}+00"),
    )


def _thumb(db, guest: str, thumb: str, at: str) -> None:
    db.execute(
        "insert into feedback (guest_id, session_id, message_id, thumb, created_at) values (%s, %s, %s, %s, %s)",
        (guest, str(uuid.uuid4()), str(uuid.uuid4()), thumb, f"{at}+00"),
    )


def _report(db) -> dict:
    sql = REPORT.read_text()
    assert "%" not in sql and ":'since'" in sql
    rows = db.execute(sql.replace(":'since'", "%(since)s"), {"since": SINCE}).fetchall()
    assert len(rows) == 1
    return rows[0]


def _seed(db) -> None:
    visitor = _guest(db)
    # chat reached: recommendation and two taps on the same session count once
    reached = str(uuid.uuid4())
    _event(db, visitor, "session_started", "2099-03-02 10:00", reached)
    _event(db, visitor, "recommendation_shown", "2099-03-02 10:01", reached)
    _event(db, visitor, "directions_tapped", "2099-03-02 10:02", reached)
    _event(db, visitor, "call_911_tapped", "2099-03-02 10:03", reached)
    # chat not reached: a recommendation and no tap
    quiet = str(uuid.uuid4())
    _event(db, visitor, "session_started", "2099-03-02 11:00", quiet)
    _event(db, visitor, "recommendation_shown", "2099-03-02 11:01", quiet)
    # chat not reached: a tap and no recommendation at all
    no_facility = str(uuid.uuid4())
    _event(db, visitor, "session_started", "2099-03-02 12:00", no_facility)
    _event(db, visitor, "call_911_tapped", "2099-03-02 12:01", no_facility)
    # chat reached: only the first tap of a type is stored, so a 911 tap made before the
    # recommendation must still count; a later one would have been dropped by the database
    early = str(uuid.uuid4())
    _event(db, visitor, "session_started", "2099-03-02 13:00", early)
    _event(db, visitor, "call_911_tapped", "2099-03-02 13:01", early)
    _event(db, visitor, "recommendation_shown", "2099-03-02 13:02", early)

    # lookup reached: two lookups the same day are one started unit
    looker = _guest(db)
    _event(db, looker, "lookup_shown", "2099-03-03 09:00", duration=1000)
    _event(db, looker, "lookup_shown", "2099-03-03 09:05", duration=3000)
    _event(db, looker, "directions_tapped", "2099-03-03 09:06")
    _event(db, looker, "call_911_tapped", "2099-03-03 09:07")
    # the same guest next day, no tap: a second unit, not reached
    _event(db, looker, "lookup_shown", "2099-03-04 09:00", duration=2000)

    # not reached: the only tap came before the first lookup of the day
    early_tapper = _guest(db)
    _event(db, early_tapper, "call_911_tapped", "2099-03-03 08:00")
    _event(db, early_tapper, "lookup_shown", "2099-03-03 08:30", duration=5000)
    # another guest's tap must not count for them
    _event(db, _guest(db), "directions_tapped", "2099-03-03 08:45")

    # internal visits are excluded everywhere
    owner = _guest(db, internal=True)
    own_chat = str(uuid.uuid4())
    _event(db, owner, "session_started", "2099-03-02 10:00", own_chat)
    _event(db, owner, "recommendation_shown", "2099-03-02 10:01", own_chat)
    _event(db, owner, "directions_tapped", "2099-03-02 10:02", own_chat)
    _event(db, owner, "lookup_shown", "2099-03-03 09:00", duration=90000)
    _event(db, owner, "directions_tapped", "2099-03-03 09:01")
    _thumb(db, owner, "up", "2099-03-02 10:05")

    # before the start date: excluded
    _event(db, visitor, "lookup_shown", "2099-02-27 09:00", duration=100)
    _thumb(db, visitor, "down", "2099-02-27 09:00")

    _thumb(db, visitor, "up", "2099-03-02 10:05")
    _thumb(db, visitor, "up", "2099-03-02 11:05")
    _thumb(db, looker, "down", "2099-03-03 09:10")


def test_the_report_counts_the_funnel(db) -> None:
    _seed(db)
    row = _report(db)
    assert (row["chat_started"], row["chat_reached"]) == (4, 2)
    assert (row["lookup_started"], row["lookup_reached"]) == (3, 1)
    assert float(row["sprint_metric"]) == pytest.approx(3 / 7, abs=0.001)
    assert float(row["median_lookup_ms"]) == pytest.approx(2500)  # 1000, 2000, 3000, 5000
    assert (row["external_lookups"], row["external_lookup_guests"]) == (4, 2)
    assert (row["thumbs_up"], row["thumbs_down"]) == (2, 1)


def test_the_report_has_no_metric_when_nothing_started(db) -> None:
    row = _report(db)
    assert (row["chat_started"], row["lookup_started"]) == (0, 0)
    assert row["sprint_metric"] is None and row["median_lookup_ms"] is None
