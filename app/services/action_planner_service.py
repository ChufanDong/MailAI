from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

from app.db import (
    add_action_run_step,
    create_action_run,
    get_calendar_change_proposal,
    get_action_run,
    get_email_by_id,
    list_actions,
    list_action_run_steps,
    update_action_run_status,
    update_action_run_step,
)
from app.services.calendar_service import create_chat_calendar_change_batch, confirm_chat_calendar_change_batch, find_calendar_events
from app.services.pending_action_service import (
    STATE_CANCELLED,
    STATE_CONFIRMED,
    STATE_EXECUTED,
    STATE_FAILED,
    STATE_WAITING,
    clear_pending_action,
    create_pending_action,
    get_pending_action,
    get_waiting_pending_action,
    save_pending_action,
    transition_pending_action,
)
from app.services.tool_registry_service import get_tool_by_name
from app.services.tool_executor_service import execute_confirm_changes, execute_prepare_changes
from app.services.workflow_intelligence_service import intelligence_snapshot

STEP_PENDING = "pending"
STEP_RUNNING = "running"
STEP_WAITING_CONFIRMATION = "waiting_confirmation"
STEP_COMPLETED = "completed"
STEP_FAILED = "failed"
STEP_CANCELLED = "cancelled"
STEP_SKIPPED = "skipped"

RUN_PLANNED = "planned"
RUN_RUNNING = "running"
RUN_WAITING_CONFIRMATION = "waiting_confirmation"
RUN_COMPLETED = "completed"
RUN_FAILED = "failed"
RUN_CANCELLED = "cancelled"


def _default_steps_for_intent(intent: str, context: dict[str, Any]) -> list[dict[str, Any]]:
    it = intent.strip().lower()
    if it == "schedule_from_email":
        return [
            {
                "tool_name": "extract_action_items",
                "payload": {"email_id": context.get("email_id")},
            },
            {
                "tool_name": "prepare_calendar_changes",
                "payload": {"operations": context.get("operations") or []},
            },
            {
                "tool_name": "notify_telegram",
                "payload": {"message": context.get("notify_message") or "已生成待确认日程建议"},
            },
        ]
    if it == "daily_must_do":
        return [
            {"tool_name": "list_actions", "payload": {"status": "open", "limit": 100}},
            {"tool_name": "intelligence_snapshot", "payload": {"include_conflicts": True}},
            {"tool_name": "prepare_calendar_changes", "payload": {"operations": context.get("operations") or []}},
        ]
    return [
        {"tool_name": "intake_context", "payload": context},
        {"tool_name": "manual_review", "payload": {"reason": "unknown_intent", "intent": intent}},
    ]


