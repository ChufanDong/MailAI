from __future__ import annotations

from typing import Any

from app.services.ai_router_service import route_ai_action


def build_telegram_adapter_config(*, allowed_user_id: int | None, polling: bool = True) -> dict[str, Any]:
    return {
        "mode": "polling" if polling else "disabled",
        "allowed_user_id": allowed_user_id,
        "description": "Telegram adapter entry for message->pending->router->planner pipeline.",
    }


def handle_telegram_message(
    *,
    conn: Any,
    text: str,
    chat_id: str,
    user_id: str | None,
    available_tools: list[dict[str, Any]],
) -> dict[str, Any]:
    """Adapter stub: in polling worker, call this to route Telegram messages safely."""
    router_out = route_ai_action(
        conn=conn,
        user_message=text,
        conversation_context=[],
        current_scope=f"telegram:{chat_id}",
        available_tools=available_tools,
        user_id=user_id,
    )
    return {"ok": True, "scope": f"telegram:{chat_id}", "router": router_out}

