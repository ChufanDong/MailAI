from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from app.db import (
    add_calendar_change_proposal,
    add_calendar_event,
    add_calendar_source,
    clear_calendar_events_for_source,
    decide_calendar_change_proposal,
    get_calendar_change_proposal,
    get_calendar_event_by_id,
    get_calendar_source,
    list_actions,
    list_calendar_change_proposals,
    list_calendar_events,
    list_calendar_sources,
    update_calendar_source_sync_status,
    delete_calendar_event,
    update_calendar_event_selected,
    update_calendar_events_selected_bulk,
)
from app.tzutil import SYDNEY_TZ, now_sydney_iso


def _date_key_from_iso(value: str) -> str:
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value[:10]
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=SYDNEY_TZ)
    return dt.astimezone(SYDNEY_TZ).strftime("%Y-%m-%d")


def _looks_like_ics(url: str) -> bool:
    u = url.lower().strip()
    return ".ics" in u or "ical" in u or "calendar" in u


def _normalize_source_type(source_type: str | None, url: str) -> str:
    if source_type:
        st = source_type.strip().lower()
        if st in ("ics", "google"):
            return st
    return "ics" if _looks_like_ics(url) else "google"


def add_source(conn: Any, *, name: str, url: str, source_type: str | None = None) -> dict[str, Any]:
    p = urlparse(url.strip())
    if p.scheme not in ("http", "https"):
        return {"ok": False, "error": "日历链接必须是 http/https"}
    st = _normalize_source_type(source_type, url)
    sid = add_calendar_source(conn, name=name.strip() or "未命名日历", source_type=st, url=url.strip())
    conn.commit()
    return {"ok": True, "source_id": sid, "source_type": st}


def _parse_ics_datetime(raw: str) -> str | None:
    s = (raw or "").strip()
    if not s:
        return None
    try:
        if "T" in s:
            # 兼容两类常见 ICS 时间：YYYYMMDDTHHMMSS(Z) / YYYYMMDDTHHMM(Z)
            if s.endswith("Z"):
                base = s[:-1]
                if len(base) == 15:  # YYYYMMDDTHHMMSS
                    dt = datetime.strptime(base, "%Y%m%dT%H%M%S").replace(tzinfo=SYDNEY_TZ)
                elif len(base) == 13:  # YYYYMMDDTHHMM
                    dt = datetime.strptime(base, "%Y%m%dT%H%M").replace(tzinfo=SYDNEY_TZ)
                else:
                    return None
            else:
                if len(s) == 15:  # YYYYMMDDTHHMMSS
                    dt = datetime.strptime(s, "%Y%m%dT%H%M%S").replace(tzinfo=SYDNEY_TZ)
                elif len(s) == 13:  # YYYYMMDDTHHMM
                    dt = datetime.strptime(s, "%Y%m%dT%H%M").replace(tzinfo=SYDNEY_TZ)
                else:
                    return None
        else:
            # 全天事件（VALUE=DATE）
            dt = datetime.strptime(s, "%Y%m%d").replace(tzinfo=SYDNEY_TZ)
        return dt.isoformat()
    except ValueError:
        return None


