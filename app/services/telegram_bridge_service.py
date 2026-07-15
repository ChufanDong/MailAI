from __future__ import annotations

import json
import os
import sqlite3
import time
from typing import Any

from app.db import kv_get, kv_set

KV_PREFIX = "telegram_chat_history"
KV_SHARED_WEB = "chat_history_shared_web_v1"
MAX_HISTORY_MESSAGES = 40


def _debug_log(hypothesis_id: str, location: str, message: str, data: dict[str, Any], *, run_id: str = "pre-fix") -> None:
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


def _history_key(chat_id: int | str) -> str:
    return f"{KV_PREFIX}:{chat_id}"


def load_chat_history(conn: Any, chat_id: int | str) -> list[dict[str, str]]:
    raw = kv_get(conn, _history_key(chat_id))
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    out: list[dict[str, str]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = item.get("content")
        if role in ("user", "assistant") and isinstance(content, str) and content.strip():
            out.append({"role": role, "content": content.strip()})
    return out[-MAX_HISTORY_MESSAGES:]


def save_chat_history(conn: Any, chat_id: int | str, messages: list[dict[str, str]]) -> None:
    trimmed = messages[-MAX_HISTORY_MESSAGES:]
    payload = json.dumps(trimmed, ensure_ascii=False)
    last_exc: Exception | None = None
    for attempt in range(1, 4):
        try:
            kv_set(conn, _history_key(chat_id), payload)
            conn.commit()
            last_exc = None
            break
        except sqlite3.OperationalError as exc:
            if "database is locked" not in str(exc).lower():
                raise
            last_exc = exc
            try:
                conn.rollback()
            except Exception:
                pass
            # region agent log
            _debug_log(
                "H1",
                "app/services/telegram_bridge_service.py:save_chat_history",
                "save_chat_history_retry_locked",
                {"pid": os.getpid(), "attempt": attempt},
                run_id="post-fix",
            )
            # endregion
    if last_exc is not None:
        raise last_exc


def clear_chat_history(conn: Any, chat_id: int | str) -> None:
    kv_set(conn, _history_key(chat_id), "[]")
    conn.commit()


def load_shared_web_history(conn: Any) -> list[dict[str, str]]:
    raw = kv_get(conn, KV_SHARED_WEB) or "[]"
    try:
        arr = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(arr, list):
        return []
    out: list[dict[str, str]] = []
    for item in arr:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = item.get("content")
        if role in ("user", "assistant") and isinstance(content, str) and content.strip():
            out.append({"role": role, "content": content.strip()})
    return out[-MAX_HISTORY_MESSAGES:]


def save_shared_web_history(conn: Any, messages: list[dict[str, str]]) -> None:
    trimmed = messages[-MAX_HISTORY_MESSAGES:]
    payload = json.dumps(trimmed, ensure_ascii=False)
    last_exc: Exception | None = None
    for attempt in range(1, 4):
        try:
            kv_set(conn, KV_SHARED_WEB, payload)
            conn.commit()
            last_exc = None
            if attempt > 1:
                # region agent log
                _debug_log(
                    "H1",
                    "app/services/telegram_bridge_service.py:save_shared_web_history",
                    "save_shared_web_history_retry_succeeded",
                    {"pid": os.getpid(), "attempt": attempt},
                    run_id="post-fix",
                )
                # endregion
            break
        except sqlite3.OperationalError as exc:
            if "database is locked" not in str(exc).lower():
                raise
            last_exc = exc
            try:
                conn.rollback()
            except Exception:
                pass
            # region agent log
            _debug_log(
                "H1",
                "app/services/telegram_bridge_service.py:save_shared_web_history",
                "save_shared_web_history_retry_locked",
                {"pid": os.getpid(), "attempt": attempt},
                run_id="post-fix",
            )
            # endregion
    if last_exc is not None:
        raise last_exc


def clear_shared_web_history(conn: Any) -> None:
    kv_set(conn, KV_SHARED_WEB, "[]")
    conn.commit()


def adapt_telegram_update_to_user_text(update: dict[str, Any]) -> tuple[str | None, dict[str, Any]]:
    """
    将 Telegram update 统一适配为 AI 可消费文本。
    - text: 原文
    - photo: 传递 file_id + caption
    - voice: 传递 file_id + 时长（当前不做自动转写）
    """
    msg = update.get("message") or update.get("edited_message") or {}
    if not isinstance(msg, dict):
        return None, {"kind": "unknown"}

    text = (msg.get("text") or "").strip()
    if text:
        return text, {"kind": "text"}

    if isinstance(msg.get("photo"), list) and msg["photo"]:
        best = msg["photo"][-1] if isinstance(msg["photo"][-1], dict) else {}
        file_id = str(best.get("file_id") or "").strip()
        caption = str(msg.get("caption") or "").strip()
        payload = "用户发送了一张图片。"
        if caption:
            payload += f"\n图片说明: {caption}"
        if file_id:
            payload += f"\ntelegram_photo_file_id: {file_id}"
        return payload, {"kind": "photo", "file_id": file_id, "caption": caption}

    voice = msg.get("voice")
    if isinstance(voice, dict):
        file_id = str(voice.get("file_id") or "").strip()
        duration = int(voice.get("duration") or 0)
        payload = (
            "用户发送了一条语音消息。当前桥接层未启用自动语音转写，"
            "请先请用户补充文字内容后再执行具体动作。"
        )
        if file_id:
            payload += f"\ntelegram_voice_file_id: {file_id}"
        if duration > 0:
            payload += f"\nvoice_duration_sec: {duration}"
        return payload, {"kind": "voice", "file_id": file_id, "duration": duration}

    return None, {"kind": "unsupported"}
