import sqlite3

from app.db import SCHEMA
from app.services.action_planner_service import (
    cancel_plan_run,
    create_plan_run,
    execute_next_plan_step,
    execute_plan_step,
    get_plan_run,
    retry_plan_step,
    update_plan_step,
)
from app.services.pending_action_service import get_pending_action


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def test_create_plan_run_with_default_steps():
    conn = _conn()
    out = create_plan_run(
        conn,
        scope="web_shared",
        intent="schedule_from_email",
        context={"email_id": 12},
    )
    assert out["ok"] is True
    run = get_plan_run(conn, run_id=out["run_id"])
    assert run["ok"] is True
    assert len(run["steps"]) >= 2


def test_update_plan_step_rolls_up_run_status():
    conn = _conn()
    out = create_plan_run(conn, scope="web_shared", intent="daily_must_do", context={})
    run_id = out["run_id"]
    run = get_plan_run(conn, run_id=run_id)
    for step in run["steps"]:
        ret = update_plan_step(conn, run_id=run_id, step_no=step["step_no"], status="completed")
        assert ret["ok"] is True
    final = get_plan_run(conn, run_id=run_id)
    assert final["run"]["status"] == "completed"


def test_update_plan_step_invalid_status():
    conn = _conn()
    out = create_plan_run(conn, scope="web_shared", intent="daily_must_do", context={})
    ret = update_plan_step(conn, run_id=out["run_id"], step_no=1, status="x")
    assert ret["ok"] is False


def test_execute_plan_step_prepare_calendar_changes_binds_pending():
    conn = _conn()
    out = create_plan_run(
        conn,
        scope="web_shared",
        intent="daily_must_do",
        context={},
        steps=[
            {
                "tool_name": "prepare_calendar_changes",
                "payload": {
                    "operations": [
                        {
                            "op": "create",
                            "title": "去图书馆",
                            "start_iso": "2026-05-01T10:00:00+10:00",
                        }
                    ]
                },
            }
        ],
    )
    run_id = out["run_id"]
    ex = execute_plan_step(conn, run_id=run_id, step_no=1, scope="web_shared")
    assert ex["ok"] is True
    assert ex["step_status"] == "waiting_confirmation"
    pending = get_pending_action(conn, scope="web_shared")
    assert pending is not None
    assert pending["type"] == "confirm_proposals"
    assert len(pending["target_ids"]) == 1


def test_execute_next_and_retry_failed_step():
    conn = _conn()
    out = create_plan_run(
        conn,
        scope="web_shared",
        intent="manual",
        context={},
        steps=[{"tool_name": "unknown_tool", "payload": {}}],
    )
    run_id = out["run_id"]
    ex = execute_next_plan_step(conn, run_id=run_id)
    assert ex["ok"] is True
    assert ex["step_status"] == "failed"
    rt = retry_plan_step(conn, run_id=run_id, step_no=1)
    assert rt["ok"] is True
    assert rt["step_status"] == "failed"


def test_cancel_plan_run_marks_remaining_steps_cancelled():
    conn = _conn()
    out = create_plan_run(
        conn,
        scope="web_shared",
        intent="daily_must_do",
        context={},
        steps=[
            {"tool_name": "list_actions", "payload": {}},
            {"tool_name": "manual_review", "payload": {}},
        ],
    )
    run_id = out["run_id"]
    ret = cancel_plan_run(conn, run_id=run_id)
    assert ret["ok"] is True
    got = get_plan_run(conn, run_id=run_id)
    assert got["run"]["status"] == "cancelled"
