import asyncio
import json
import logging
import os
import sqlite3
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from typing import Literal

from pydantic import BaseModel, Field
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.ai_worker import (
    KV_KEY_BASE,
    KV_KEY_BRIEF_PROMPT,
    KV_KEY_CHAT_DEEP,
    KV_KEY_CHAT_DEFAULT_BRIEF_LIMIT,
    KV_KEY_CHAT_DEFAULT_MAIL_FILTER,
    KV_KEY_CHAT_SYSTEM,
    KV_KEY_MODEL,
    KV_KEY_PROMPT,
    get_brief_panel_state,
    get_chat_settings,
    process_pending_emails,
    resolve_ai_config,
    run_chat_completion,
    run_email_brief,
    run_summarize_email_id,
)
from app.db import format_ai_context, get_conn, get_email_by_id, init_db, kv_set, list_emails
from app.db import (
    get_agent_alert_by_id,
    list_actions,
    list_read_state_audit,
    update_action_status,
)
from app.fetch import fetch_unread
from app.imap_sync import apply_email_read_state, apply_emails_read_state_bulk
from app.services.action_extraction_service import (
    action_schema,
    extract_actions_from_recent_emails,
    extract_and_save_actions_for_email,
)
from app.services.read_state_service import (
    apply_bulk_read_state_with_audit,
    apply_single_read_state_with_audit,
)
from app.services.workflow_intelligence_service import intelligence_snapshot
from app.services.memory_service import (
    get_preference_snapshot,
    learn_from_feedback,
    list_memory_events,
    set_contact_importance,
    set_user_preference,
)
from app.services.proactive_engine_service import (
    get_alerts,
    mark_alert_status,
    run_proactive_scan,
)
from app.services.action_planner_service import (
    apply_plan_step_confirmation,
    cancel_plan_run,
    create_plan_run,
    execute_next_plan_step,
    execute_plan_step,
    get_plan_run,
    retry_plan_step,
    update_plan_step,
)
from app.services.ai_router_service import route_ai_action, validate_router_actions
from app.services.behavior_service import (
    get_behavior_snapshot,
    infer_preferences_from_observations,
    record_observation,
)
from app.services.calendar_service import (
    add_source,
    approve_proposal,
    generate_proposals_from_actions,
    list_events_for_day,
    list_proposals,
    list_sources,
    reject_proposal,
    sync_source,
    remove_calendar_event,
    set_calendar_event_selected_state,
    set_calendar_events_selected_state_bulk,
    confirm_chat_calendar_change_batch,
    list_proposals,
)
from app.services.pending_action_service import clear_pending_action, get_pending_action
from app.services.pending_action_service import save_pending_action
from app.services.tool_registry_service import build_tool_registry
from app.services.email_calendar_flow_service import run_email_to_calendar_flow
from app.services.telegram_bridge_service import (
    clear_shared_web_history,
    load_shared_web_history,
    save_shared_web_history,
)

BASE = Path(__file__).resolve().parent.parent

_log = logging.getLogger(__name__)


def _debug_log(hypothesis_id: str, location: str, message: str, data: dict, *, run_id: str = "pre-fix") -> None:
    try:
        payload = {
            "sessionId": "bfd048",
            "runId": run_id,
            "hypothesisId": hypothesis_id,
            "location": location,
            "message": message,
            "data": data,
            "timestamp": int(time.time() * 1000),
        }
        with open("debug-bfd048.log", "a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        pass


async def _auto_fetch_mail_loop() -> None:
    """周期性拉取 IMAP 未读入本地库；无 IMAP 配置时循环空转。"""
    interval = max(10, int(settings.auto_fetch_interval_seconds))
    while True:
        try:
            if (
                settings.auto_fetch_enabled
                and settings.imap_host
                and settings.imap_user
            ):
                result = await asyncio.to_thread(fetch_unread)
                if result.get("fetched", 0):
                    _log.info("自动拉信: 新入库 %s 封", result.get("fetched"))
                elif result.get("error"):
                    _log.warning("自动拉信失败: %s", result.get("error"))
        except asyncio.CancelledError:
            raise
        except Exception:
            _log.exception("自动拉信异常")
        await asyncio.sleep(interval)


async def _proactive_scan_loop() -> None:
    """周期性扫描风险提醒，只写入 alerts，不直接执行变更。"""
    interval = max(30, int(settings.proactive_scan_interval_seconds))
    while True:
        try:
            if settings.proactive_scan_enabled:
                with get_conn(settings.db_path) as conn:
                    out = run_proactive_scan(conn, limit_actions=200)
                    if out.get("created_or_updated", 0):
                        _log.info("主动扫描: 更新提醒 %s 条", out.get("created_or_updated"))
        except asyncio.CancelledError:
            raise
        except Exception:
            _log.exception("主动扫描异常")
        await asyncio.sleep(interval)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db(settings.db_path)
    task: asyncio.Task | None = None
    proactive_task: asyncio.Task | None = None
    # region agent log
    _debug_log(
        "H2",
        "app/main.py:lifespan",
        "lifespan_started",
        {
            "pid": os.getpid(),
            "auto_fetch_enabled": bool(settings.auto_fetch_enabled),
            "proactive_scan_enabled": bool(settings.proactive_scan_enabled),
            "db_path": str(settings.db_path),
        },
    )
    # endregion
    if settings.auto_fetch_enabled:
        task = asyncio.create_task(_auto_fetch_mail_loop(), name="auto-fetch-mail")
    if settings.proactive_scan_enabled:
        proactive_task = asyncio.create_task(_proactive_scan_loop(), name="proactive-scan")
    yield
    if task:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    if proactive_task:
        proactive_task.cancel()
        try:
            await proactive_task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="ReadMailForMe", lifespan=lifespan)


