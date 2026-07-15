import sqlite3

from app.db import SCHEMA, add_calendar_event
from app.services.calendar_service import remove_calendar_event


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def test_remove_calendar_event_success():
    conn = _conn()
    eid = add_calendar_event(
        conn,
        source_id=None,
        proposal_id=None,
        external_uid="x",
        title="T",
        detail=None,
        start_iso="2026-05-01T09:00:00+10:00",
        end_iso=None,
        timezone="Australia/Sydney",
        date_key="2026-05-01",
    )
    conn.commit()
    out = remove_calendar_event(conn, eid)
    assert out["ok"] is True
    assert out["deleted"] is True


def test_remove_calendar_event_not_found():
    conn = _conn()
    out = remove_calendar_event(conn, 9999)
    assert out["ok"] is False
