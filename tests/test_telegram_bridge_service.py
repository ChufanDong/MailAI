import sqlite3

from app.db import SCHEMA
from app.services.telegram_bridge_service import (
    adapt_telegram_update_to_user_text,
    clear_chat_history,
    clear_shared_web_history,
    load_chat_history,
    load_shared_web_history,
    save_chat_history,
    save_shared_web_history,
)


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def test_history_save_load_and_clear():
    conn = _conn()
    chat_id = 12345
    msgs = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]
    save_chat_history(conn, chat_id, msgs)
    loaded = load_chat_history(conn, chat_id)
    assert loaded == msgs
    clear_chat_history(conn, chat_id)
    assert load_chat_history(conn, chat_id) == []


def test_shared_web_history_save_load_and_clear():
    conn = _conn()
    msgs = [{"role": "user", "content": "u1"}, {"role": "assistant", "content": "a1"}]
    save_shared_web_history(conn, msgs)
    loaded = load_shared_web_history(conn)
    assert loaded == msgs
    clear_shared_web_history(conn)
    assert load_shared_web_history(conn) == []


def test_adapt_text_message():
    text, meta = adapt_telegram_update_to_user_text(
        {"message": {"text": "测试", "chat": {"id": 1}}}
    )
    assert text == "测试"
    assert meta["kind"] == "text"


def test_adapt_photo_message():
    text, meta = adapt_telegram_update_to_user_text(
        {
            "message": {
                "caption": "这是图片",
                "photo": [{"file_id": "small"}, {"file_id": "big"}],
                "chat": {"id": 1},
            }
        }
    )
    assert text is not None
    assert "图片说明: 这是图片" in text
    assert "telegram_photo_file_id: big" in text
    assert meta["kind"] == "photo"


def test_adapt_voice_message():
    text, meta = adapt_telegram_update_to_user_text(
        {"message": {"voice": {"file_id": "v1", "duration": 7}, "chat": {"id": 1}}}
    )
    assert text is not None
    assert "语音消息" in text
    assert "telegram_voice_file_id: v1" in text
    assert meta["kind"] == "voice"
