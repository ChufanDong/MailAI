import sqlite3

from app.db import SCHEMA
from app.services.calendar_service import confirm_chat_calendar_proposal, create_chat_calendar_proposal


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def test_confirm_single_proposal_requires_db_verification():
    conn = _conn()
    created = create_chat_calendar_proposal(
        conn,
        title="单条测试",
        start_iso="2026-05-10T10:00:00+10:00",
    )
    assert created["ok"] is True
    out = confirm_chat_calendar_proposal(
        conn,
        proposal_id=int(created["proposal_id"]),
        confirm=True,
    )
    assert out["ok"] is True
    assert out["executed"] is True
    assert out.get("event_id") is not None
