import sqlite3

from app.db import SCHEMA
from app.services.pending_action_service import (
    STATE_WAITING,
    clear_pending_action,
    create_pending_action,
    get_pending_action,
    get_waiting_pending_action,
    save_pending_action,
    transition_pending_action,
)


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def test_save_and_get_pending_action():
    conn = _conn()
    save_pending_action(
        conn,
        scope="web_shared",
        payload={"type": "confirm_proposals", "proposal_ids": [1, 2], "title": "删除日程"},
        ttl_minutes=10,
    )
    got = get_pending_action(conn, scope="web_shared")
    assert got is not None
    assert got["type"] == "confirm_proposals"
    assert got["proposal_ids"] == [1, 2]
    assert got["target_ids"] == [1, 2]


def test_clear_pending_action():
    conn = _conn()
    save_pending_action(conn, scope="x", payload={"type": "confirm_proposals", "proposal_ids": [1]})
    clear_pending_action(conn, scope="x")
    assert get_pending_action(conn, scope="x") is None


def test_state_machine_create_waiting_and_transition():
    conn = _conn()
    out = create_pending_action(
        conn,
        scope="web_shared",
        action_type="calendar_change",
        tool_name="prepare_calendar_changes",
        arguments={"proposal_ids": [1]},
        user_id="u1",
    )
    assert out["ok"] is True
    waiting = get_waiting_pending_action(conn, scope="web_shared", user_id="u1")
    assert waiting is not None
    assert waiting["state"] == STATE_WAITING
    ok = transition_pending_action(
        conn,
        pending_action_id=int(waiting["id"]),
        to_state="confirmed",
        actor="tester",
    )
    assert ok is True
