from __future__ import annotations

import re
from typing import Any


INTENT_CONFIRM = "confirm"
INTENT_CANCEL = "cancel"
INTENT_CALENDAR_ADD = "calendar_add"
INTENT_CALENDAR_DELETE = "calendar_delete"
INTENT_CALENDAR_QUERY = "calendar_query"
INTENT_MAIL_QUERY = "mail_query"
INTENT_GENERAL = "general"


def route_intent(user_text: str) -> dict[str, Any]:
    s = (user_text or "").strip().lower()
    if not s:
        return {"intent": INTENT_GENERAL, "confidence": 0.0, "candidate_tools": []}

    if s in {"确认", "确认执行", "ok", "yes", "y", "是", "好的", "同意", "true"} or ("确认" in s and len(s) <= 16):
        return {"intent": INTENT_CONFIRM, "confidence": 0.98, "candidate_tools": ["confirm_calendar_changes"]}

    if s in {"取消", "不用了", "不需要", "算了", "no", "n", "cancel", "false"}:
        return {"intent": INTENT_CANCEL, "confidence": 0.98, "candidate_tools": ["confirm_calendar_changes"]}

    if any(
        k in s
        for k in (
            "添加进日程",
            "加入日程",
            "安排进日程",
            "添加到日程",
            "加到日程",
            "加进日程",
            "新建日程",
            "创建日程",
            "记到日程",
            "记一下日程",
            "加入日历",
            "添加到日历",
            "add to calendar",
        )
    ):
        return {"intent": INTENT_CALENDAR_ADD, "confidence": 0.92, "candidate_tools": ["create_calendar_proposal"]}

    # 自然语句添加意图：如“5月7号我要去悉尼大学参加毕业典礼（全天）”
    has_date_expr = bool(re.search(r"([0-9]{1,2})月([0-9]{1,2})[日号]?", s))
    has_time_expr = bool(re.search(r"([0-9]{1,2}|[一二三四五六七八九十两]{1,3})点", s))
    has_all_day_expr = any(k in s for k in ("全天", "整天", "all day"))
    has_action_verb = any(k in s for k in ("我要", "我想", "去", "参加", "开会", "安排", "加入"))
    is_question = any(k in s for k in ("?", "？", "什么", "哪些", "多少", "查看", "列出"))
    if (has_date_expr or has_time_expr or has_all_day_expr) and has_action_verb and (not is_question):
        return {"intent": INTENT_CALENDAR_ADD, "confidence": 0.86, "candidate_tools": ["create_calendar_proposal"]}

    # 对“按你刚才安排，给我今天日程”这类执行语句优先识别为创建/安排，而非查询
    if any(
        k in s
        for k in (
            "按照你的安排",
            "按你的安排",
            "按你安排",
            "照你的安排",
            "按这个安排",
            "照这个安排",
            "就按这个",
        )
    ) and any(k in s for k in ("日程", "日历", "安排")):
        return {"intent": INTENT_CALENDAR_ADD, "confidence": 0.9, "candidate_tools": ["prepare_calendar_changes"]}
    if re.search(r"按.+安排.+(今天|今日).*(日程|日历)", s):
        return {"intent": INTENT_CALENDAR_ADD, "confidence": 0.88, "candidate_tools": ["prepare_calendar_changes"]}

    if any(k in s for k in ("取消", "删除", "删掉", "去掉", "remove", "cancel", "delete")):
        return {"intent": INTENT_CALENDAR_DELETE, "confidence": 0.9, "candidate_tools": ["find_calendar_events", "prepare_calendar_changes"]}

    has_calendar_word = any(k in s for k in ("日程", "行程", "日历", "calendar"))
    has_question_word = any(k in s for k in ("?", "？", "哪些", "什么", "多少", "查看", "看看", "列出"))
    has_today_word = any(k in s for k in ("今天", "今日", "今晚", "明天", "本周"))
    if has_calendar_word and (has_question_word or has_today_word):
        return {"intent": INTENT_CALENDAR_QUERY, "confidence": 0.88, "candidate_tools": ["find_calendar_events"]}

    has_mail_word = any(k in s for k in ("邮件", "邮箱", "mail"))
    if has_mail_word and any(k in s for k in ("?", "？", "多少", "几封", "未读", "已读", "统计", "查看")):
        return {"intent": INTENT_MAIL_QUERY, "confidence": 0.88, "candidate_tools": []}

    return {"intent": INTENT_GENERAL, "confidence": 0.35, "candidate_tools": []}
