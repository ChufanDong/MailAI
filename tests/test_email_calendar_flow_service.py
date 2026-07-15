import sqlite3

from app.db import SCHEMA
from app.services.email_calendar_flow_service import run_email_to_calendar_flow
from app.services.pending_action_service import get_pending_action


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def test_email_to_calendar_flow_creates_pending_when_no_conflict():
    conn = _conn()
    conn.execute(
        """
        INSERT INTO emails(
            folder, uid, message_id, subject, from_addr, date_iso, body_text, imap_seen, archived, fetched_at
        )
        VALUES ('INBOX', 'u1', 'm1', 'Interview on Friday', 'x@y.com', '2026-05-01T09:00:00+10:00',
                'Interview time: 2026-05-02 15:00', 0, 0, '2026-05-01T09:00:00+10:00')
        """
    )
    conn.commit()
    out = run_email_to_calendar_flow(conn, scope="web_shared", user_id="u1", email_id=1)
    assert out["ok"] is True
    pending = get_pending_action(conn, scope="web_shared")
    assert pending is not None
    assert pending.get("type") == "confirm_proposals"


def test_email_to_calendar_flow_stops_on_conflict():
    conn = _conn()
    conn.execute(
        """
        INSERT INTO emails(
            folder, uid, message_id, subject, from_addr, date_iso, body_text, imap_seen, archived, fetched_at
        )
        VALUES ('INBOX', 'u1', 'm1', 'Interview on Friday', 'x@y.com', '2026-05-01T09:00:00+10:00',
                'Interview time: 2026-05-02 15:00', 0, 0, '2026-05-01T09:00:00+10:00')
        """
    )
    conn.execute(
        """
        INSERT INTO calendar_events(source_id, proposal_id, external_uid, title, detail, start_iso, end_iso, timezone, date_key, selected, created_at, updated_at)
        VALUES (NULL, NULL, 'x', 'Existing', '', '2026-05-02T15:00:00', '2026-05-02T16:00:00', 'Australia/Sydney', '2026-05-02', 0, '2026-01-01', '2026-01-01')
        """
    )
    conn.commit()
    out = run_email_to_calendar_flow(conn, scope="web_shared", user_id="u1", email_id=1)
    assert out["ok"] is True
    assert out["status"] == "conflict_detected"
