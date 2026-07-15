from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from app.db import (
    add_pending_action_log,
    create_pending_action_record,
    get_latest_pending_action,
    kv_get,
    kv_set,
    list_pending_actions as db_list_pending_actions,
    update_pending_action_state,
)
from app.tzutil import SYDNEY_TZ

STATE_DRAFT = "draft"
STATE_PREPARED = "prepared"
STATE_WAITING = "waiting_confirmation"
STATE_CONFIRMED = "confirmed"
STATE_EXECUTED = "executed"
STATE_FAILED = "failed"
STATE_CANCELLED = "cancelled"
STATE_EXPIRED = "expired"

TERMINAL_STATES = {STATE_EXECUTED, STATE_FAILED, STATE_CANCELLED, STATE_EXPIRED}


def _key(scope: str) -> str:
    return f"pending_action:{scope.strip() or 'default'}"


def _load_kv_pending(conn: Any, *, scope: str) -> dict[str, Any] | None:
    raw = kv_get(conn, _key(scope))
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        clear_pending_action(conn, scope=scope)
        return None
    if not isinstance(data, dict):
        clear_pending_action(conn, scope=scope)
        return None
    return data


def _check_expired(exp: str | None) -> bool:
    x = str(exp or "").strip()
    if not x:
        return False
    try:
        dt = datetime.fromisoformat(x.replace("Z", "+00:00"))
    except ValueError:
        return True
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=SYDNEY_TZ)
    return dt < datetime.now(SYDNEY_TZ)


def create_pending_action(
    conn: Any,
    *,
    scope: str,
    action_type: str,
    tool_name: str,
    arguments: dict[str, Any],
    user_id: str | None = None,
    ttl_minutes: int = 30,
    actor: str = "system",
) -> dict[str, Any]:
    expires_at = (datetime.now(SYDNEY_TZ) + timedelta(minutes=max(1, int(ttl_minutes)))).isoformat()
    pid = create_pending_action_record(
        conn,
        user_id=user_id,
        scope=scope,
        action_type=action_type,
        tool_name=tool_name,
        arguments_json=json.dumps(arguments or {}, ensure_ascii=False),
        state=STATE_DRAFT,
        expires_at=expires_at,
    )
    add_pending_action_log(
        conn,
        pending_action_id=pid,
        from_state=None,
        to_state=STATE_DRAFT,
        actor=actor,
        note="created",
    )
    update_pending_action_state(conn, pending_action_id=pid, state=STATE_PREPARED)
    add_pending_action_log(
        conn,
        pending_action_id=pid,
        from_state=STATE_DRAFT,
        to_state=STATE_PREPARED,
        actor=actor,
        note="prepared",
    )
    update_pending_action_state(conn, pending_action_id=pid, state=STATE_WAITING)
    add_pending_action_log(
        conn,
        pending_action_id=pid,
        from_state=STATE_PREPARED,
        to_state=STATE_WAITING,
        actor=actor,
        note="waiting confirmation",
    )
    conn.commit()
    return {"ok": True, "pending_action_id": pid, "state": STATE_WAITING, "expires_at": expires_at}


def transition_pending_action(
    conn: Any,
    *,
    pending_action_id: int,
    to_state: str,
    actor: str,
    note: str | None = None,
    selected_index: int | None = None,
) -> bool:
    row = conn.execute(
        "SELECT id, state FROM pending_actions WHERE id = ?",
        (int(pending_action_id),),
    ).fetchone()
    if not row:
        return False
    from_state = str(row["state"] or "")
    ok = update_pending_action_state(
        conn,
        pending_action_id=int(pending_action_id),
        state=to_state,
        selected_index=selected_index,
    )
    if not ok:
        return False
    add_pending_action_log(
        conn,
        pending_action_id=int(pending_action_id),
        from_state=from_state,
        to_state=to_state,
        actor=actor,
        note=note,
    )
    conn.commit()
    return True


def get_waiting_pending_action(
    conn: Any,
    *,
    scope: str,
    user_id: str | None = None,
) -> dict[str, Any] | None:
    row = get_latest_pending_action(conn, scope=scope, user_id=user_id, state=STATE_WAITING)
    if not row:
        return None
    if _check_expired(row.get("expires_at")):
        transition_pending_action(
            conn,
            pending_action_id=int(row.get("id") or 0),
            to_state=STATE_EXPIRED,
            actor="system",
            note="expired on read",
        )
        return None
    try:
        args = json.loads(str(row.get("arguments_json") or "{}"))
    except json.JSONDecodeError:
        args = {}
    return {**row, "arguments": args}


def list_pending_actions(
    conn: Any,
    *,
    scope: str,
    user_id: str | None = None,
    state: str | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    rows = db_list_pending_actions(conn, scope=scope, user_id=user_id, state=state, limit=limit)
    out: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        try:
            item["arguments"] = json.loads(str(item.get("arguments_json") or "{}"))
        except json.JSONDecodeError:
            item["arguments"] = {}
        out.append(item)
    return out


def save_pending_action(
    conn: Any,
    *,
    scope: str,
    payload: dict[str, Any],
    ttl_minutes: int = 30,
) -> None:
    expires_at = (datetime.now(SYDNEY_TZ) + timedelta(minutes=max(1, int(ttl_minutes)))).isoformat()
    data = {**payload, "expires_at": expires_at}
    # V2 schema normalization: keep backward compatibility for proposal_ids callers.
    if "target_ids" not in data and isinstance(data.get("proposal_ids"), list):
        data["target_ids"] = [int(x) for x in data.get("proposal_ids") if x is not None]
    if "proposal_ids" not in data and isinstance(data.get("target_ids"), list):
        data["proposal_ids"] = [int(x) for x in data.get("target_ids") if x is not None]
    if "origin_message_id" not in data:
        data["origin_message_id"] = None
    kv_set(conn, _key(scope), json.dumps(data, ensure_ascii=False))
    create_pending_action(
        conn,
        scope=scope,
        action_type=str(data.get("type") or "generic"),
        tool_name="confirm_calendar_changes" if str(data.get("type") or "") == "confirm_proposals" else "unknown_tool",
        arguments=data,
        user_id=str(data.get("user_id")) if data.get("user_id") is not None else None,
        ttl_minutes=ttl_minutes,
        actor="system",
    )
    conn.commit()


def get_pending_action(conn: Any, *, scope: str) -> dict[str, Any] | None:
    data = _load_kv_pending(conn, scope=scope)
    if not data:
        waiting = get_waiting_pending_action(conn, scope=scope)
        if waiting:
            args = waiting.get("arguments") or {}
            if isinstance(args, dict):
                return args
        return None
    if _check_expired(str(data.get("expires_at") or "")):
        clear_pending_action(conn, scope=scope)
        waiting = get_waiting_pending_action(conn, scope=scope)
        if waiting and int(waiting.get("id") or 0) > 0:
            transition_pending_action(
                conn,
                pending_action_id=int(waiting["id"]),
                to_state=STATE_EXPIRED,
                actor="system",
                note="expired from kv path",
            )
        return None
    return data


def clear_pending_action(conn: Any, *, scope: str) -> None:
    waiting = get_waiting_pending_action(conn, scope=scope)
    if waiting and int(waiting.get("id") or 0) > 0:
        transition_pending_action(
            conn,
            pending_action_id=int(waiting["id"]),
            to_state=STATE_CANCELLED,
            actor="system",
            note="cleared by scope overwrite",
        )
    kv_set(conn, _key(scope), "")
    conn.commit()
