import sqlite3

from app.db import SCHEMA
from app.services.calendar_service import add_source, approve_proposal, generate_proposals_from_actions


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def test_add_source_rejects_non_http_url():
    conn = _conn()
    out = add_source(conn, name="x", url="file:///tmp/a.ics", source_type="ics")
    assert out["ok"] is False


def test_generate_proposals_from_actions_creates_pending_rows():
    conn = _conn()
    conn.execute(
        """
        INSERT INTO actions (
            email_id, source_type, action_type, title, detail, deadline_iso, event_time_iso,
            owner, urgency_score, confidence, status, metadata_json, created_at, updated_at
        )
        VALUES (1, 'email', 'task', 'T1', 'D1', '2026-05-01T09:00:00+10:00', NULL, NULL, 3, 0.8, 'open', '{}', '2026-01-01', '2026-01-01')
        """
    )
    conn.commit()
    out = generate_proposals_from_actions(conn, limit=10)
    assert out["ok"] is True
    assert out["created"] == 1


def test_approve_proposal_requires_pending():
    conn = _conn()
    conn.execute(
        """
        INSERT INTO calendar_change_proposals (
            action_id, title, detail, start_iso, end_iso, timezone, status, reason, created_at, decided_at
        )
        VALUES (1, 'P1', NULL, '2026-05-01T09:00:00+10:00', NULL, 'Australia/Sydney', 'approved', 'x', '2026-01-01', '2026-01-01')
        """
    )
    conn.commit()
    out = approve_proposal(conn, 1)
    assert out["ok"] is False
