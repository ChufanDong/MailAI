from __future__ import annotations

import json
import time
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app.ai_worker import run_chat_completion
from app.config import settings
from app.db import get_conn, init_db
from app.services.telegram_bridge_service import (
    adapt_telegram_update_to_user_text,
    clear_chat_history,
    load_chat_history,
    save_chat_history,
)


def _api(token: str, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    qs = urlencode(params or {})
    url = f"https://api.telegram.org/bot{token}/{method}"
    if qs:
        url = f"{url}?{qs}"
    req = Request(url, headers={"User-Agent": "ReadMailForMe-TelegramBridge/1.0"})
    with urlopen(req, timeout=70) as r:
        body = r.read().decode("utf-8", errors="replace")
    return json.loads(body)


def _send_message(token: str, chat_id: int | str, text: str) -> None:
    _api(
        token,
        "sendMessage",
        {
            "chat_id": str(chat_id),
            "text": text[:3900],
        },
    )


def _extract_chat_id(update: dict[str, Any]) -> int | None:
    msg = update.get("message") or update.get("edited_message") or {}
    if not isinstance(msg, dict):
        return None
    chat = msg.get("chat") or {}
    if not isinstance(chat, dict):
        return None
    cid = chat.get("id")
    try:
        return int(cid)
    except (TypeError, ValueError):
        return None


def _handle_command(token: str, chat_id: int, text: str) -> bool:
    cmd = text.strip().lower()
    if cmd in ("/start", "/help"):
        _send_message(
            token,
            chat_id,
            "已连接 ReadMailForMe。\n"
            "可直接聊天；/clear 可清空当前 Telegram 会话上下文。\n"
            "说明：图片和语音会先经桥接层转成文本描述再交给 AI。",
        )
        return True
    if cmd == "/clear":
        with get_conn(settings.db_path) as conn:
            clear_chat_history(conn, chat_id)
        _send_message(token, chat_id, "已清空当前 Telegram 会话记录。")
        return True
    return False


def _handle_update(token: str, update: dict[str, Any]) -> None:
    chat_id = _extract_chat_id(update)
    if chat_id is None:
        return

    user_text, meta = adapt_telegram_update_to_user_text(update)
    if not user_text:
        _send_message(token, chat_id, "暂不支持该消息类型，请先发送文字、图片或语音。")
        return

    if meta.get("kind") == "text" and _handle_command(token, chat_id, user_text):
        return

    with get_conn(settings.db_path) as conn:
        history = load_chat_history(conn, chat_id)
        messages = [*history, {"role": "user", "content": user_text}]
        out = run_chat_completion(conn, settings, messages, scope=f"telegram:{chat_id}")
        if not out.get("ok"):
            reply = f"处理失败：{out.get('error') or 'unknown error'}"
        else:
            reply = str(out.get("reply") or "").strip() or "我这边没有生成有效回复。"
        messages.append({"role": "assistant", "content": reply})
        save_chat_history(conn, chat_id, messages)

    _send_message(token, chat_id, reply)


def run_polling(token: str) -> None:
    offset = 0
    while True:
        try:
            resp = _api(
                token,
                "getUpdates",
                {"timeout": 50, "offset": offset, "allowed_updates": json.dumps(["message", "edited_message"])},
            )
            if not resp.get("ok"):
                time.sleep(2)
                continue
            items = resp.get("result") or []
            for upd in items:
                if not isinstance(upd, dict):
                    continue
                uid = upd.get("update_id")
                if isinstance(uid, int):
                    offset = max(offset, uid + 1)
                _handle_update(token, upd)
        except Exception:
            time.sleep(2)


def main() -> None:
    init_db(settings.db_path)
    token = (getattr(settings, "telegram_bot_token", "") or "").strip()
    if not token:
        raise RuntimeError("缺少 TELEGRAM_BOT_TOKEN，请先写入 .env")
    print("Telegram polling bridge started.")
    run_polling(token)


if __name__ == "__main__":
    main()
