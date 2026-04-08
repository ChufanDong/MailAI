"""项目内统一使用澳大利亚悉尼时区做展示与落库时间戳（与 AI 时间上下文一致）。"""
from datetime import datetime

from zoneinfo import ZoneInfo

SYDNEY_TZ = ZoneInfo("Australia/Sydney")


def now_sydney_iso() -> str:
    """当前悉尼时刻，ISO 8601 字符串（入库、状态栏等统一使用）。"""
    return datetime.now(SYDNEY_TZ).isoformat(timespec="seconds")