def create_plan_run(
    conn: Any,
    *,
    scope: str,
    intent: str,
    context: dict[str, Any] | None = None,
    steps: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    ctx = context or {}
    run_steps = steps or _default_steps_for_intent(intent, ctx)
    if not run_steps:
        return {"ok": False, "error": "steps 不能为空"}
    run_id = create_action_run(
        conn,
        scope=scope,
        user_id=str(ctx.get("user_id")) if ctx.get("user_id") is not None else None,
        goal=str(ctx.get("goal") or intent),
        intent=intent,
        status=RUN_PLANNED,
        context_json=json.dumps(ctx, ensure_ascii=False),
    )
    for idx, step in enumerate(run_steps, start=1):
        tool_name = str(step.get("tool_name") or "").strip() or "unknown_step"
        meta = get_tool_by_name(tool_name) or {}
        add_action_run_step(
            conn,
            run_id=run_id,
            step_no=idx,
            tool_name=tool_name,
            payload_json=json.dumps(step.get("payload") or {}, ensure_ascii=False),
            status=STEP_PENDING,
            requires_confirmation=bool(meta.get("needs_confirmation", False)),
        )
    conn.commit()
    return {"ok": True, "run_id": run_id, "steps": len(run_steps)}


def get_plan_run(conn: Any, *, run_id: int) -> dict[str, Any]:
    run = get_action_run(conn, int(run_id))
    if not run:
        return {"ok": False, "error": "run 不存在"}
    return {"ok": True, "run": run, "steps": list_action_run_steps(conn, int(run_id))}


def update_plan_step(
    conn: Any,
    *,
    run_id: int,
    step_no: int,
    status: str,
    result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    allowed = {STEP_PENDING, STEP_RUNNING, STEP_WAITING_CONFIRMATION, STEP_COMPLETED, STEP_FAILED, STEP_CANCELLED, STEP_SKIPPED}
    st = str(status or "").strip().lower()
    if st not in allowed:
        return {"ok": False, "error": f"status 仅支持: {', '.join(sorted(allowed))}"}
    ok = update_action_run_step(
        conn,
        run_id=int(run_id),
        step_no=int(step_no),
        status=st,
        result_json=json.dumps(result, ensure_ascii=False) if result is not None else None,
    )
    if not ok:
        return {"ok": False, "error": "step 不存在"}
    steps = list_action_run_steps(conn, int(run_id))
    run_status = _resolve_run_status_from_steps(steps)
    update_action_run_status(conn, int(run_id), status=run_status)
    conn.commit()
    return {"ok": True, "run_id": int(run_id), "step_no": int(step_no), "status": st, "run_status": run_status}


def _resolve_run_status_from_steps(steps: list[dict[str, Any]]) -> str:
    statuses = {str(s.get("status") or "") for s in steps}
    if not statuses:
        return RUN_PLANNED
    if statuses.issubset({STEP_COMPLETED, STEP_SKIPPED}):
        return RUN_COMPLETED
    if STEP_WAITING_CONFIRMATION in statuses:
        return RUN_WAITING_CONFIRMATION
    if STEP_FAILED in statuses:
        return RUN_FAILED
    if statuses.issubset({STEP_CANCELLED, STEP_SKIPPED}):
        return RUN_CANCELLED
    return RUN_RUNNING


def _execute_step_payload(conn: Any, *, scope: str, tool_name: str, payload: dict[str, Any]) -> dict[str, Any]:
    tn = str(tool_name or "").strip()
    if tn == "list_actions":
        status = payload.get("status")
        limit = int(payload.get("limit") or 100)
        return {"ok": True, "items": list_actions(conn, status=status, limit=limit)}
    if tn == "intelligence_snapshot":
        limit = int(payload.get("limit") or 100)
        items = list_actions(conn, status="open", limit=limit)
        return {"ok": True, "snapshot": intelligence_snapshot(items)}
    if tn == "prepare_calendar_changes":
        operations = payload.get("operations") or []
        out = execute_prepare_changes(
            prepare_fn=create_chat_calendar_change_batch,
            conn=conn,
            operations=operations,
        )
        if out.get("ok"):
            pids = [int(x) for x in (out.get("proposal_ids") or []) if x is not None]
            if pids:
                save_pending_action(
                    conn,
                    scope=scope,
                    payload={
                        "type": "confirm_proposals",
                        "title": "执行计划中的日程变更",
                        "target_ids": pids,
                        "origin_message_id": None,
                    },
                    ttl_minutes=30,
                )
                out["pending_bound"] = True
                out["pending_scope"] = scope
        return out
    if tn == "confirm_calendar_changes":
        pids = [int(x) for x in (payload.get("proposal_ids") or []) if x is not None]
        if not pids:
            pending = get_pending_action(conn, scope=scope)
            pids = [int(x) for x in (pending or {}).get("target_ids") or [] if x is not None]
        confirm = bool(payload.get("confirm", True))
        out = execute_confirm_changes(
            confirm_fn=confirm_chat_calendar_change_batch,
            conn=conn,
            proposal_ids=pids,
            confirm=confirm,
        )
        if out.get("ok"):
            clear_pending_action(conn, scope=scope)
        return out
    if tn == "bind_existing_proposals":
        pids = []
        for x in payload.get("proposal_ids") or []:
            try:
                pid = int(x)
            except (TypeError, ValueError):
                continue
            if get_calendar_change_proposal(conn, pid):
                pids.append(pid)
        pids = list(dict.fromkeys(pids))
        if not pids:
            return {"ok": False, "error": "无可绑定的有效 proposal_ids"}
        save_pending_action(
            conn,
            scope=scope,
            payload={"type": "confirm_proposals", "title": "执行计划中的待确认变更", "target_ids": pids},
            ttl_minutes=30,
        )
        return {"ok": True, "proposal_ids": pids, "pending_bound": True, "pending_scope": scope}
    if tn == "extract_event_from_email":
        email_id = payload.get("email_id")
        try:
            eid = int(email_id)
        except (TypeError, ValueError):
            return {"ok": False, "error": "extract_event_from_email 缺少有效 email_id"}
        row = get_email_by_id(conn, eid)
        if not row:
            return {"ok": False, "error": "email not found"}
        subject = str(row.get("subject") or "邮件事件").strip() or "邮件事件"
        body = str(row.get("body_text") or "")
        m = re.search(r"([0-9]{4}-[0-9]{2}-[0-9]{2})[ T]([0-9]{1,2}):([0-9]{2})", body)
        if m:
            hh = int(m.group(2))
            mm = int(m.group(3))
            start_iso = f"{m.group(1)}T{hh:02d}:{mm:02d}:00"
        else:
            start_iso = payload.get("fallback_start_iso") or ""
        if not start_iso:
            return {"ok": False, "error": "无法从邮件中提取时间，请补充时间"}
        return {"ok": True, "event": {"title": subject, "start_iso": start_iso, "detail": "from_email", "email_id": eid}}
    if tn == "check_calendar_conflicts":
        start_iso = str(payload.get("start_iso") or "")
        end_iso = str(payload.get("end_iso") or "")
        if not start_iso:
            event = payload.get("event")
            if isinstance(event, dict):
                start_iso = str(event.get("start_iso") or "")
        if not start_iso:
            return {"ok": False, "error": "check_calendar_conflicts 缺少 start_iso"}
        date_key = str(start_iso).split("T")[0]
        items = (find_calendar_events(conn, keyword=None, date_key=date_key, limit=300).get("items") or [])
        conflicts = []
        try:
            sdt = datetime.fromisoformat(start_iso.replace("Z", "+00:00"))
        except ValueError:
            return {"ok": False, "error": "start_iso 格式错误"}
        edt = None
        if end_iso:
            try:
                edt = datetime.fromisoformat(end_iso.replace("Z", "+00:00"))
            except ValueError:
                edt = None
        for it in items:
            try:
                i_s = datetime.fromisoformat(str(it.get("start_iso") or "").replace("Z", "+00:00"))
            except ValueError:
                continue
            i_e = None
            if it.get("end_iso"):
                try:
                    i_e = datetime.fromisoformat(str(it.get("end_iso") or "").replace("Z", "+00:00"))
                except ValueError:
                    i_e = None
            left_end = edt or sdt
            right_end = i_e or i_s
            overlap = (sdt <= right_end) and (i_s <= left_end)
            if overlap:
                conflicts.append(
                    {"event_id": it.get("event_id"), "title": it.get("title"), "start_iso": it.get("start_iso"), "end_iso": it.get("end_iso")}
                )
        return {"ok": True, "has_conflict": bool(conflicts), "conflicts": conflicts}
    if tn == "detect_calendar_conflicts":
        date_key = str(payload.get("date_key") or "")
        items = (find_calendar_events(conn, keyword=None, date_key=date_key or None, limit=300).get("items") or [])
        conflicts: list[dict[str, Any]] = []
        for i, a in enumerate(items):
            for b in items[i + 1 :]:
                try:
                    as_ = datetime.fromisoformat(str(a.get("start_iso") or "").replace("Z", "+00:00"))
                    bs_ = datetime.fromisoformat(str(b.get("start_iso") or "").replace("Z", "+00:00"))
                except ValueError:
                    continue
                ae = datetime.fromisoformat(str(a.get("end_iso") or a.get("start_iso")).replace("Z", "+00:00"))
                be = datetime.fromisoformat(str(b.get("end_iso") or b.get("start_iso")).replace("Z", "+00:00"))
                if as_ <= be and bs_ <= ae:
                    conflicts.append({"a": a.get("event_id"), "b": b.get("event_id")})
        return {"ok": True, "conflicts": conflicts}
    if tn == "generate_daily_briefing":
        open_actions = list_actions(conn, status="open", limit=100)
        snapshot = intelligence_snapshot(open_actions)
        return {"ok": True, "briefing": snapshot}
    if tn in {"notify_telegram", "extract_action_items", "intake_context", "manual_review"}:
        return {
            "ok": True,
            "deferred": True,
            "tool_name": tn,
            "note": "当前步骤仅记录，等待外部执行器接入",
            "payload": payload,
        }
    return {"ok": False, "error": f"unsupported_tool_step: {tn}"}


def execute_plan_step(
    conn: Any,
    *,
    run_id: int,
    step_no: int,
    scope: str | None = None,
) -> dict[str, Any]:
    run = get_action_run(conn, int(run_id))
    if not run:
        return {"ok": False, "error": "run 不存在"}
    steps = list_action_run_steps(conn, int(run_id))
    target = next((s for s in steps if int(s.get("step_no") or 0) == int(step_no)), None)
    if not target:
        return {"ok": False, "error": "step 不存在"}
    cur_status = str(target.get("status") or "")
    if cur_status not in {STEP_PENDING, STEP_FAILED}:
        return {"ok": False, "error": f"step 当前状态不允许执行: {cur_status}"}
    update_action_run_step(
        conn,
        run_id=int(run_id),
        step_no=int(step_no),
        status=STEP_RUNNING,
        result_json=None,
    )
    update_action_run_status(conn, int(run_id), status=RUN_RUNNING)
    try:
        payload = json.loads(str(target.get("payload_json") or "{}"))
        if not isinstance(payload, dict):
            payload = {}
    except Exception:
        payload = {}
    step_out = _execute_step_payload(
        conn,
        scope=str(scope or run.get("scope") or "default"),
        tool_name=str(target.get("tool_name") or ""),
        payload=payload,
    )
    tool_name = str(target.get("tool_name") or "")
    meta = get_tool_by_name(tool_name) or {}
    needs_confirmation = bool(meta.get("needs_confirmation", False))
    final_status = STEP_COMPLETED if step_out.get("ok") else STEP_FAILED
    linked_pending_id = None
    if step_out.get("ok") and needs_confirmation:
        pending_args = {
            "run_id": int(run_id),
            "step_no": int(step_no),
            "tool_name": tool_name,
            "scope": str(scope or run.get("scope") or "default"),
            "target_ids": [int(x) for x in (step_out.get("proposal_ids") or []) if x is not None],
            "type": "confirm_proposals",
        }
        created = create_pending_action(
            conn,
            scope=str(scope or run.get("scope") or "default"),
            action_type="plan_step_confirmation",
            tool_name=tool_name,
            arguments=pending_args,
            user_id=run.get("user_id"),
            ttl_minutes=30,
            actor="planner",
        )
        if created.get("ok"):
            linked_pending_id = int(created.get("pending_action_id") or 0) or None
            final_status = STEP_WAITING_CONFIRMATION
    update_action_run_step(
        conn,
        run_id=int(run_id),
        step_no=int(step_no),
        status=final_status,
        error=str(step_out.get("error") or "") if not step_out.get("ok") else None,
        pending_action_id=linked_pending_id,
        result_json=json.dumps(step_out, ensure_ascii=False),
    )
    all_steps = list_action_run_steps(conn, int(run_id))
    run_status = _resolve_run_status_from_steps(all_steps)
    update_action_run_status(conn, int(run_id), status=run_status)
    conn.commit()
    return {"ok": True, "run_id": int(run_id), "step_no": int(step_no), "step_status": final_status, "run_status": run_status, "result": step_out}


def execute_next_plan_step(conn: Any, *, run_id: int, scope: str | None = None) -> dict[str, Any]:
    run = get_action_run(conn, int(run_id))
    if not run:
        return {"ok": False, "error": "run 不存在"}
    steps = list_action_run_steps(conn, int(run_id))
    pending = [s for s in steps if str(s.get("status") or "") == STEP_PENDING]
    if not pending:
        return {"ok": False, "error": "没有可执行的 pending step"}
    step = sorted(pending, key=lambda x: int(x.get("step_no") or 0))[0]
    return execute_plan_step(conn, run_id=int(run_id), step_no=int(step.get("step_no") or 0), scope=scope)


def retry_plan_step(conn: Any, *, run_id: int, step_no: int, scope: str | None = None) -> dict[str, Any]:
    steps = list_action_run_steps(conn, int(run_id))
    target = next((s for s in steps if int(s.get("step_no") or 0) == int(step_no)), None)
    if not target:
        return {"ok": False, "error": "step 不存在"}
    if str(target.get("status") or "") != STEP_FAILED:
        return {"ok": False, "error": "仅 failed step 可重试"}
    update_action_run_step(
        conn,
        run_id=int(run_id),
        step_no=int(step_no),
        status=STEP_PENDING,
        bump_retry=True,
        result_json=json.dumps({"retry": True}, ensure_ascii=False),
    )
    conn.commit()
    return execute_plan_step(conn, run_id=int(run_id), step_no=int(step_no), scope=scope)


def apply_plan_step_confirmation(
    conn: Any,
    *,
    run_id: int,
    scope: str,
    confirm: bool,
    user_id: str | None = None,
) -> dict[str, Any]:
    waiting = get_waiting_pending_action(conn, scope=scope, user_id=user_id)
    if not waiting:
        return {"ok": False, "error": "当前 scope 无 waiting_confirmation pending action"}
    args = waiting.get("arguments") or {}
    if int(args.get("run_id") or 0) != int(run_id):
        return {"ok": False, "error": "pending action 不属于该 plan run"}
    step_no = int(args.get("step_no") or 0)
    if step_no <= 0:
        return {"ok": False, "error": "pending action 缺少 step_no"}
    pids = [int(x) for x in (args.get("target_ids") or []) if x is not None]
    if confirm:
        transition_pending_action(
            conn,
            pending_action_id=int(waiting["id"]),
            to_state=STATE_CONFIRMED,
            actor="api_user",
            note="user confirmed",
        )
        out = execute_confirm_changes(
            confirm_fn=confirm_chat_calendar_change_batch,
            conn=conn,
            proposal_ids=pids,
            confirm=True,
        )
        ok = bool(out.get("ok"))
        transition_pending_action(
            conn,
            pending_action_id=int(waiting["id"]),
            to_state=STATE_EXECUTED if ok else STATE_FAILED,
            actor="system",
            note="confirm executed" if ok else str(out.get("error") or "confirm failed"),
        )
        update_action_run_step(
            conn,
            run_id=int(run_id),
            step_no=step_no,
            status=STEP_COMPLETED if ok else STEP_FAILED,
            error=None if ok else str(out.get("error") or "confirm failed"),
            result_json=json.dumps(out, ensure_ascii=False),
        )
        if ok:
            clear_pending_action(conn, scope=scope)
    else:
        transition_pending_action(
            conn,
            pending_action_id=int(waiting["id"]),
            to_state=STATE_CANCELLED,
            actor="api_user",
            note="user cancelled",
        )
        out = execute_confirm_changes(
            confirm_fn=confirm_chat_calendar_change_batch,
            conn=conn,
            proposal_ids=pids,
            confirm=False,
        )
        update_action_run_step(
            conn,
            run_id=int(run_id),
            step_no=step_no,
            status=STEP_CANCELLED,
            error=None,
            result_json=json.dumps(out, ensure_ascii=False),
        )
        clear_pending_action(conn, scope=scope)
    run_steps = list_action_run_steps(conn, int(run_id))
    run_status = _resolve_run_status_from_steps(run_steps)
    update_action_run_status(conn, int(run_id), status=run_status)
    conn.commit()
    return {"ok": True, "run_id": int(run_id), "step_no": step_no, "run_status": run_status, "confirm": bool(confirm)}


def cancel_plan_run(conn: Any, *, run_id: int) -> dict[str, Any]:
    steps = list_action_run_steps(conn, int(run_id))
    if not steps:
        return {"ok": False, "error": "run 或 steps 不存在"}
    changed = 0
    for s in steps:
        st = str(s.get("status") or "")
        if st in {STEP_COMPLETED, STEP_CANCELLED, STEP_SKIPPED}:
            continue
        if update_action_run_step(conn, run_id=int(run_id), step_no=int(s.get("step_no") or 0), status=STEP_CANCELLED):
            changed += 1
    update_action_run_status(conn, int(run_id), status=RUN_CANCELLED)
    conn.commit()
    return {"ok": True, "run_id": int(run_id), "cancelled_steps": changed}
