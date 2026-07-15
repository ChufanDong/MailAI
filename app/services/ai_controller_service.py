from __future__ import annotations

import json
from typing import Any

from app.services.tool_registry_service import build_tool_registry


MUTATION_FUNCTIONS = {
    "mark_email_read",
    "archive_email",
    "delete_email",
    "set_user_preference",
    "create_calendar_event",
    "update_calendar_event",
    "delete_calendar_event",
    "prepare_calendar_changes",
    "confirm_calendar_changes",
}


def build_function_registry() -> list[dict[str, Any]]:
    """V1 控制器函数注册表（从统一 Tool Registry 派生）。"""
    out: list[dict[str, Any]] = []
    for t in build_tool_registry():
        out.append(
            {
                "name": t["name"],
                "description": t["description"],
                "when_to_use": f"适用于 {t['domain']} 域请求",
                "when_not_to_use": "当缺少必填参数或用户意图不匹配时",
                "required_parameters": list(t.get("required_params") or []),
                "risk_level": t.get("risk_level", "low"),
                "requires_confirmation": bool(t.get("needs_confirmation", False)),
                "examples": list(t.get("examples") or []),
            }
        )
    return out


def build_controller_prompt_block() -> str:
    funcs = build_function_registry()
    lines = [
        "【AI Controller 协议 V1】",
        "你只可从以下函数列表中选择工具，不可发明函数名。",
        "涉及数据变更（读写状态/日程创建删除）时，必须先展示受影响范围，再等待用户确认。",
        "函数列表：",
    ]
    for f in funcs:
        req = ", ".join(f["required_parameters"]) if f["required_parameters"] else "无"
        risk = str(f.get("risk_level") or "low")
        must_confirm = "是" if f.get("requires_confirmation") else "否"
        ex = "；".join(f.get("examples") or []) or "无"
        lines.append(
            f"- {f['name']} | 用途: {f['description']} | 必填参数: {req} | 风险: {risk} | 需确认: {must_confirm} | 示例: {ex} | 使用: {f['when_to_use']} | 不使用: {f['when_not_to_use']}"
        )
    lines.append("若信息不足，先向用户要必要参数，不得编造。")
    return "\n".join(lines)


def parse_controller_json(text: str) -> dict[str, Any]:
    """
    解析控制器结构化输出（用于将来切到 JSON controller 模式）。
    兼容格式:
    {
      "actions": [{"function":"...", "arguments": {...}}],
      "needs_confirmation": true/false,
      "reason": "..."
    }
    """
    try:
        data = json.loads((text or "").strip())
    except json.JSONDecodeError:
        return {"ok": False, "error": "invalid_json"}
    if not isinstance(data, dict):
        return {"ok": False, "error": "json_root_must_be_object"}
    actions = data.get("actions")
    if actions is None:
        actions = []
    if not isinstance(actions, list):
        return {"ok": False, "error": "actions_must_be_array"}
    norm_actions: list[dict[str, Any]] = []
    for idx, a in enumerate(actions, 1):
        if not isinstance(a, dict):
            return {"ok": False, "error": f"action_{idx}_must_be_object"}
        fn = a.get("function")
        args = a.get("arguments", {})
        if not isinstance(fn, str) or not fn.strip():
            return {"ok": False, "error": f"action_{idx}_function_required"}
        if not isinstance(args, dict):
            return {"ok": False, "error": f"action_{idx}_arguments_must_be_object"}
        norm_actions.append({"function": fn.strip(), "arguments": args})
    needs_confirmation = bool(data.get("needs_confirmation", False))
    reason = str(data.get("reason") or "")
    return {
        "ok": True,
        "actions": norm_actions,
        "needs_confirmation": needs_confirmation,
        "reason": reason,
    }


def requires_confirmation(function_name: str) -> bool:
    return function_name in MUTATION_FUNCTIONS
