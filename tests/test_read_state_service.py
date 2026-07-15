import sqlite3

from app.db import SCHEMA
from app.services.read_state_service import (
    parse_read_state_request,
    run_set_emails_read_state,
)


def test_parse_read_state_request_invalid():
    ids, err = parse_read_state_request({"ids": [], "read": True})
    assert ids is None
    assert "ids" in err


def test_parse_read_state_request_valid():
    ids, read = parse_read_state_request({"ids": [1, "2", "x", 1], "read": "true"})
    assert ids == [1, 2]
    assert read is True


def test_run_set_emails_read_state_calls_apply():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    conn.execute("INSERT INTO emails(id, folder, uid, imap_seen) VALUES (1, 'INBOX', '1', 0), (2, 'INBOX', '2', 1)")
    conn.commit()

    called = {}

    def apply(_conn, ids, read):
        called["ids"] = ids
        called["read"] = read
        return {"ok": True, "updated": len(ids), "errors": [], "imap": {"skipped": True}}

    out = run_set_emails_read_state(conn, {"ids": [1, 2], "read": False}, apply_bulk_fn=apply)
    assert out["ok"] is True
    assert out["updated"] == 2
    assert called["ids"] == [1, 2]
    assert called["read"] is False
