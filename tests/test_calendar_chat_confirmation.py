import sqlite3

from app.db import SCHEMA
from app.services.calendar_service import confirm_chat_calendar_proposal, create_chat_calendar_proposal


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def test_create_calendar_proposal_pending():
    conn = _conn()
    out = create_chat_calendar_proposal(
        conn,
        title="提交作业",
        start_iso="2026-05-01T09:00:00+10:00",
        detail="课程作业",
    )
    assert out["ok"] is True
    assert out["status"] == "pending"
    assert "确认" in out["confirmation_prompt"]


def test_confirm_calendar_proposal_true_executes_event():
    conn = _conn()
    created = create_chat_calendar_proposal(
        conn,
        title="提交作业",
        start_iso="2026-05-01T09:00:00+10:00",
    )
    pid = int(created["proposal_id"])
    out = confirm_chat_calendar_proposal(conn, proposal_id=pid, confirm=True)
    assert out["ok"] is True
    assert out["executed"] is True
    assert out.get("event_id") is not None
