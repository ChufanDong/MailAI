from __future__ import annotations

import json
import re
from typing import Any

from app.db import get_email_by_id, list_emails, upsert_action


ACTION_SCHEMA_VERSION = "v1"


def action_schema() -> dict[str, Any]:
    return {
        "version": ACTION_SCHEMA_VERSION,
        "fields": {
            "email_id": "int|null",
            "source_type": "email|manual|system",
            "action_type": "task|deadline|event|follow_up",
            "title": "string",
            "detail": "string|null",
            "deadline_iso": "string|null",
            "event_time_iso": "string|null",
            "owner": "string|null",
            "urgency_score": "1..5",
            "confidence": "0..1",
            "status": "open|done|dismissed",
            "metadata_json": "json string|null",
        },
    }


def _extract_deadline_iso(text: str) -> str | None:
    m = re.search(r"(20\d{2}-\d{2}-\d{2})", text)
    return m.group(1) if m else None


def _urgency_from_text(text: str) -> int:
    t = text.lower()
    if any(k in t for k in ("urgent", "asap", "today", "immediately", "紧急", "尽快", "今天")):
        return 5
    if any(k in t for k in ("tomorrow", "this week", "本周", "明天")):
        return 4
    return 2


def extract_actions_from_email_row(row: dict[str, Any]) -> list[dict[str, Any]]:
    subject = (row.get("subject") or "").strip()
    body = (row.get("body_text") or "").strip()
    if not subject and not body:
        return []
    merged = (subject + "\n" + body).strip()
    deadline = _extract_deadline_iso(merged)
    urgency = _urgency_from_text(merged)
    primary: dict[str, Any] = {
        "email_id": row.get("id"),
        "source_type": "email",
        "action_type": "deadline" if deadline else "task",
        "title": subject or "邮件待处理事项",
        "detail": (body[:600] + ("…" if len(body) > 600 else "")) if body else None,
        "deadline_iso": deadline,
        "event_time_iso": None,
        "owner": None,
        "urgency_score": urgency,
        "confidence": 0.6,
        "status": "open",
        "metadata_json": json.dumps({"schema_version": ACTION_SCHEMA_VERSION}, ensure_ascii=False),
    }
    return [primary]


def extract_and_save_actions_for_email(conn: Any, email_id: int) -> dict[str, Any]:
    row = get_email_by_id(conn, int(email_id))
    if row is None:
        return {"ok": False, "error": "邮件不存在"}
    actions = extract_actions_from_email_row(row)
    created_ids: list[int] = []
    for a in actions:
        aid = upsert_action(
            conn,
            email_id=a["email_id"],
            source_type=a["source_type"],
            action_type=a["action_type"],
            title=a["title"],
            detail=a["detail"],
            deadline_iso=a["deadline_iso"],
            event_time_iso=a["event_time_iso"],
            owner=a["owner"],
            urgency_score=a["urgency_score"],
            confidence=a["confidence"],
            status=a["status"],
            metadata_json=a["metadata_json"],
        )
        created_ids.append(aid)
    conn.commit()
    return {"ok": True, "email_id": email_id, "created": len(created_ids), "action_ids": created_ids}


def extract_actions_from_recent_emails(conn: Any, *, limit: int = 20, unread_only: bool = True) -> dict[str, Any]:
    rows = list_emails(conn, limit=limit, unread_only=unread_only)
    created = 0
    action_ids: list[int] = []
    for r in rows:
        full = get_email_by_id(conn, int(r["id"]))
        if not full:
            continue
        actions = extract_actions_from_email_row(full)
        for a in actions:
            aid = upsert_action(
                conn,
                email_id=a["email_id"],
                source_type=a["source_type"],
                action_type=a["action_type"],
                title=a["title"],
                detail=a["detail"],
                deadline_iso=a["deadline_iso"],
                event_time_iso=a["event_time_iso"],
                owner=a["owner"],
                urgency_score=a["urgency_score"],
                confidence=a["confidence"],
                status=a["status"],
                metadata_json=a["metadata_json"],
            )
            created += 1
            action_ids.append(aid)
    conn.commit()
    return {"ok": True, "created": created, "action_ids": action_ids}
