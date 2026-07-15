from __future__ import annotations

import re
from typing import Any

from app.services.memory_service import get_preference_snapshot
from app.services.parameter_extractor_service import extract_schedule_from_text
from app.services.pending_action_service import get_waiting_pending_action
from app.services.tool_registry_service import build_tool_registry, get_tool_by_name


def _contains_any(text: str, words: tuple[str, ...]) -> bool:
    s = text.lower()
    return any(w in s for w in words)


def _is_confirm_text(text: str) -> bool:
    s = (text or "").strip().lower()
    return s in {"确认", "确认执行", "yes", "ok", "好的", "同意", "是", "y"}


def _is_cancel_text(text: str) -> bool:
    s = (text or "").strip().lower()
    return s in {"取消", "cancel", "no", "n", "不用了", "算了"}


def _filter_available_tools(available_tools: list[dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    source = available_tools if isinstance(available_tools, list) and available_tools else build_tool_registry()
    by_name: dict[str, dict[str, Any]] = {}
    for item in source:
        name = str(item.get("name") or "").strip()
        if name:
            by_name[name] = item
    return by_name


def route_ai_action(
    *,
    conn: Any,
    user_message: str,
    conversation_context: list[dict[str, Any]],
    current_scope: str,
    available_tools: list[dict[str, Any]] | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    text = (user_message or "").strip()
    tools_by_name = _filter_available_tools(available_tools)
    preferences = (get_preference_snapshot(conn) or {}).get("preferences") or {}
    waiting = get_waiting_pending_action(conn, scope=current_scope, user_id=user_id)

    # Rule 1: confirm/cancel should be handled by pending action first.
    if _is_confirm_text(text):
        if waiting:
            return {
                "intent": "pending_confirm",
                "actions": [
                    {
                        "tool": "confirm_calendar_changes",
                        "arguments": {
                            "proposal_ids": ((waiting.get("arguments") or {}).get("target_ids") or []),
                            "confirm": True,
                            "pending_action_id": waiting.get("id"),
                        },
                        "reason": "User explicitly confirmed while a waiting_confirmation action exists.",
                    }
                ],
                "missing_fields": [],
                "needs_confirmation": False,
                "reply_to_user": "收到，我现在执行你刚才待确认的操作。",
            }
        return {
            "intent": "pending_confirm_without_target",
            "actions": [],
            "missing_fields": [],
            "needs_confirmation": False,
            "reply_to_user": "当前没有待确认操作。你可以先发起一次创建、修改或删除请求。",
        }
    if _is_cancel_text(text):
        if waiting:
            return {
                "intent": "pending_cancel",
                "actions": [
                    {
                        "tool": "confirm_calendar_changes",
                        "arguments": {
                            "proposal_ids": ((waiting.get("arguments") or {}).get("target_ids") or []),
                            "confirm": False,
                            "pending_action_id": waiting.get("id"),
                        },
                        "reason": "User explicitly canceled while a waiting_confirmation action exists.",
                    }
                ],
                "missing_fields": [],
                "needs_confirmation": False,
                "reply_to_user": "好的，我将取消这次待确认操作。",
            }
        return {
            "intent": "pending_cancel_without_target",
            "actions": [],
            "missing_fields": [],
            "needs_confirmation": False,
            "reply_to_user": "当前没有待取消操作。",
        }

    # Email summary/query
    if _contains_any(text, ("总结", "简报", "未读邮件", "最近邮件", "summarize")) and _contains_any(text, ("邮件", "mail")):
        tool = "list_unread_emails" if "未读" in text else "summarize_email"
        if tool not in tools_by_name:
            return {"intent": "mail_query", "actions": [], "missing_fields": [], "needs_confirmation": False, "reply_to_user": "当前工具配置缺少邮件查询能力。"}
        args: dict[str, Any] = {"limit": 10} if tool == "list_unread_emails" else {}
        return {
            "intent": "mail_query",
            "actions": [{"tool": tool, "arguments": args, "reason": "User requested email summary/query, low risk direct execution."}],
            "missing_fields": [],
            "needs_confirmation": False,
            "reply_to_user": "我先帮你查询并整理邮件内容。",
        }

    # Email -> calendar scenario
    if "这封邮件" in text and _contains_any(text, ("加入日程", "加入日历", "加进日程", "安排进日程")):
        email_id = None
        m = re.search(r"(?:邮件|email)[^0-9]{0,3}([0-9]{1,8})", text, re.I)
        if m:
            email_id = int(m.group(1))
        missing = [] if email_id is not None else ["email_id"]
        actions = []
        if email_id is not None:
            actions = [
                {"tool": "extract_event_from_email", "arguments": {"email_id": email_id}, "reason": "Need parse event from selected email."},
                {"tool": "check_calendar_conflicts", "arguments": {}, "reason": "Must check conflicts before creating event."},
                {"tool": "prepare_calendar_changes", "arguments": {"operations": []}, "reason": "High risk create path must go through prepare+confirm."},
            ]
        return {
            "intent": "email_to_calendar",
            "actions": actions,
            "missing_fields": missing,
            "needs_confirmation": True if not missing else False,
            "reply_to_user": "我可以把邮件活动加进日程。请先告诉我要处理的邮件 ID。" if missing else "我会先提取活动并检查冲突，然后给你确认提案。",
        }

    # Generic schedule add
    if _contains_any(text, ("加日程", "加入日程", "安排", "日历", "calendar")) and _contains_any(text, ("点", "上午", "下午", "明天", "今天")):
        parsed = extract_schedule_from_text(text)
        if not parsed:
            return {
                "intent": "calendar_add",
                "actions": [],
                "missing_fields": ["time", "title"],
                "needs_confirmation": False,
                "reply_to_user": "我可以帮你安排日程，请补充时间和事项（例如：明天下午三点和 Thomas 开会）。",
            }
        start_iso = str(parsed.get("start_iso") or "")
        if preferences.get("avoid_morning_meetings"):
            m = re.match(r"^([0-9]{4}-[0-9]{2}-[0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})", start_iso)
            if m and int(m.group(2)) < 12:
                start_iso = f"{m.group(1)}T12:{m.group(3)}:{m.group(4)}"
        ops = [{"op": "create", "title": parsed.get("title"), "start_iso": start_iso}]
        return {
            "intent": "calendar_add",
            "actions": [
                {
                    "tool": "prepare_calendar_changes",
                    "arguments": {"operations": ops},
                    "reason": "Calendar create is high risk and must enter pending confirmation.",
                }
            ],
            "missing_fields": [],
            "needs_confirmation": True,
            "reply_to_user": "我会先生成待确认提案，确认后再真正写入日历。",
        }

    # Generic fallback
    return {
        "intent": "general",
        "actions": [],
        "missing_fields": [],
        "needs_confirmation": False,
        "reply_to_user": "我理解你的请求了。若涉及创建、修改、删除或发送，我会先给你确认提案再执行。",
    }


def validate_router_actions(actions: list[dict[str, Any]]) -> tuple[bool, str | None]:
    """确保 Router 输出工具名只能来自统一 registry。"""
    allowed = {x["name"] for x in build_tool_registry()}
    for idx, item in enumerate(actions, 1):
        tool = str(item.get("tool") or "").strip()
        if not tool:
            return False, f"action_{idx}_missing_tool"
        if tool not in allowed:
            return False, f"action_{idx}_unknown_tool:{tool}"
    return True, None

