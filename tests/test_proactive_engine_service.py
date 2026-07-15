import sqlite3

from app.db import SCHEMA
from app.services.memory_service import set_contact_importance
from app.services.proactive_engine_service import get_alerts, mark_alert_status, run_proactive_scan


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def test_proactive_scan_creates_overdue_and_dense_deadline_alerts():
    conn = _conn()
    conn.execute(
        """
        INSERT INTO actions (
            email_id, source_type, action_type, title, detail, deadline_iso, event_time_iso,
            owner, urgency_score, confidence, status, metadata_json, created_at, updated_at
        )
        VALUES
        (1, 'email', 'task', 'A1', NULL, '2020-01-01T10:00:00+10:00', NULL, NULL, 3, 0.9, 'open', '{}', '2026-01-01', '2026-01-01'),
        (2, 'email', 'task', 'A2', NULL, '2026-12-01T09:00:00+10:00', NULL, NULL, 3, 0.9, 'open', '{}', '2026-01-01', '2026-01-01'),
        (3, 'email', 'task', 'A3', NULL, '2026-12-01T10:00:00+10:00', NULL, NULL, 3, 0.9, 'open', '{}', '2026-01-01', '2026-01-01'),
        (4, 'email', 'task', 'A4', NULL, '2026-12-01T11:00:00+10:00', NULL, NULL, 3, 0.9, 'open', '{}', '2026-01-01', '2026-01-01')
        """
    )
    conn.commit()
    out = run_proactive_scan(conn)
    assert out["ok"] is True
    got = get_alerts(conn, status="open", limit=20)
    types = {x["alert_type"] for x in got["items"]}
    assert "overdue_action" in types
    assert "dense_deadline" in types


def test_proactive_scan_detects_important_unread_sender():
    conn = _conn()
    set_contact_importance(conn, contact="UNSW", importance=10, source="manual_api")
    conn.execute(
        """
        INSERT INTO emails (
            folder, uid, message_id, subject, from_addr, from_display, to_addrs, cc_addrs,
            date_iso, body_text, imap_seen, fetched_at
        )
        VALUES ('INBOX', '1', 'm1', 'Exam Notice', 'noreply@unsw.edu.au', 'UNSW', '', '', '2026-01-01', 'body', 0, '2026-01-01')
        """
    )
    conn.commit()
    run_proactive_scan(conn)
    got = get_alerts(conn, status="open", limit=20)
    assert any(x["alert_type"] == "important_unread" for x in got["items"])


def test_mark_alert_status():
    conn = _conn()
    conn.execute(
        """
        INSERT INTO agent_alerts (
            alert_type, title, detail, severity, score, signature, status, metadata_json, created_at, updated_at
        )
        VALUES ('x', 't', 'd', 'low', 0.2, 'sig-x', 'open', '{}', '2026-01-01', '2026-01-01')
        """
    )
    conn.commit()
    out = mark_alert_status(conn, alert_id=1, status="resolved")
    assert out["ok"] is True
