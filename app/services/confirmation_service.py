from __future__ import annotations

from typing import Any

from app.services.pending_action_service import clear_pending_action, get_pending_action, save_pending_action


def bind_proposals_for_confirmation(conn: Any, *, scope: str, proposal_ids: list[int], title: str, ttl_minutes: int = 30) -> None:
    save_pending_action(
        conn,
        scope=scope,
        payload={
            "type": "confirm_proposals",
            "target_ids": [int(x) for x in proposal_ids if x is not None],
            "proposal_ids": [int(x) for x in proposal_ids if x is not None],
            "title": title,
        },
        ttl_minutes=ttl_minutes,
    )


def get_bound_proposals(conn: Any, *, scope: str) -> list[int]:
    data = get_pending_action(conn, scope=scope)
    if not data or data.get("type") != "confirm_proposals":
        return []
    ids = data.get("target_ids") or data.get("proposal_ids") or []
    return [int(x) for x in ids if x is not None]


def clear_bound_confirmation(conn: Any, *, scope: str) -> None:
    clear_pending_action(conn, scope=scope)