@app.exception_handler(sqlite3.Error)
def sqlite_error_handler(_request: Request, exc: sqlite3.Error):
    """避免返回 HTML 500，前端才能稳定按 JSON 处理。"""
    # region agent log
    _debug_log(
        "H1",
        "app/main.py:sqlite_error_handler",
        "sqlite_error_returned",
        {
            "pid": os.getpid(),
            "method": _request.method,
            "path": str(_request.url.path),
            "detail": str(exc),
        },
    )
    # endregion
    return JSONResponse(
        status_code=503,
        content={"error": "数据库错误", "detail": str(exc)},
    )


static_dir = BASE / "static"
if static_dir.is_dir():
    app.mount("/static", StaticFiles(directory=static_dir), name="static")


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.post("/api/fetch")
def api_fetch():
    """业务失败时仍返回 JSON；若属配置/连接/登录等致命错误，使用 HTTP 422，便于与「200 但 ok:false」区分。"""
    body = fetch_unread()
    # fetch_unread 在致命问题时带顶层 error 字段；仅部分邮件解析失败时只有 errors 列表
    if body.get("error"):
        return JSONResponse(status_code=422, content=body)
    return body


@app.get("/api/emails")
def api_emails(limit: int = 100, unread_only: bool = False):
    with get_conn(settings.db_path) as conn:
        return {
            "items": list_emails(conn, limit=min(limit, 500), unread_only=unread_only),
        }


class EmailReadStateBody(BaseModel):
    read: bool


class EmailReadStateBulkBody(BaseModel):
    ids: list[int] = Field(..., min_length=1, max_length=200)
    read: bool


@app.put("/api/emails/{email_id}/read-state")
def api_email_read_state_one(email_id: int, body: EmailReadStateBody):
    """单封：本地 imap_seen + 尽量同步 IMAP \\Seen。"""
    with get_conn(settings.db_path) as conn:
        out = apply_single_read_state_with_audit(
            conn,
            email_id=email_id,
            read=body.read,
            actor="api_user",
            source="dashboard_single",
            apply_single_fn=apply_email_read_state,
        )
    if not out.get("ok"):
        return JSONResponse(status_code=404, content=out)
    with get_conn(settings.db_path) as conn:
        _ = record_observation(
            conn,
            user_id="web_shared",
            event_type="email_mark_read" if body.read else "email_mark_unread",
            target_type="email",
            target_id=str(email_id),
            metadata={"ok": bool(out.get("ok"))},
        )
    return out


@app.put("/api/emails/read-state")
def api_emails_read_state_bulk(body: EmailReadStateBulkBody):
    """批量标记已读/未读（本地批量更新 + IMAP 单次连接按文件夹合并 STORE）。"""
    with get_conn(settings.db_path) as conn:
        out = apply_bulk_read_state_with_audit(
            conn,
            ids=body.ids,
            read=body.read,
            actor="api_user",
            source="dashboard_bulk",
            apply_bulk_fn=apply_emails_read_state_bulk,
        )
        _ = record_observation(
            conn,
            user_id="web_shared",
            event_type="email_mark_read_bulk" if body.read else "email_mark_unread_bulk",
            target_type="email",
            target_id="bulk",
            metadata={"ids": body.ids, "ok": bool(out.get("ok"))},
        )
        return out


