import sqlite3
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
from app.fetch import fetch_unread
from app.imap_sync import apply_email_read_state, apply_emails_read_state_bulk

BASE = Path(__file__).resolve().parent.parent


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db(settings.db_path)
    yield


app = FastAPI(title="ReadMailForMe", lifespan=lifespan)


@app.exception_handler(sqlite3.Error)
def sqlite_error_handler(_request: Request, exc: sqlite3.Error):
    """避免返回 HTML 500，前端才能稳定按 JSON 处理。"""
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
        out = apply_email_read_state(conn, email_id, body.read)
    if not out.get("ok"):
        return JSONResponse(status_code=404, content=out)
    return out


@app.put("/api/emails/read-state")
def api_emails_read_state_bulk(body: EmailReadStateBulkBody):
    """批量标记已读/未读（本地批量更新 + IMAP 单次连接按文件夹合并 STORE）。"""
    with get_conn(settings.db_path) as conn:
        return apply_emails_read_state_bulk(conn, body.ids, body.read)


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
        out = run_chat_completion(conn, settings, [m.model_dump() for m in body.messages])
    if not out.get("ok"):
        return JSONResponse(status_code=422, content=out)
    return out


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


@app.get("/", response_class=HTMLResponse)
def index():
    index_path = static_dir / "index.html"
    if index_path.is_file():
        return index_path.read_text(encoding="utf-8")
    return "<p>缺少 static/index.html</p>"