def _parse_ics_events(content: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    cur: dict[str, str] | None = None
    for ln in content.splitlines():
        line = ln.strip()
        if line == "BEGIN:VEVENT":
            cur = {}
            continue
        if line == "END:VEVENT":
            if cur:
                start_iso = _parse_ics_datetime(cur.get("DTSTART", ""))
                if start_iso:
                    rows.append(
                        {
                            "external_uid": cur.get("UID"),
                            "title": cur.get("SUMMARY") or "未命名日程",
                            "detail": cur.get("DESCRIPTION"),
                            "start_iso": start_iso,
                            "end_iso": _parse_ics_datetime(cur.get("DTEND", "")),
                            "timezone": "Australia/Sydney",
                        }
                    )
            cur = None
            continue
        if cur is None or ":" not in line:
            continue
        k, v = line.split(":", 1)
        key = k.split(";")[0].strip().upper()
        if key in ("UID", "SUMMARY", "DESCRIPTION", "DTSTART", "DTEND"):
            cur[key] = v.strip()
    return rows


def sync_source(conn: Any, source_id: int) -> dict[str, Any]:
    src = get_calendar_source(conn, source_id)
    if not src:
        return {"ok": False, "error": "source not found"}
    req = Request(src["url"], headers={"User-Agent": "ReadMailForMe/1.0"})
    try:
        with urlopen(req, timeout=20) as r:
            body = r.read().decode("utf-8", errors="replace")
    except Exception as e:
        update_calendar_source_sync_status(conn, source_id, last_sync_at=None, last_error=str(e))
        conn.commit()
        return {"ok": False, "error": f"同步失败: {e}"}
    events = _parse_ics_events(body)
    clear_calendar_events_for_source(conn, source_id)
    for ev in events:
        add_calendar_event(
            conn,
            source_id=source_id,
            proposal_id=None,
            external_uid=ev["external_uid"],
            title=ev["title"],
            detail=ev["detail"],
            start_iso=ev["start_iso"],
            end_iso=ev["end_iso"],
            timezone=ev["timezone"],
            date_key=_date_key_from_iso(ev["start_iso"]),
        )
    update_calendar_source_sync_status(conn, source_id, last_sync_at=now_sydney_iso(), last_error=None)
    conn.commit()
    return {"ok": True, "source_id": source_id, "synced": len(events)}


def list_events_for_day(conn: Any, *, date_key: str | None) -> dict[str, Any]:
    raw = date_key
    dk = (raw or "").strip()
    if not dk:
        # 未指定日期时返回全部事件，供月视图一次性聚合计数
        return {"ok": True, "date": None, "items": list_calendar_events(conn, date_key=None, limit=2000)}
    return {"ok": True, "date": dk, "items": list_calendar_events(conn, date_key=dk, limit=1000)}


def generate_proposals_from_actions(conn: Any, *, limit: int = 50) -> dict[str, Any]:
    actions = list_actions(conn, status="open", limit=max(1, min(200, int(limit))))
    created = 0
    ids: list[int] = []
    for a in actions:
        start_iso = (a.get("event_time_iso") or a.get("deadline_iso") or "").strip()
        if not start_iso:
            continue
        pid = add_calendar_change_proposal(
            conn,
            action_id=a.get("id"),
            title=(a.get("title") or "待办事项"),
            detail=a.get("detail"),
            start_iso=start_iso,
            end_iso=None,
            timezone="Australia/Sydney",
            reason="derived_from_open_action",
        )
        created += 1
        ids.append(pid)
    conn.commit()
    return {"ok": True, "created": created, "proposal_ids": ids}


def list_proposals(conn: Any, *, status: str | None = None, limit: int = 200) -> dict[str, Any]:
    st = (status or "").strip().lower() or None
    if st not in (None, "pending", "approved", "rejected"):
        st = None
    return {"ok": True, "items": list_calendar_change_proposals(conn, status=st, limit=limit)}


def approve_proposal(conn: Any, proposal_id: int) -> dict[str, Any]:
    p = get_calendar_change_proposal(conn, proposal_id)
    if not p:
        return {"ok": False, "error": "proposal not found"}
    if p.get("status") != "pending":
        return {"ok": False, "error": "proposal not pending"}
    ok = decide_calendar_change_proposal(conn, proposal_id, status="approved")
    if not ok:
        return {"ok": False, "error": "proposal update failed"}
    eid = add_calendar_event(
        conn,
        source_id=None,
        proposal_id=proposal_id,
        external_uid=None,
        title=p["title"],
        detail=p.get("detail"),
        start_iso=p["start_iso"],
        end_iso=p.get("end_iso"),
        timezone=p.get("timezone"),
        date_key=_date_key_from_iso(p["start_iso"]),
    )
    conn.commit()
    return {"ok": True, "proposal_id": proposal_id, "event_id": eid}


def reject_proposal(conn: Any, proposal_id: int) -> dict[str, Any]:
    p = get_calendar_change_proposal(conn, proposal_id)
    if not p:
        return {"ok": False, "error": "proposal not found"}
    if p.get("status") != "pending":
        return {"ok": False, "error": "proposal not pending"}
    ok = decide_calendar_change_proposal(conn, proposal_id, status="rejected")
    conn.commit()
    if not ok:
        return {"ok": False, "error": "proposal update failed"}
    return {"ok": True, "proposal_id": proposal_id}


def list_sources(conn: Any) -> dict[str, Any]:
    return {"ok": True, "items": list_calendar_sources(conn)}


def find_calendar_events(
    conn: Any,
    *,
    keyword: str | None = None,
    date_key: str | None = None,
    limit: int = 30,
    selected_only: bool = False,
) -> dict[str, Any]:
    kw = (keyword or "").strip().lower()
    dk = (date_key or "").strip() or None
    lim = max(1, min(200, int(limit)))
    rows = list_calendar_events(conn, date_key=dk, limit=1000)
    out: list[dict[str, Any]] = []
    for r in rows:
        if bool(selected_only) and int(r.get("selected") or 0) != 1:
            continue
        title = str(r.get("title") or "")
        detail = str(r.get("detail") or "")
        hay = (title + "\n" + detail).lower()
        if kw and kw not in hay:
            continue
        out.append(
            {
                "event_id": r.get("id"),
                "title": title,
                "start_iso": r.get("start_iso"),
                "end_iso": r.get("end_iso"),
                "date_key": r.get("date_key"),
                "timezone": r.get("timezone"),
                "selected": int(r.get("selected") or 0),
            }
        )
        if len(out) >= lim:
            break
    return {
        "ok": True,
        "items": out,
        "count": len(out),
        "keyword": keyword or "",
        "date_key": dk,
        "selected_only": bool(selected_only),
    }


def remove_calendar_event(conn: Any, event_id: int) -> dict[str, Any]:
    try:
        eid = int(event_id)
    except (TypeError, ValueError):
        return {"ok": False, "error": "event_id 须为整数"}
    ok = delete_calendar_event(conn, eid)
    conn.commit()
    if not ok:
        return {"ok": False, "error": "event not found", "event_id": eid}
    return {"ok": True, "deleted": True, "event_id": eid}


def set_calendar_event_selected_state(conn: Any, *, event_id: int, selected: bool) -> dict[str, Any]:
    try:
        eid = int(event_id)
    except (TypeError, ValueError):
        return {"ok": False, "error": "event_id 须为整数"}
    ok = update_calendar_event_selected(conn, eid, selected=bool(selected))
    conn.commit()
    if not ok:
        return {"ok": False, "error": "event not found", "event_id": eid}
    return {"ok": True, "event_id": eid, "selected": bool(selected)}


def set_calendar_events_selected_state_bulk(conn: Any, *, ids: list[int], selected: bool) -> dict[str, Any]:
    out = update_calendar_events_selected_bulk(conn, ids, selected=bool(selected))
    if not out.get("ok"):
        return out
    conn.commit()
    return out


def create_chat_calendar_proposal(
    conn: Any,
    *,
    title: str,
    start_iso: str,
    detail: str | None = None,
    end_iso: str | None = None,
    timezone: str | None = "Australia/Sydney",
    action_id: int | None = None,
) -> dict[str, Any]:
    t = (title or "").strip()
    s = (start_iso or "").strip()
    if not t:
        return {"ok": False, "error": "缺少 title，无法创建日程提案"}
    if not s:
        return {"ok": False, "error": "缺少 start_iso，无法创建日程提案"}
    pid = add_calendar_change_proposal(
        conn,
        action_id=action_id,
        title=t,
        detail=detail,
        start_iso=s,
        end_iso=end_iso,
        timezone=timezone or "Australia/Sydney",
        reason="chat_user_request_schedule",
    )
    conn.commit()
    return {
        "ok": True,
        "proposal_id": pid,
        "status": "pending",
        "confirmation_prompt": f"是否将「{t}」安排进日程表？回复“确认”后我再执行。",
    }


def confirm_chat_calendar_proposal(conn: Any, *, proposal_id: int, confirm: bool) -> dict[str, Any]:
    if confirm:
        out = approve_proposal(conn, proposal_id)
        if not out.get("ok"):
            return out
        event_id = out.get("event_id")
        # 写入后强制查库验收，避免“先报成功、后发现没落库”。
        if event_id is None or not get_calendar_event_by_id(conn, int(event_id)):
            return {
                "ok": False,
                "proposal_id": proposal_id,
                "executed": False,
                "error": "日程写入校验失败：数据库中未找到新建事件",
                "event_id": event_id,
            }
        return {
            "ok": True,
            "proposal_id": proposal_id,
            "executed": True,
            "message": "已确认并加入日程表。",
            "event_id": event_id,
        }
    out = reject_proposal(conn, proposal_id)
    if not out.get("ok"):
        return out
    return {
        "ok": True,
        "proposal_id": proposal_id,
        "executed": False,
        "message": "已取消，本次不加入日程表。",
    }


def create_chat_calendar_change_batch(conn: Any, *, operations: list[dict[str, Any]]) -> dict[str, Any]:
    if not isinstance(operations, list) or not operations:
        return {"ok": False, "error": "operations 需为非空数组"}
    if len(operations) > 50:
        return {"ok": False, "error": "一次最多提交 50 条变更"}

    created_ids: list[int] = []
    preview: list[dict[str, Any]] = []
    for idx, op in enumerate(operations, 1):
        if not isinstance(op, dict):
            return {"ok": False, "error": f"第 {idx} 条操作格式错误"}
        kind = str(op.get("op") or "create").strip().lower()
        if kind == "create":
            title = str(op.get("title") or "").strip()
            start_iso = str(op.get("start_iso") or "").strip()
            if not title or not start_iso:
                return {"ok": False, "error": f"第 {idx} 条创建操作缺少 title/start_iso"}
            pid = add_calendar_change_proposal(
                conn,
                action_id=op.get("action_id"),
                title=title,
                detail=op.get("detail"),
                start_iso=start_iso,
                end_iso=op.get("end_iso"),
                timezone=op.get("timezone") or "Australia/Sydney",
                reason="chat_batch_create",
                op_type="create",
                target_event_id=None,
            )
            created_ids.append(pid)
            preview.append({"proposal_id": pid, "op": "create", "title": title, "start_iso": start_iso})
        elif kind == "delete":
            event_id = op.get("event_id")
            try:
                eid = int(event_id)
            except (TypeError, ValueError):
                return {"ok": False, "error": f"第 {idx} 条删除操作 event_id 非法"}
            event = get_calendar_event_by_id(conn, eid)
            if not event:
                return {"ok": False, "error": f"第 {idx} 条删除操作目标不存在: event_id={eid}"}
            pid = add_calendar_change_proposal(
                conn,
                action_id=None,
                title=event.get("title") or "未命名日程",
                detail=event.get("detail"),
                start_iso=event.get("start_iso") or "",
                end_iso=event.get("end_iso"),
                timezone=event.get("timezone"),
                reason="chat_batch_delete",
                op_type="delete",
                target_event_id=eid,
            )
            created_ids.append(pid)
            preview.append(
                {
                    "proposal_id": pid,
                    "op": "delete",
                    "event_id": eid,
                    "title": event.get("title"),
                    "start_iso": event.get("start_iso"),
                }
            )
        else:
            return {"ok": False, "error": f"第 {idx} 条操作 op 仅支持 create/delete"}

    conn.commit()
    return {
        "ok": True,
        "status": "pending",
        "proposal_ids": created_ids,
        "affected_preview": preview,
        "confirmation_prompt": "以上为将受影响的日程。请明确回复“确认执行”后我再批量执行；否则可回复“取消”。",
    }


def confirm_chat_calendar_change_batch(
    conn: Any, *, proposal_ids: list[int], confirm: bool
) -> dict[str, Any]:
    if not isinstance(proposal_ids, list) or not proposal_ids:
        return {"ok": False, "error": "proposal_ids 需为非空数组"}
    ids: list[int] = []
    for p in proposal_ids:
        try:
            ids.append(int(p))
        except (TypeError, ValueError):
            return {"ok": False, "error": "proposal_ids 需全部为整数"}
    ids = list(dict.fromkeys(ids))

    results: list[dict[str, Any]] = []
    if not confirm:
        for pid in ids:
            out = reject_proposal(conn, pid)
            results.append({"proposal_id": pid, **out})
        conn.commit()
        return {"ok": True, "executed": False, "results": results, "message": "已取消批量变更。"}

    for pid in ids:
        p = get_calendar_change_proposal(conn, pid)
        if not p:
            results.append({"proposal_id": pid, "ok": False, "error": "proposal not found"})
            continue
        if p.get("status") != "pending":
            results.append({"proposal_id": pid, "ok": False, "error": "proposal not pending"})
            continue
        op_type = (p.get("op_type") or "create").strip().lower()
        if op_type == "create":
            res = approve_proposal(conn, pid)
            verified = False
            event_id = res.get("event_id")
            if res.get("ok") and event_id is not None:
                verified = bool(get_calendar_event_by_id(conn, int(event_id)))
            item = {"proposal_id": pid, **res, "op": "create", "db_verified": verified}
            if res.get("ok") and not verified:
                item["ok"] = False
                item["error"] = "create committed but verification failed"
            results.append(item)
        elif op_type == "delete":
            target = p.get("target_event_id")
            if target is None:
                results.append({"proposal_id": pid, "ok": False, "error": "missing target_event_id", "op": "delete"})
                continue
            ok_mark = decide_calendar_change_proposal(conn, pid, status="approved")
            if not ok_mark:
                results.append({"proposal_id": pid, "ok": False, "error": "proposal update failed", "op": "delete"})
                continue
            deleted = delete_calendar_event(conn, int(target))
            # 删除后必须查库确认目标确实不存在。
            still_exists = bool(get_calendar_event_by_id(conn, int(target)))
            verified = deleted and (not still_exists)
            results.append(
                {
                    "proposal_id": pid,
                    "ok": verified,
                    "deleted": deleted,
                    "db_verified": verified,
                    "target_event_id": int(target),
                    "op": "delete",
                    **({"error": "delete verification failed"} if deleted and not verified else {}),
                }
            )
        else:
            results.append({"proposal_id": pid, "ok": False, "error": f"unknown op_type: {op_type}"})
    conn.commit()
    all_ok = all(bool(r.get("ok")) for r in results) if results else False
    return {
        "ok": all_ok,
        "executed": True,
        "results": results,
        "message": "批量变更已执行" if all_ok else "批量变更部分执行失败，请检查 results。",
    }