@app.get("/api/emails/{email_id}")
def api_email_detail(email_id: int):
    with get_conn(settings.db_path) as conn:
        row = get_email_by_id(conn, email_id)
    if row is None:
        raise HTTPException(status_code=404, detail="邮件不存在")
    return row


class AISettingsBody(BaseModel):
    system_prompt: str | None = None
    brief_system_prompt: str | None = None
    chat_system_prompt: str | None = None
    chat_deep_prompt: str | None = None
    chat_default_brief_limit: int | None = Field(default=None, ge=1, le=30)
    chat_default_mail_filter: Literal["all", "unread", "read"] | None = None
    model: str | None = None
    base_url: str | None = None


class AIRunBody(BaseModel):
    limit: int = Field(default=10, ge=1, le=50)


class AIBriefBody(BaseModel):
    limit: int = Field(default=10, ge=1, le=30)
    max_body_each: int = Field(default=3500, ge=500, le=16000)
    mail_filter: Literal["all", "unread", "read"] = "unread"


class ChatMessageIn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., max_length=48000)


class ChatBody(BaseModel):
    messages: list[ChatMessageIn] = Field(..., min_length=1, max_length=50)


class ChatHistoryBody(BaseModel):
    messages: list[ChatMessageIn] = Field(default_factory=list, max_length=100)


class PendingConfirmBody(BaseModel):
    confirm: bool
    scope: str = "web_shared"
    user_id: str | None = None


class ActionsExtractBody(BaseModel):
    limit: int = Field(default=20, ge=1, le=100)
    unread_only: bool = True


class ActionStatusBody(BaseModel):
    status: Literal["open", "done", "dismissed"]


