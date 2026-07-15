from __future__ import annotations

import json
import os
import sqlite3
import time
from datetime import datetime
from typing import Any

from app.db import (
    get_agent_alert_by_id,
    list_actions,
    list_contact_profiles,
    list_emails,
    list_agent_alerts,
    update_agent_alert_status,
    upsert_agent_alert,
)
from app.tzutil import SYDNEY_TZ, now_sydney_iso


def _debug_log(hypothesis_id: str, location: str, message: str, data: dict[str, Any], *, run_id: str = "pre-fix") -> None:
    try:
        payload = {
            "sessionId": "bfd048",
            "runId": run_id,
            "hypothesisId": hypothesis_id,
            "location": location,
            "message": message,
            "data": data,
            "timestamp": int(time.time() * 1000),
        }
        with open("debug-bfd048.log", "a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _parse_iso(value: str | None) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=SYDNEY_TZ)
    return dt.astimezone(SYDNEY_TZ)


def _add_alert(
    conn: Any,
    *,
    alert_type: str,
    title: str,
    detail: str,
    severity: str,
    score: float,
    signature: str,
    metadata: dict[str, Any],
) -> int:
    return upsert_agent_alert(
        conn,
        alert_type=alert_type,
        title=title,
        detail=detail,
        severity=severity,
        score=score,
        signature=signature,
        metadata_json=json.dumps(metadata, ensure_ascii=False),
        status="open",
    )


def run_proactive_scan(conn: Any, *, limit_actions: int = 200) -> dict[str, Any]:
    now = _parse_iso(now_sydney_iso())
    assert now is not None
    created_ids: list[int] = []
    scan_started = time.time()

    open_actions = [x for x in list_actions(conn, status="open", limit=max(20, int(limit_actions))) if x]
    for item in open_actions:
        aid = int(item.get("id") or 0)
        title = str(item.get("title") or "未命名任务").strip()
        deadline = _parse_iso(item.get("deadline_iso"))
        if aid <= 0 or deadline is None:
            continue
        if deadline < now:
            sig = f"overdue_action:{aid}"
            try:
                alert_id = _add_alert(
                    conn,
                    alert_type="overdue_action",
                    title=f"任务已逾期：{title}",
                    detail=f"截止时间 {deadline.isoformat(timespec='minutes')}",
                    severity="high",
                    score=0.95,
                    signature=sig,
                    metadata={"action_id": aid, "deadline_iso": deadline.isoformat()},
                )
                conn.commit()
            except sqlite3.OperationalError as exc:
                if "database is locked" in str(exc).lower():
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                    # region agent log
                    _debug_log(
                        "H6",
                        "app/services/proactive_engine_service.py:run_proactive_scan",
                        "proactive_upsert_locked",
                        {"pid": os.getpid(), "alert_type": "overdue_action", "action_id": aid},
                        run_id="post-fix",
                    )
                    # endregion
                    continue
                raise
            if alert_id:
                created_ids.append(alert_id)

    by_day: dict[str, list[int]] = {}
    for item in open_actions:
        aid = int(item.get("id") or 0)
        deadline = _parse_iso(item.get("deadline_iso"))
        if aid <= 0 or deadline is None:
            continue
        day_key = deadline.date().isoformat()
        by_day.setdefault(day_key, []).append(aid)
    for day_key, ids in by_day.items():
        if len(ids) < 3:
            continue
        sig = f"dense_deadline:{day_key}"
        try:
            alert_id = _add_alert(
                conn,
                alert_type="dense_deadline",
                title=f"{day_key} 有 {len(ids)} 个待办截止",
                detail="建议提前拆分并分配时间块，避免同日扎堆。",
                severity="medium",
                score=min(0.9, 0.45 + len(ids) * 0.08),
                signature=sig,
                metadata={"date_key": day_key, "action_ids": ids},
            )
            conn.commit()
        except sqlite3.OperationalError as exc:
            if "database is locked" in str(exc).lower():
                try:
                    conn.rollback()
                except Exception:
                    pass
                # region agent log
                _debug_log(
                    "H6",
                    "app/services/proactive_engine_service.py:run_proactive_scan",
                    "proactive_upsert_locked",
                    {"pid": os.getpid(), "alert_type": "dense_deadline", "date_key": day_key},
                    run_id="post-fix",
                )
                # endregion
                continue
            raise
        if alert_id:
            created_ids.append(alert_id)

    important_contacts = {
        str(c.get("contact") or "").strip().lower()
        for c in list_contact_profiles(conn, min_importance=8)
        if str(c.get("contact") or "").strip()
    }
    if important_contacts:
        unread_emails = list_emails(conn, limit=150, unread_only=True)
        for row in unread_emails:
            sender = str(row.get("from_display") or row.get("from_addr") or "").strip()
            sender_low = sender.lower()
            if not sender_low:
                continue
            if not any(tag in sender_low for tag in important_contacts):
                continue
            eid = int(row.get("id") or 0)
            if eid <= 0:
                continue
            sig = f"important_unread:{eid}"
            try:
                alert_id = _add_alert(
                    conn,
                    alert_type="important_unread",
                    title=f"重要联系人未读邮件：{sender}",
                    detail=str(row.get("subject") or "（无主题）"),
                    severity="high",
                    score=0.88,
                    signature=sig,
                    metadata={"email_id": eid, "sender": sender},
                )
                conn.commit()
            except sqlite3.OperationalError as exc:
                if "database is locked" in str(exc).lower():
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                    # region agent log
                    _debug_log(
                        "H6",
                        "app/services/proactive_engine_service.py:run_proactive_scan",
                        "proactive_upsert_locked",
                        {"pid": os.getpid(), "alert_type": "important_unread", "email_id": eid},
                        run_id="post-fix",
                    )
                    # endregion
                    continue
                raise
            if alert_id:
                created_ids.append(alert_id)

    # region agent log
    _debug_log(
        "H6",
        "app/services/proactive_engine_service.py:run_proactive_scan",
        "proactive_scan_finished",
        {
            "pid": os.getpid(),
            "created_or_updated": len(created_ids),
            "duration_ms": int((time.time() - scan_started) * 1000),
        },
        run_id="post-fix",
    )
    # endregion
    return {"ok": True, "created_or_updated": len(created_ids), "alert_ids": created_ids}


def get_alerts(conn: Any, *, status: str | None = "open", limit: int = 100) -> dict[str, Any]:
    return {"ok": True, "items": list_agent_alerts(conn, status=status, limit=limit)}


def mark_alert_status(conn: Any, *, alert_id: int, status: str) -> dict[str, Any]:
    allowed = {"open", "acting", "resolved", "dismissed"}
    st = str(status or "").strip()
    if st not in allowed:
        return {"ok": False, "error": f"status 仅支持: {', '.join(sorted(allowed))}"}
    ok = update_agent_alert_status(conn, int(alert_id), status=st)
    conn.commit()
    if not ok:
        return {"ok": False, "error": "alert 不存在"}
    return {"ok": True, "id": int(alert_id), "status": st}


def get_alert(conn: Any, *, alert_id: int) -> dict[str, Any]:
    row = get_agent_alert_by_id(conn, int(alert_id))
    if not row:
        return {"ok": False, "error": "alert 不存在"}
    return {"ok": True, "item": row}
