from __future__ import annotations

import json
from typing import Any

from app.services.action_planner_service import create_plan_run, execute_next_plan_step, get_plan_run


def build_email_to_calendar_steps(*, email_id: int, fallback_start_iso: str | None = None) -> list[dict[str, Any]]:
    return [
        {
            "tool_name": "extract_event_from_email",
            "payload": {"email_id": int(email_id), "fallback_start_iso": fallback_start_iso},
        },
        {
            "tool_name": "check_calendar_conflicts",
            "payload": {},
        },
        {
            "tool_name": "prepare_calendar_changes",
            "payload": {"operations": []},
        },
    ]


def run_email_to_calendar_flow(
    conn: Any,
    *,
    scope: str,
    user_id: str | None,
    email_id: int,
    fallback_start_iso: str | None = None,
) -> dict[str, Any]:
    run = create_plan_run(
        conn,
        scope=scope,
        intent="email_to_calendar",
        context={"user_id": user_id, "goal": "email_to_calendar", "email_id": int(email_id)},
        steps=build_email_to_calendar_steps(email_id=int(email_id), fallback_start_iso=fallback_start_iso),
    )
    if not run.get("ok"):
        return run
    run_id = int(run["run_id"])
    # Step1: extract_event_from_email
    s1 = execute_next_plan_step(conn, run_id=run_id, scope=scope)
    if not s1.get("ok"):
        return {"ok": False, "run_id": run_id, "stage": "extract_event_from_email", "error": s1.get("error")}
    event = (s1.get("result") or {}).get("event") if isinstance(s1.get("result"), dict) else None
    if not isinstance(event, dict):
        return {"ok": False, "run_id": run_id, "stage": "extract_event_from_email", "error": "未提取到有效事件"}

    # Replace step2/step3 payload based on extracted event
    conn.execute(
        """
        UPDATE action_run_steps
        SET payload_json = ?
        WHERE run_id = ? AND step_no = 2
        """,
        (json.dumps({"start_iso": event.get("start_iso"), "end_iso": event.get("end_iso"), "event": event}, ensure_ascii=False), run_id),
    )
    conn.execute(
        """
        UPDATE action_run_steps
        SET payload_json = ?
        WHERE run_id = ? AND step_no = 3
        """,
        (json.dumps({"operations": [{"op": "create", "title": event.get("title"), "start_iso": event.get("start_iso"), "detail": event.get("detail")}]}, ensure_ascii=False), run_id),
    )
    conn.commit()

    # Step2: conflict check
    s2 = execute_next_plan_step(conn, run_id=run_id, scope=scope)
    if not s2.get("ok"):
        return {"ok": False, "run_id": run_id, "stage": "check_calendar_conflicts", "error": s2.get("error")}
    cresult = s2.get("result") or {}
    if bool(cresult.get("has_conflict")):
        return {
            "ok": True,
            "run_id": run_id,
            "status": "conflict_detected",
            "conflicts": cresult.get("conflicts") or [],
            "proposal_created": False,
            "message": "检测到冲突，已停止自动创建。请确认是否改时间后继续。",
        }

    # Step3: prepare change -> waiting confirmation
    s3 = execute_next_plan_step(conn, run_id=run_id, scope=scope)
    out = get_plan_run(conn, run_id=run_id)
    return {
        "ok": bool(s3.get("ok")),
        "run_id": run_id,
        "status": (out.get("run") or {}).get("status"),
        "step_result": s3,
        "plan": out,
        "message": "已生成待确认提案，确认后将写入日历。",
    }

