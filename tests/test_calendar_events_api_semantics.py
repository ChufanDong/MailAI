import sqlite3

from app.db import SCHEMA, add_calendar_event
from app.services.calendar_service import list_events_for_day


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def test_list_events_without_date_returns_all():
    conn = _conn()
    add_calendar_event(
        conn,
        source_id=None,
        proposal_id=None,
        external_uid="a",
        title="A",
        detail=None,
        start_iso="2026-05-01T09:00:00+10:00",
        end_iso=None,
        timezone="Australia/Sydney",
        date_key="2026-05-01",
    )
    add_calendar_event(
        conn,
        source_id=None,
        proposal_id=None,
        external_uid="b",
        title="B",
        detail=None,
        start_iso="2026-05-02T09:00:00+10:00",
        end_iso=None,
        timezone="Australia/Sydney",
        date_key="2026-05-02",
    )
    conn.commit()
    out = list_events_for_day(conn, date_key=None)
    assert out["ok"] is True
    assert out["date"] is None
    assert len(out["items"]) == 2
