import sqlite3

from app.db import SCHEMA
from app.services.behavior_service import infer_preferences_from_observations, record_observation


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def test_infer_avoid_morning_from_observations():
    conn = _conn()
    for _ in range(4):
        record_observation(
            conn,
            user_id="u1",
            event_type="calendar_reject_morning",
            target_type="calendar_event",
            target_id="1",
            metadata={},
        )
    out = infer_preferences_from_observations(conn, user_id="u1", min_confidence=0.75)
    assert out["ok"] is True
    assert any(x["key"] == "avoid_morning_meetings" for x in out["inferred"])


def test_infer_contact_importance_from_quick_reply():
    conn = _conn()
    for _ in range(3):
        record_observation(
            conn,
            user_id="u1",
            event_type="email_quick_reply",
            target_type="contact",
            target_id="Thomas",
            metadata={},
        )
    out = infer_preferences_from_observations(conn, user_id="u1")
    assert any(str(x["key"]).startswith("contact_importance:Thomas") for x in out["inferred"])
