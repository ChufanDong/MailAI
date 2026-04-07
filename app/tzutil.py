"""项目内统一使用澳大利亚悉尼时区做展示与落库时间戳（与 AI 时间上下文一致）。"""
from zoneinfo import ZoneInfo

SYDNEY_TZ = ZoneInfo("Australia/Sydney")
