from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from app.tzutil import SYDNEY_TZ


def cn_num_to_int(token: str) -> int | None:
    t = (token or "").strip()
    if not t:
        return None
    if t.isdigit():
        return int(t)
    m = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
    if t == "十":
        return 10
    if t.startswith("十") and len(t) == 2 and t[1] in m:
        return 10 + m[t[1]]
    if t.endswith("十") and len(t) == 2 and t[0] in m:
        return m[t[0]] * 10
    if len(t) == 3 and t[1] == "十" and t[0] in m and t[2] in m:
        return m[t[0]] * 10 + m[t[2]]
    return None


def extract_schedule_from_text(text: str) -> dict[str, Any] | None:
    s = (text or "").strip()
    if not s:
        return None
    all_day_match = re.search(r"([0-9]{1,2})月([0-9]{1,2})[日号]?", s)
    if all_day_match and any(k in s for k in ("全天", "整天", "all day")):
        month = int(all_day_match.group(1))
        day = int(all_day_match.group(2))
        now = datetime.now(SYDNEY_TZ)
        year = now.year
        try:
            date_key = f"{year:04d}-{month:02d}-{day:02d}"
            start_iso = f"{date_key}T09:00:00"
        except ValueError:
            return None
        title = re.sub(r"([0-9]{1,2})月([0-9]{1,2})[日号]?", " ", s)
        title = re.sub(r"(全天|整天|all day|我要|我想|请|帮我|一下|安排进日程|加入日程|添加进日程|日程|日历|参加)", " ", title, flags=re.I)
        title = re.sub(r"[（）()]+", " ", title)
        title = re.sub(r"\s+", " ", title).strip() or "待办事项"
        return {"title": title, "start_iso": start_iso, "all_day": True}
    m = re.search(r"(今天|今日)?\s*(上午|下午|晚上|今晚|早上)?\s*([0-9一二三四五六七八九十两]{1,3})点(?:\s*([0-9]{1,2})分?)?\s*(.*)", s)
    if not m:
        return None
    period = (m.group(2) or "").strip()
    hour_raw = m.group(3) or ""
    minute_raw = m.group(4) or "0"
    tail = (m.group(5) or "").strip()
    hour = cn_num_to_int(hour_raw)
    if hour is None:
        return None
    minute = int(minute_raw) if minute_raw.isdigit() else 0
    if period in ("下午", "晚上", "今晚") and hour < 12:
        hour += 12
    title = tail or s
    title = re.sub(r"(今天|今日|上午|下午|晚上|今晚|早上|加入日程|添加进日程|安排进日程|添加到日程|加到日程)", " ", title)
    title = re.sub(r"([0-9一二三四五六七八九十两]{1,3})点(?:\s*[0-9]{1,2}分?)?", " ", title)
    title = re.sub(r"(我|我要|我想|请|帮我|一下)", " ", title)
    title = re.sub(r"\s+", " ", title).strip() or "待办事项"
    date_key = datetime.now(SYDNEY_TZ).strftime("%Y-%m-%d")
    return {"title": title, "start_iso": f"{date_key}T{hour:02d}:{minute:02d}:00"}


def extract_delete_keyword(text: str) -> str:
    s = (text or "").strip()
    for w in ["今日的", "今天的", "今晚的", "今天", "今晚", "日程", "安排", "事件", "删除", "取消", "删掉", "把", "请", "帮我", "一下"]:
        s = s.replace(w, " ")
    s = re.sub(r"\s+", " ", s).strip()
    return s[:20] if s else ""


def extract_delete_time_bucket(text: str) -> str | None:
    s = (text or "").strip().lower()
    if any(k in s for k in ("上午", "早上", "早晨", "am")):
        return "morning"
    if any(k in s for k in ("下午", "晚上", "今晚", "pm")):
        return "afternoon"
    return None
