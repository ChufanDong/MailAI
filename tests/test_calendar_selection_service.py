import sqlite3

from app.db import SCHEMA, add_calendar_event, get_calendar_event_by_id
from app.services.calendar_service import (
    set_calendar_event_selected_state,
    set_calendar_events_selected_state_bulk,
)


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def test_set_calendar_event_selected_state():
    conn = _conn()
    eid = add_calendar_event(
        conn,
        source_id=None,
        proposal_id=None,
        external_uid="x",
        title="测试日程",
        detail=None,
        start_iso="2026-05-01T10:00:00+10:00",
        end_iso=None,
        timezone="Australia/Sydney",
        date_key="2026-05-01",
    )
    conn.commit()
    out = set_calendar_event_selected_state(conn, event_id=eid, selected=True)
    assert out["ok"] is True
    row = get_calendar_event_by_id(conn, eid)
    assert int(row["selected"]) == 1


def test_set_calendar_events_selected_state_bulk():
    conn = _conn()
    e1 = add_calendar_event(
        conn,
        source_id=None,
        proposal_id=None,
        external_uid="1",
        title="A",
        detail=None,
        start_iso="2026-05-01T10:00:00+10:00",
        end_iso=None,
        timezone="Australia/Sydney",
        date_key="2026-05-01",
    )
    e2 = add_calendar_event(
        conn,
        source_id=None,
        proposal_id=None,
        external_uid="2",
        title="B",
        detail=None,
        start_iso="2026-05-01T11:00:00+10:00",
        end_iso=None,
        timezone="Australia/Sydney",
        date_key="2026-05-01",
    )
    conn.commit()
    out = set_calendar_events_selected_state_bulk(conn, ids=[e1, e2], selected=True)
    assert out["ok"] is True
    assert out["updated"] == 2
