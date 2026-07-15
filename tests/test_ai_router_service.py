import sqlite3

from app.db import SCHEMA
from app.services.ai_router_service import route_ai_action, validate_router_actions
from app.services.pending_action_service import save_pending_action
from app.services.tool_registry_service import build_tool_registry


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def test_router_confirm_uses_pending_first():
    conn = _conn()
    save_pending_action(
        conn,
        scope="web_shared",
        payload={"type": "confirm_proposals", "target_ids": [1], "title": "x"},
    )
    out = route_ai_action(
        conn=conn,
        user_message="确认",
        conversation_context=[],
        current_scope="web_shared",
        available_tools=build_tool_registry(),
    )
    assert out["intent"] == "pending_confirm"
    assert out["actions"][0]["tool"] == "confirm_calendar_changes"


def test_router_calendar_add_returns_prepare_and_needs_confirmation():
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
    assert out["actions"][0]["tool"] == "prepare_calendar_changes"
    ok, err = validate_router_actions(out["actions"])
    assert ok is True
    assert err is None


def test_router_email_to_calendar_requires_email_id():
    conn = _conn()
    out = route_ai_action(
        conn=conn,
        user_message="把这封邮件里的活动加入日程",
        conversation_context=[],
        current_scope="web_shared",
        available_tools=build_tool_registry(),
    )
    assert out["intent"] == "email_to_calendar"
    assert "email_id" in out["missing_fields"]
