from __future__ import annotations

import json
from typing import Any

from app.db import (
    add_preference_event,
    list_contact_profiles,
    list_preference_events,
    list_user_preferences,
    upsert_contact_profile,
    upsert_user_preference,
)

ALLOWED_WRITE_SOURCES = {
    "explicit_user_feedback",
    "manual_api",
    "confirmed_action",
}


def _normalize_source(source: str | None) -> str:
    s = str(source or "").strip() or "explicit_user_feedback"
    if s not in ALLOWED_WRITE_SOURCES:
        raise ValueError(f"unsupported preference source: {s}")
    return s


def get_preference_snapshot(conn: Any) -> dict[str, Any]:
    prefs = list_user_preferences(conn)
    contacts = list_contact_profiles(conn)
    pref_map: dict[str, Any] = {}
    for item in prefs:
        key = str(item.get("key") or "").strip()
        if not key:
            continue
        value_type = str(item.get("value_type") or "json")
        raw = item.get("value")
        val: Any = raw
        if value_type == "json":
            try:
                val = json.loads(str(raw))
            except Exception:
                val = raw
        pref_map[key] = val
    important_contacts = [str(c.get("contact") or "") for c in contacts if int(c.get("importance") or 0) >= 8]
    return {
        "ok": True,
        "preferences": pref_map,
        "contacts": contacts,
        "important_contacts": [x for x in important_contacts if x],
    }


def set_user_preference(
    conn: Any,
    *,
    key: str,
    value: Any,
    source: str = "explicit_user_feedback",
    actor: str = "api_user",
) -> dict[str, Any]:
    k = str(key or "").strip()
    if not k:
        return {"ok": False, "error": "key 不能为空"}
    src = _normalize_source(source)
    value_json = json.dumps(value, ensure_ascii=False)
    upsert_user_preference(
        conn,
        key=k,
        value=value_json,
        value_type="json",
        source=src,
    )
    event_id = add_preference_event(
        conn,
        event_type="set_preference",
        key=k,
        value_json=value_json,
        source=src,
        actor=str(actor or "api_user"),
    )
    conn.commit()
    return {"ok": True, "key": k, "value": value, "event_id": event_id}


def set_contact_importance(
    conn: Any,
    *,
    contact: str,
    importance: int,
    notes: str | None = None,
    tags: list[str] | None = None,
    source: str = "explicit_user_feedback",
    actor: str = "api_user",
) -> dict[str, Any]:
    normalized = str(contact or "").strip()
    if not normalized:
        return {"ok": False, "error": "contact 不能为空"}
    src = _normalize_source(source)
    imp = max(0, min(10, int(importance)))
    tags_json = json.dumps(tags or [], ensure_ascii=False)
    upsert_contact_profile(
        conn,
        contact=normalized,
        importance=imp,
        notes=notes,
        tags_json=tags_json,
        source=src,
    )
    event_id = add_preference_event(
        conn,
        event_type="set_contact_profile",
        key=normalized,
        value_json=json.dumps({"importance": imp, "notes": notes, "tags": tags or []}, ensure_ascii=False),
        source=src,
        actor=str(actor or "api_user"),
    )
    conn.commit()
    return {"ok": True, "contact": normalized, "importance": imp, "event_id": event_id}


def learn_from_feedback(
    conn: Any,
    *,
    feedback_type: str,
    key: str,
    value: Any,
    source: str = "confirmed_action",
    actor: str = "system",
) -> dict[str, Any]:
    fb = str(feedback_type or "").strip().lower()
    if fb not in {"confirm", "cancel", "rewrite"}:
        return {"ok": False, "error": "feedback_type 仅支持 confirm/cancel/rewrite"}
    if fb == "cancel":
        derived = {"cancel_count": 1, "last_value": value}
    elif fb == "rewrite":
        derived = {"rewrite_count": 1, "preferred_value": value}
    else:
        derived = {"confirm_count": 1, "last_value": value}
    return set_user_preference(
        conn,
        key=key,
        value=derived,
        source=source,
        actor=actor,
    )


def list_memory_events(conn: Any, *, limit: int = 100) -> dict[str, Any]:
    return {"ok": True, "items": list_preference_events(conn, limit=limit)}