class CalendarSourceBody(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    url: str = Field(..., min_length=8, max_length=1000)
    source_type: Literal["ics", "google"] | None = None


class CalendarProposalGenerateBody(BaseModel):
    limit: int = Field(default=50, ge=1, le=200)


class CalendarSelectBody(BaseModel):
    selected: bool


class CalendarSelectBulkBody(BaseModel):
    ids: list[int] = Field(..., min_length=1, max_length=500)
    selected: bool


class PreferenceValueBody(BaseModel):
    value: dict | list | str | int | float | bool | None
    source: Literal["explicit_user_feedback", "manual_api", "confirmed_action"] = "explicit_user_feedback"
    actor: str = "api_user"


class ContactProfileBody(BaseModel):
    contact: str = Field(..., min_length=1, max_length=200)
    importance: int = Field(default=5, ge=0, le=10)
    notes: str | None = Field(default=None, max_length=1000)
    tags: list[str] = Field(default_factory=list, max_length=30)
    source: Literal["explicit_user_feedback", "manual_api", "confirmed_action"] = "explicit_user_feedback"
    actor: str = "api_user"


class MemoryLearnBody(BaseModel):
    feedback_type: Literal["confirm", "cancel", "rewrite"]
    key: str = Field(..., min_length=1, max_length=120)
    value: dict | list | str | int | float | bool | None
    source: Literal["explicit_user_feedback", "manual_api", "confirmed_action"] = "confirmed_action"
    actor: str = "system"


class AlertStatusBody(BaseModel):
    status: Literal["open", "acting", "resolved", "dismissed"]


class AlertActBody(BaseModel):
    scope: str = Field(default="web_shared", max_length=120)


class PlanCreateBody(BaseModel):
    intent: str = Field(..., min_length=1, max_length=120)
    scope: str = Field(default="web_shared", max_length=120)
    context: dict = Field(default_factory=dict)
    steps: list[dict] | None = None


class PlanStepStatusBody(BaseModel):
    status: Literal["pending", "running", "waiting_confirmation", "completed", "failed", "cancelled", "skipped"]
    result: dict | None = None


class PlanExecuteBody(BaseModel):
    scope: str | None = Field(default=None, max_length=120)
    user_id: str | None = None


class RouterBody(BaseModel):
    user_message: str = Field(..., min_length=1, max_length=8000)
    conversation_context: list[dict] = Field(default_factory=list, max_length=100)
    scope: str = Field(default="web_shared", max_length=120)
    user_id: str | None = None


class BehaviorObservationBody(BaseModel):
    user_id: str | None = None
    event_type: str = Field(..., min_length=1, max_length=120)
    target_type: str = Field(..., min_length=1, max_length=80)
    target_id: str | None = None
    metadata: dict = Field(default_factory=dict)


class EmailToCalendarBody(BaseModel):
    email_id: int
    scope: str = "web_shared"
    user_id: str | None = None
    fallback_start_iso: str | None = None


@app.get("/api/ai/settings")
def api_ai_settings():
    with get_conn(settings.db_path) as conn:
        conf = resolve_ai_config(conn, settings)
        brief = get_brief_panel_state(conn)
        chat = get_chat_settings(conn)
    return {
        "system_prompt": conf["system_prompt"],
        "model": conf["model"],
        "base_url": conf["base_url"],
        "api_key_configured": bool(settings.ai_api_key and settings.ai_api_key.strip()),
        **brief,
        **chat,
    }


@app.put("/api/ai/settings")
def api_ai_settings_put(body: AISettingsBody):
    with get_conn(settings.db_path) as conn:
        if body.system_prompt is not None:
            kv_set(conn, KV_KEY_PROMPT, body.system_prompt)
        if body.model is not None:
            kv_set(conn, KV_KEY_MODEL, body.model)
        if body.base_url is not None:
            kv_set(conn, KV_KEY_BASE, body.base_url)
        if body.brief_system_prompt is not None:
            kv_set(conn, KV_KEY_BRIEF_PROMPT, body.brief_system_prompt)
        if body.chat_system_prompt is not None:
            kv_set(conn, KV_KEY_CHAT_SYSTEM, body.chat_system_prompt)
        if body.chat_deep_prompt is not None:
            kv_set(conn, KV_KEY_CHAT_DEEP, body.chat_deep_prompt)
        if body.chat_default_brief_limit is not None:
            kv_set(conn, KV_KEY_CHAT_DEFAULT_BRIEF_LIMIT, str(int(body.chat_default_brief_limit)))
        if body.chat_default_mail_filter is not None:
            kv_set(conn, KV_KEY_CHAT_DEFAULT_MAIL_FILTER, body.chat_default_mail_filter)
        conn.commit()
    with get_conn(settings.db_path) as conn:
        conf = resolve_ai_config(conn, settings)
        brief = get_brief_panel_state(conn)
        chat = get_chat_settings(conn)
    return {
        "system_prompt": conf["system_prompt"],
        "model": conf["model"],
        "base_url": conf["base_url"],
        "api_key_configured": bool(settings.ai_api_key and settings.ai_api_key.strip()),
        **brief,
        **chat,
        "saved": True,
    }


@app.post("/api/ai/run")
def api_ai_run(body: AIRunBody = AIRunBody()):
    with get_conn(settings.db_path) as conn:
        return process_pending_emails(conn, settings, limit=body.limit)


@app.post("/api/ai/chat")
def api_ai_chat(body: ChatBody):
    with get_conn(settings.db_path) as conn:
        out = run_chat_completion(conn, settings, [m.model_dump() for m in body.messages], scope="web_shared")
        if out.get("ok") and (not str(out.get("reply") or "").strip()):
            out["reply"] = "我这边这轮没有拿到有效文本回复，你可以再发一次。"
        if out.get("ok") and out.get("reply"):
            # 与 Telegram 共享一份聊天窗口，保证跨端同步
            # region agent log
            _debug_log(
                "H7",
                "app/main.py:api_ai_chat",
                "api_ai_chat_before_save_shared_web_history",
                {"pid": os.getpid(), "messages_count": len(body.messages)},
                run_id="post-fix",
            )
            # endregion
            save_shared_web_history(
                conn,
                [*([m.model_dump() for m in body.messages]), {"role": "assistant", "content": str(out.get("reply"))}],
            )
    if not out.get("ok"):
        return JSONResponse(status_code=422, content=out)
    return out


@app.get("/api/chat/history")
def api_chat_history():
    with get_conn(settings.db_path) as conn:
        return {"ok": True, "items": load_shared_web_history(conn)}


@app.post("/api/chat/history")
def api_chat_history_save(body: ChatHistoryBody):
    with get_conn(settings.db_path) as conn:
        # region agent log
        _debug_log(
            "H7",
            "app/main.py:api_chat_history_save",
            "api_chat_history_save_called",
            {"pid": os.getpid(), "messages_count": len(body.messages)},
            run_id="post-fix",
        )
        # endregion
        save_shared_web_history(conn, [m.model_dump() for m in body.messages])
    return {"ok": True, "saved": True}


@app.delete("/api/chat/history")
def api_chat_history_clear():
    with get_conn(settings.db_path) as conn:
        clear_shared_web_history(conn)
    return {"ok": True, "cleared": True}


@app.get("/api/chat/pending-action")
def api_chat_pending_action():
    with get_conn(settings.db_path) as conn:
        pending = get_pending_action(conn, scope="web_shared")
        if not pending or pending.get("type") != "confirm_proposals":
            return {"ok": True, "pending": None}
        pids = [int(x) for x in (pending.get("target_ids") or pending.get("proposal_ids") or []) if x is not None]
        all_pending = list_proposals(conn, status="pending", limit=300).get("items") or []
        by_id = {int(x.get("id")): x for x in all_pending if x.get("id") is not None}
        items = [by_id[i] for i in pids if i in by_id]
        return {
            "ok": True,
            "pending": {
                "type": "confirm_proposals",
                "title": pending.get("title") or "",
                "target_ids": pids,
                "items": items,
                "expires_at": pending.get("expires_at"),
            },
        }


@app.post("/api/chat/pending-action/confirm")
def api_chat_pending_action_confirm(body: PendingConfirmBody):
    with get_conn(settings.db_path) as conn:
        scope = body.scope or "web_shared"
        pending = get_pending_action(conn, scope=scope)
        if not pending or pending.get("type") != "confirm_proposals":
            return JSONResponse(status_code=404, content={"ok": False, "error": "当前没有待确认操作"})
        pids = [int(x) for x in (pending.get("target_ids") or pending.get("proposal_ids") or []) if x is not None]
        if not pids:
            clear_pending_action(conn, scope=scope)
            return JSONResponse(status_code=404, content={"ok": False, "error": "待确认目标为空"})
        out = confirm_chat_calendar_change_batch(conn, proposal_ids=pids, confirm=body.confirm)
        if pending.get("run_id") and pending.get("step_no"):
            _ = apply_plan_step_confirmation(
                conn,
                run_id=int(pending.get("run_id")),
                scope=scope,
                confirm=body.confirm,
                user_id=body.user_id,
            )
        clear_pending_action(conn, scope=scope)
        record_observation(
            conn,
            user_id=body.user_id,
            event_type="pending_confirmed" if body.confirm else "pending_cancelled",
            target_type="pending_action",
            target_id=str(pending.get("pending_action_id") or ""),
            metadata={"scope": scope, "proposal_count": len(pids), "ok": bool(out.get("ok"))},
        )
        return {"ok": True, "handled": True, "confirm": body.confirm, "result": out}


@app.post("/api/ai/brief")
def api_ai_brief(body: AIBriefBody = AIBriefBody()):
    with get_conn(settings.db_path) as conn:
        out = run_email_brief(
            conn,
            settings,
            limit=body.limit,
            max_body_each=body.max_body_each,
            mail_filter=body.mail_filter,
        )
    if not out.get("ok"):
        return JSONResponse(status_code=422, content=out)
    return out


@app.post("/api/ai/summarize/{email_id}")
def api_ai_summarize_one(email_id: int):
    with get_conn(settings.db_path) as conn:
        out = run_summarize_email_id(conn, email_id, settings)
    if not out.get("ok"):
        return JSONResponse(status_code=422, content=out)
    return out


@app.get("/api/emails/{email_id}/ai-context")
def api_email_ai_context(email_id: int):
    """纯文本：固定键名元数据 + 正文，便于粘贴到 LLM。"""
    with get_conn(settings.db_path) as conn:
        row = get_email_by_id(conn, email_id)
    if row is None:
        raise HTTPException(status_code=404, detail="邮件不存在")
    return Response(
        content=format_ai_context(row),
        media_type="text/plain; charset=utf-8",
    )


@app.get("/api/audit/read-state")
def api_read_state_audit(limit: int = 100):
    with get_conn(settings.db_path) as conn:
        return {"items": list_read_state_audit(conn, limit=limit)}


@app.get("/api/actions/schema")
def api_actions_schema():
    return action_schema()


@app.get("/api/actions")
def api_actions(status: str | None = None, limit: int = 100):
    with get_conn(settings.db_path) as conn:
        return {"items": list_actions(conn, status=status, limit=limit)}


@app.post("/api/actions/extract/{email_id}")
def api_actions_extract_one(email_id: int):
    with get_conn(settings.db_path) as conn:
        out = extract_and_save_actions_for_email(conn, email_id)
    if not out.get("ok"):
        return JSONResponse(status_code=422, content=out)
    return out


@app.post("/api/actions/extract")
def api_actions_extract_batch(body: ActionsExtractBody = ActionsExtractBody()):
    with get_conn(settings.db_path) as conn:
        return extract_actions_from_recent_emails(
            conn, limit=body.limit, unread_only=body.unread_only
        )


@app.put("/api/actions/{action_id}/status")
def api_actions_update_status(action_id: int, body: ActionStatusBody):
    with get_conn(settings.db_path) as conn:
        ok = update_action_status(conn, action_id, body.status)
        conn.commit()
    if not ok:
        return JSONResponse(status_code=404, content={"ok": False, "error": "action not found"})
    return {"ok": True, "id": action_id, "status": body.status}


@app.get("/api/actions/intelligence")
def api_actions_intelligence(limit: int = 100):
    with get_conn(settings.db_path) as conn:
        items = list_actions(conn, limit=limit)
    return intelligence_snapshot(items)


@app.get("/api/agent/memory")
def api_agent_memory():
    with get_conn(settings.db_path) as conn:
        return get_preference_snapshot(conn)


@app.put("/api/agent/memory/preferences/{key}")
def api_agent_memory_set_preference(key: str, body: PreferenceValueBody):
    with get_conn(settings.db_path) as conn:
        out = set_user_preference(
            conn,
            key=key,
            value=body.value,
            source=body.source,
            actor=body.actor,
        )
    if not out.get("ok"):
        return JSONResponse(status_code=422, content=out)
    return out


@app.post("/api/agent/memory/contacts")
def api_agent_memory_set_contact(body: ContactProfileBody):
    with get_conn(settings.db_path) as conn:
        out = set_contact_importance(
            conn,
            contact=body.contact,
            importance=body.importance,
            notes=body.notes,
            tags=body.tags,
            source=body.source,
            actor=body.actor,
        )
    if not out.get("ok"):
        return JSONResponse(status_code=422, content=out)
    return out


@app.post("/api/agent/memory/learn")
def api_agent_memory_learn(body: MemoryLearnBody):
    with get_conn(settings.db_path) as conn:
        out = learn_from_feedback(
            conn,
            feedback_type=body.feedback_type,
            key=body.key,
            value=body.value,
            source=body.source,
            actor=body.actor,
        )
    if not out.get("ok"):
        return JSONResponse(status_code=422, content=out)
    return out


@app.get("/api/agent/memory/events")
def api_agent_memory_events(limit: int = 100):
    with get_conn(settings.db_path) as conn:
        return list_memory_events(conn, limit=limit)


@app.post("/api/agent/behavior/observe")
def api_agent_behavior_observe(body: BehaviorObservationBody):
    with get_conn(settings.db_path) as conn:
        return record_observation(
            conn,
            user_id=body.user_id,
            event_type=body.event_type,
            target_type=body.target_type,
            target_id=body.target_id,
            metadata=body.metadata,
        )


@app.post("/api/agent/behavior/infer")
def api_agent_behavior_infer(user_id: str | None = None, min_confidence: float = 0.75):
    with get_conn(settings.db_path) as conn:
        return infer_preferences_from_observations(conn, user_id=user_id, min_confidence=min_confidence)


@app.get("/api/agent/behavior/snapshot")
def api_agent_behavior_snapshot(user_id: str | None = None, limit: int = 100):
    with get_conn(settings.db_path) as conn:
        return get_behavior_snapshot(conn, user_id=user_id, limit=limit)


@app.get("/api/agent/tools")
def api_agent_tools():
    return {"ok": True, "items": build_tool_registry()}


@app.post("/api/agent/router/route")
def api_agent_router_route(body: RouterBody):
    with get_conn(settings.db_path) as conn:
        available = build_tool_registry()
        out = route_ai_action(
            conn=conn,
            user_message=body.user_message,
            conversation_context=body.conversation_context,
            current_scope=body.scope,
            available_tools=available,
            user_id=body.user_id,
        )
    ok, err = validate_router_actions(out.get("actions") or [])
    if not ok:
        return JSONResponse(status_code=422, content={"ok": False, "error": err, "router_output": out})
    return {"ok": True, **out}


@app.post("/api/agent/email-to-calendar")
def api_agent_email_to_calendar(body: EmailToCalendarBody):
    with get_conn(settings.db_path) as conn:
        out = run_email_to_calendar_flow(
            conn,
            scope=body.scope,
            user_id=body.user_id,
            email_id=body.email_id,
            fallback_start_iso=body.fallback_start_iso,
        )
        _ = record_observation(
            conn,
            user_id=body.user_id,
            event_type="email_to_calendar_flow_started",
            target_type="email",
            target_id=str(body.email_id),
            metadata={"ok": bool(out.get("ok")), "status": out.get("status")},
        )
    if not out.get("ok"):
        return JSONResponse(status_code=422, content=out)
    return out


@app.post("/api/agent/alerts/scan")
def api_agent_alerts_scan(limit_actions: int = 200):
    with get_conn(settings.db_path) as conn:
        return run_proactive_scan(conn, limit_actions=limit_actions)


@app.get("/api/agent/alerts")
def api_agent_alerts(status: str | None = "open", limit: int = 100):
    with get_conn(settings.db_path) as conn:
        return get_alerts(conn, status=status, limit=limit)


@app.put("/api/agent/alerts/{alert_id}/status")
def api_agent_alert_status(alert_id: int, body: AlertStatusBody):
    with get_conn(settings.db_path) as conn:
        out = mark_alert_status(conn, alert_id=alert_id, status=body.status)
    if not out.get("ok"):
        return JSONResponse(status_code=404, content=out)
    return out


@app.post("/api/agent/alerts/{alert_id}/act")
def api_agent_alert_act(alert_id: int, body: AlertActBody):
    with get_conn(settings.db_path) as conn:
        alert = get_agent_alert_by_id(conn, alert_id)
        if not alert:
            return JSONResponse(status_code=404, content={"ok": False, "error": "alert 不存在"})
        save_pending_action(
            conn,
            scope=(body.scope or "web_shared"),
            payload={
                "type": "agent_alert_action",
                "title": alert.get("title") or "主动提醒建议",
                "target_ids": [int(alert_id)],
                "meta": {"alert_type": alert.get("alert_type"), "signature": alert.get("signature")},
            },
            ttl_minutes=30,
        )
        out = mark_alert_status(conn, alert_id=alert_id, status="acting")
    if not out.get("ok"):
        return JSONResponse(status_code=422, content=out)
    return {"ok": True, "pending_bound": True, "alert_id": alert_id}


@app.post("/api/agent/plans")
def api_agent_plans_create(body: PlanCreateBody):
    with get_conn(settings.db_path) as conn:
        out = create_plan_run(
            conn,
            scope=body.scope,
            intent=body.intent,
            context=body.context,
            steps=body.steps,
        )
    if not out.get("ok"):
        return JSONResponse(status_code=422, content=out)
    return out


@app.get("/api/agent/plans/{run_id}")
def api_agent_plans_get(run_id: int):
    with get_conn(settings.db_path) as conn:
        out = get_plan_run(conn, run_id=run_id)
    if not out.get("ok"):
        return JSONResponse(status_code=404, content=out)
    return out


@app.put("/api/agent/plans/{run_id}/steps/{step_no}")
def api_agent_plan_step_update(run_id: int, step_no: int, body: PlanStepStatusBody):
    with get_conn(settings.db_path) as conn:
        out = update_plan_step(
            conn,
            run_id=run_id,
            step_no=step_no,
            status=body.status,
            result=body.result,
        )
    if not out.get("ok"):
        return JSONResponse(status_code=422, content=out)
    return out


@app.post("/api/agent/plans/{run_id}/execute-next")
def api_agent_plan_execute_next(run_id: int, body: PlanExecuteBody = PlanExecuteBody()):
    with get_conn(settings.db_path) as conn:
        out = execute_next_plan_step(conn, run_id=run_id, scope=body.scope)
    if not out.get("ok"):
        return JSONResponse(status_code=422, content=out)
    return out


@app.post("/api/agent/plans/{run_id}/steps/{step_no}/execute")
def api_agent_plan_execute_step(run_id: int, step_no: int, body: PlanExecuteBody = PlanExecuteBody()):
    with get_conn(settings.db_path) as conn:
        out = execute_plan_step(conn, run_id=run_id, step_no=step_no, scope=body.scope)
    if not out.get("ok"):
        return JSONResponse(status_code=422, content=out)
    return out


@app.post("/api/agent/plans/{run_id}/steps/{step_no}/retry")
def api_agent_plan_retry_step(run_id: int, step_no: int, body: PlanExecuteBody = PlanExecuteBody()):
    with get_conn(settings.db_path) as conn:
        out = retry_plan_step(conn, run_id=run_id, step_no=step_no, scope=body.scope)
    if not out.get("ok"):
        return JSONResponse(status_code=422, content=out)
    return out


@app.post("/api/agent/plans/{run_id}/cancel")
def api_agent_plan_cancel(run_id: int):
    with get_conn(settings.db_path) as conn:
        out = cancel_plan_run(conn, run_id=run_id)
    if not out.get("ok"):
        return JSONResponse(status_code=422, content=out)
    return out


@app.get("/api/calendar/sources")
def api_calendar_sources():
    with get_conn(settings.db_path) as conn:
        return list_sources(conn)


@app.post("/api/calendar/sources")
def api_calendar_sources_add(body: CalendarSourceBody):
    with get_conn(settings.db_path) as conn:
        out = add_source(conn, name=body.name, url=body.url, source_type=body.source_type)
    if not out.get("ok"):
        return JSONResponse(status_code=422, content=out)
    return out


@app.post("/api/calendar/sources/{source_id}/sync")
def api_calendar_sources_sync(source_id: int):
    with get_conn(settings.db_path) as conn:
        out = sync_source(conn, source_id)
    if not out.get("ok"):
        return JSONResponse(status_code=422, content=out)
    return out


@app.get("/api/calendar/events")
def api_calendar_events(date: str | None = None):
    with get_conn(settings.db_path) as conn:
        return list_events_for_day(conn, date_key=date)


@app.delete("/api/calendar/events/{event_id}")
def api_calendar_event_delete(event_id: int):
    with get_conn(settings.db_path) as conn:
        out = remove_calendar_event(conn, event_id)
    if not out.get("ok"):
        return JSONResponse(status_code=404, content=out)
    with get_conn(settings.db_path) as conn:
        _ = record_observation(
            conn,
            user_id="web_shared",
            event_type="calendar_delete_event",
            target_type="calendar_event",
            target_id=str(event_id),
            metadata={"ok": True},
        )
    return out


@app.put("/api/calendar/events/{event_id}/selected-state")
def api_calendar_event_selected_state(event_id: int, body: CalendarSelectBody):
    with get_conn(settings.db_path) as conn:
        out = set_calendar_event_selected_state(conn, event_id=event_id, selected=body.selected)
    if not out.get("ok"):
        return JSONResponse(status_code=404, content=out)
    return out


@app.put("/api/calendar/events/selected-state")
def api_calendar_events_selected_state_bulk(body: CalendarSelectBulkBody):
    with get_conn(settings.db_path) as conn:
        return set_calendar_events_selected_state_bulk(conn, ids=body.ids, selected=body.selected)


@app.post("/api/calendar/proposals/from-actions")
def api_calendar_proposals_from_actions(body: CalendarProposalGenerateBody = CalendarProposalGenerateBody()):
    with get_conn(settings.db_path) as conn:
        return generate_proposals_from_actions(conn, limit=body.limit)


@app.get("/api/calendar/proposals")
def api_calendar_proposals(status: str | None = None, limit: int = 200):
    with get_conn(settings.db_path) as conn:
        return list_proposals(conn, status=status, limit=limit)


@app.post("/api/calendar/proposals/{proposal_id}/approve")
def api_calendar_proposals_approve(proposal_id: int):
    with get_conn(settings.db_path) as conn:
        out = approve_proposal(conn, proposal_id)
    if not out.get("ok"):
        return JSONResponse(status_code=422, content=out)
    with get_conn(settings.db_path) as conn:
        _ = record_observation(
            conn,
            user_id="web_shared",
            event_type="calendar_create_event_confirmed",
            target_type="calendar_proposal",
            target_id=str(proposal_id),
            metadata={"ok": True, "event_id": out.get("event_id")},
        )
    return out


@app.post("/api/calendar/proposals/{proposal_id}/reject")
def api_calendar_proposals_reject(proposal_id: int):
    with get_conn(settings.db_path) as conn:
        out = reject_proposal(conn, proposal_id)
    if not out.get("ok"):
        return JSONResponse(status_code=422, content=out)
    with get_conn(settings.db_path) as conn:
        _ = record_observation(
            conn,
            user_id="web_shared",
            event_type="calendar_reject_morning" if "上午" in str(out.get("message") or "") else "calendar_reject_proposal",
            target_type="calendar_proposal",
            target_id=str(proposal_id),
            metadata={"ok": True},
        )
    return out


@app.get("/", response_class=HTMLResponse)
def index():
    index_path = static_dir / "dashboard.html"
    if index_path.is_file():
        return index_path.read_text(encoding="utf-8")
    return "<p>缺少 static/dashboard.html</p>"


@app.get("/mail", response_class=HTMLResponse)
def mail_page():
    index_path = static_dir / "index.html"
    if index_path.is_file():
        return index_path.read_text(encoding="utf-8")
    return "<p>缺少 static/index.html</p>"


@app.get("/calendar", response_class=HTMLResponse)
def calendar_page():
    index_path = static_dir / "calendar.html"
    if index_path.is_file():
        return index_path.read_text(encoding="utf-8")
    return "<p>缺少 static/calendar.html</p>"


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard_page():
    index_path = static_dir / "dashboard.html"
    if index_path.is_file():
        return index_path.read_text(encoding="utf-8")
    return "<p>缺少 static/dashboard.html</p>"
