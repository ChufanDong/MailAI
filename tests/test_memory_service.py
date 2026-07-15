import sqlite3

from app.db import SCHEMA
from app.services.memory_service import (
    get_preference_snapshot,
    learn_from_feedback,
    set_contact_importance,
    set_user_preference,
)


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def test_set_user_preference_and_snapshot():
    conn = _conn()
    out = set_user_preference(
        conn,
        key="avoid_morning_meetings",
        value=True,
        source="explicit_user_feedback",
        actor="tester",
    )
    assert out["ok"] is True
    snap = get_preference_snapshot(conn)
    assert snap["ok"] is True
    assert snap["preferences"]["avoid_morning_meetings"] is True


def test_set_contact_importance_outputs_important_contacts():
    conn = _conn()
    out = set_contact_importance(
        conn,
        contact="Thomas",
        importance=9,
        source="manual_api",
        actor="tester",
    )
    assert out["ok"] is True
    snap = get_preference_snapshot(conn)
    assert "Thomas" in snap["important_contacts"]


def test_learn_from_feedback_cancel_writes_memory():
    conn = _conn()
    out = learn_from_feedback(
        conn,
        feedback_type="cancel",
        key="calendar.default_duration",
        value=60,
        source="confirmed_action",
        actor="system",
    )
    assert out["ok"] is True
    snap = get_preference_snapshot(conn)
    assert snap["preferences"]["calendar.default_duration"]["cancel_count"] == 1
