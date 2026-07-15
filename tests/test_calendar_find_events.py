import sqlite3

from app.db import SCHEMA, add_calendar_event
from app.services.calendar_service import find_calendar_events, set_calendar_event_selected_state


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def test_find_calendar_events_by_keyword():
    conn = _conn()
    add_calendar_event(
        conn,
        source_id=None,
        proposal_id=None,
        external_uid="1",
        title="海底捞晚饭",
        detail="聚餐",
        start_iso="2026-05-01T18:00:00+10:00",
        end_iso=None,
        timezone="Australia/Sydney",
        date_key="2026-05-01",
    )
    add_calendar_event(
        conn,
        source_id=None,
        proposal_id=None,
        external_uid="2",
        title="COMP6713答疑会",
        detail="Teams",
        start_iso="2026-05-01T16:00:00+10:00",
        end_iso=None,
        timezone="Australia/Sydney",
        date_key="2026-05-01",
    )
    conn.commit()
    out = find_calendar_events(conn, keyword="海底捞", date_key=None, limit=20)
    assert out["ok"] is True
    assert out["count"] == 1
    assert out["items"][0]["title"] == "海底捞晚饭"


def test_find_calendar_events_selected_only():
    conn = _conn()
    e1 = add_calendar_event(
        conn,
        source_id=None,
        proposal_id=None,
        external_uid="1",
        title="去超市",
        detail=None,
        start_iso="2026-05-01T10:00:00+10:00",
        end_iso=None,
        timezone="Australia/Sydney",
        date_key="2026-05-01",
    )
    add_calendar_event(
        conn,
        source_id=None,
        proposal_id=None,
        external_uid="2",
        title="咨询会",
        detail=None,
        start_iso="2026-05-01T16:00:00+10:00",
        end_iso=None,
        timezone="Australia/Sydney",
        date_key="2026-05-01",
    )
    conn.commit()
    set_calendar_event_selected_state(conn, event_id=e1, selected=True)
    out = find_calendar_events(conn, date_key="2026-05-01", selected_only=True, limit=20)
    assert out["ok"] is True
    assert out["count"] == 1
    assert out["items"][0]["event_id"] == e1
