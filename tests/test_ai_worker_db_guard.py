import sqlite3

from app.ai_worker import (
    _apply_preference_to_ops,
    _apply_preference_to_start_iso,
    _db_answer_calendar_info,
    _db_answer_mail_info,
    _delete_time_bucket,
    _filter_events_by_time_bucket,
    _filter_events_by_keyword,
    _extract_schedule_from_text,
    _find_recent_schedule_payload,
    _is_calendar_info_query,
    _is_mail_info_query,
    _looks_like_schedule_statement,
    _extract_batch_from_assistant_table,
    _extract_relative_anchor,
    _handle_calendar_fast_path,
)
from app.db import SCHEMA, add_calendar_event


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def test_db_answer_calendar_info_today():
    conn = _conn()
    add_calendar_event(
        conn,
        source_id=None,
        proposal_id=None,
        external_uid="x1",
        title="测试日程",
        detail="d",
        start_iso="2026-04-28T10:00:00+10:00",
        end_iso=None,
        timezone="Australia/Sydney",
        date_key="2026-04-28",
    )
    conn.commit()
    out = _db_answer_calendar_info(conn, "今天有什么日程？")
    assert out is not None
    assert "我帮你查" in out


def test_db_answer_mail_info_counts():
    conn = _conn()
    conn.execute(
        """
        INSERT INTO emails(folder, uid, subject, from_addr, date_iso, body_text, imap_seen, archived, fetched_at)
        VALUES ('INBOX', 'u1', 's1', 'a@b.c', '2026-04-28T09:00:00+10:00', 'b', 0, 0, '2026-04-28T09:00:00+10:00')
        """
    )
    conn.execute(
        """
        INSERT INTO emails(folder, uid, subject, from_addr, date_iso, body_text, imap_seen, archived, fetched_at)
        VALUES ('INBOX', 'u2', 's2', 'a@b.c', '2026-04-28T09:05:00+10:00', 'b', 1, 0, '2026-04-28T09:05:00+10:00')
        """
    )
    conn.commit()
    out = _db_answer_mail_info(conn, "邮箱现在有多少未读邮件？")
    assert out is not None
    assert "未读邮件 1 封" in out


def test_delete_intent_not_calendar_info_query():
    assert _is_calendar_info_query("删除今天上午的日程") is False


def test_filter_events_by_morning_bucket():
    items = [
        {"event_id": 1, "start_iso": "2026-04-28T10:00:00+10:00"},
        {"event_id": 2, "start_iso": "2026-04-28T16:00:00+10:00"},
    ]
    assert _delete_time_bucket("删除今天上午的日程") == "morning"
    out = _filter_events_by_time_bucket(items, "morning")
    assert [x["event_id"] for x in out] == [1]


def test_filter_events_by_keyword_relaxed():
    items = [
        {"event_id": 1, "title": "去楼下超市", "detail": ""},
        {"event_id": 2, "title": "期末答疑会", "detail": ""},
    ]
    out = _filter_events_by_keyword(items, "去超市的那个")
    assert [x["event_id"] for x in out] == [1]


def test_filter_events_by_keyword_all_keeps_items():
    items = [
        {"event_id": 1, "title": "去楼下超市", "detail": ""},
        {"event_id": 2, "title": "期末答疑会", "detail": ""},
    ]
    out = _filter_events_by_keyword(items, "上午的所有")
    assert [x["event_id"] for x in out] == [1, 2]


def test_extract_schedule_from_text_cn_time():
    out = _extract_schedule_from_text("今天上午十点去超市")
    assert out is not None
    assert "超市" in out["title"]
    assert out["start_iso"].endswith("10:00:00")


def test_extract_schedule_from_text_messy_order_with_add_intent():
    out = _extract_schedule_from_text("今天上我我要去超市 十点 加入日程")
    assert out is not None
    assert out["title"].strip() != ""
    assert out["start_iso"].endswith("10:00:00")


def test_find_recent_schedule_payload_skips_confirm_and_add():
    msgs = [
        {"role": "user", "content": "今天上午十点去超市"},
        {"role": "assistant", "content": "好的"},
        {"role": "user", "content": "添加进日程"},
        {"role": "user", "content": "确认"},
    ]
    out = _find_recent_schedule_payload(msgs)
    assert out is not None
    assert out["start_iso"].endswith("10:00:00")


def test_looks_like_schedule_statement_true_for_natural_sentence():
    assert _looks_like_schedule_statement("今天上午十点去超市") is True


def test_looks_like_schedule_statement_false_for_question():
    assert _looks_like_schedule_statement("今天上午十点有什么日程？") is False


def test_mail_info_query_false_for_recent_mail_preview_phrase():
    assert _is_mail_info_query("帮我看看最近的几封邮件") is False


def test_mail_info_query_false_for_unread_summary_phrase():
    assert _is_mail_info_query("总结未读邮件") is False


def test_extract_batch_from_assistant_table():
    msgs = [
        {
            "role": "assistant",
            "content": "已生成待确认提案：\n| # | 事项 | 时间 |\n|---|---|---|\n| 1 | 去看车 | 今天 10:00 - 11:00 |\n| 2 | 去图书馆 | 今天 13:00 - 14:00 |",
        }
    ]
    ops = _extract_batch_from_assistant_table(msgs)
    assert len(ops) == 2
    assert ops[0]["title"] == "去看车"


def test_extract_relative_anchor_before():
    rel, kw = _extract_relative_anchor("删除今天咨询会之前的日程")
    assert rel == "before"
    assert kw is not None


def test_handle_calendar_add_from_recent_assistant_plan_table():
    conn = _conn()
    msgs = [
        {
            "role": "assistant",
            "content": "已生成待确认提案：\n| # | 事项 | 时间 |\n|---|---|---|\n| 1 | 洗车 | 今天 09:00 - 10:00 |\n| 2 | 健身 | 今天 10:30 - 12:00 |\n| 3 | 购物 | 今天 12:30 - 14:00 |",
        },
        {"role": "user", "content": "按照你的安排给我今天的日程"},
    ]
    out = _handle_calendar_fast_path(conn, msgs, "按照你的安排给我今天的日程", scope="web_shared")
    assert out is not None
    assert "待确认日程" in out or "确认按钮" in out or "待确认提案" in out


def test_apply_preference_to_start_iso_avoid_morning():
    new_iso, changed = _apply_preference_to_start_iso(
        "2026-05-01T10:00:00+10:00",
        {"avoid_morning_meetings": True},
    )
    assert changed is True
    assert "T12:00:00+10:00" in new_iso


def test_apply_preference_to_ops_only_create_adjusted():
    ops = [
        {"op": "create", "title": "A", "start_iso": "2026-05-01T09:30:00"},
        {"op": "delete", "event_id": 1},
    ]
    out, n = _apply_preference_to_ops(ops, {"avoid_morning_meetings": True})
    assert n == 1
    assert out[0]["start_iso"].startswith("2026-05-01T12:30:00")


def test_handle_calendar_add_applies_memory_preference_after_history_cleared():
    conn = _conn()
    conn.execute(
        """
        INSERT INTO user_preferences(key, value, value_type, source, updated_at)
        VALUES ('avoid_morning_meetings', 'true', 'json', 'explicit_user_feedback', '2026-01-01')
        """
    )
    conn.commit()
    msgs = [{"role": "user", "content": "今天上午十点去超市，加入日程"}]
    out = _handle_calendar_fast_path(conn, msgs, "今天上午十点去超市，加入日程", scope="web_shared")
    assert out is not None
    assert "12:00:00" in out
