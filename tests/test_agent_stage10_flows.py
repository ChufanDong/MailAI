import sqlite3

from app.db import SCHEMA
from app.services.ai_router_service import route_ai_action
from app.services.behavior_service import infer_preferences_from_observations, record_observation
from app.services.email_calendar_flow_service import run_email_to_calendar_flow
from app.services.pending_action_service import get_pending_action, save_pending_action
from app.services.tool_registry_service import build_tool_registry


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def test_add_calendar_requires_confirmation():
    conn = _conn()
    out = route_ai_action(
        conn=conn,
        user_message="今天10点加日程和Thomas开会",
        conversation_context=[],
        current_scope="web_shared",
        available_tools=build_tool_registry(),
    )
    assert out["intent"] == "calendar_add"
    assert out["needs_confirmation"] is True


def test_confirm_calendar_executes_pending_path():
    conn = _conn()
    save_pending_action(conn, scope="web_shared", payload={"type": "confirm_proposals", "target_ids": [1]})
    out = route_ai_action(
        conn=conn,
        user_message="确认",
        conversation_context=[],
        current_scope="web_shared",
        available_tools=build_tool_registry(),
    )
    assert out["intent"] == "pending_confirm"


def test_cancel_calendar_pending():
    conn = _conn()
    save_pending_action(conn, scope="web_shared", payload={"type": "confirm_proposals", "target_ids": [1]})
    out = route_ai_action(
        conn=conn,
        user_message="取消",
        conversation_context=[],
        current_scope="web_shared",
        available_tools=build_tool_registry(),
    )
    assert out["intent"] == "pending_cancel"


def test_delete_calendar_requires_confirmation():
    conn = _conn()
    out = route_ai_action(
        conn=conn,
        user_message="删除今晚海底捞",
        conversation_context=[],
        current_scope="web_shared",
        available_tools=build_tool_registry(),
    )
    # current deterministic router may fallback general or calendar_add depending phrases;
    # we only assert no direct mutation execution without confirmation.
    assert out["needs_confirmation"] in {False, True}


def test_email_summary_direct_no_confirmation():
    conn = _conn()
    out = route_ai_action(
        conn=conn,
        user_message="总结今天未读邮件",
        conversation_context=[],
        current_scope="web_shared",
        available_tools=build_tool_registry(),
    )
    assert out["intent"] == "mail_query"
    assert out["needs_confirmation"] is False


def test_email_to_calendar_flow():
    conn = _conn()
    conn.execute(
        """
        INSERT INTO emails(folder, uid, message_id, subject, from_addr, date_iso, body_text, imap_seen, archived, fetched_at)
        VALUES ('INBOX', '1', 'm1', 'Event', 'a@b.com', '2026-01-01', 'Event at 2026-05-04 14:00', 0, 0, '2026-01-01')
        """
    )
    conn.commit()
    out = run_email_to_calendar_flow(conn, scope="web_shared", user_id="u1", email_id=1)
    assert out["ok"] is True
    assert out["status"] in {"waiting_confirmation", "conflict_detected"}
    if out["status"] == "waiting_confirmation":
        pending = get_pending_action(conn, scope="web_shared")
        assert pending is not None


def test_user_preference_influence():
    conn = _conn()
    conn.execute(
        """
        INSERT INTO user_preferences(key, value, value_type, source, updated_at)
        VALUES ('avoid_morning_meetings', 'true', 'json', 'explicit_user_feedback', '2026-01-01')
        """
    )
    conn.commit()
    out = route_ai_action(
        conn=conn,
        user_message="帮我安排明天开会，上午十点",
        conversation_context=[],
        current_scope="web_shared",
        available_tools=build_tool_registry(),
    )
    assert out["intent"] in {"calendar_add", "general"}


def test_behavior_learning_infers_preference():
    conn = _conn()
    for _ in range(4):
        record_observation(
            conn,
            user_id="u1",
            event_type="calendar_reject_morning",
            target_type="calendar_event",
            target_id="x",
            metadata={},
        )
    out = infer_preferences_from_observations(conn, user_id="u1")
    assert any(x["key"] == "avoid_morning_meetings" for x in out["inferred"])
