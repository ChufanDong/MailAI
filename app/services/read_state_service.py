from __future__ import annotations

from typing import Any, Callable

from app.db import add_read_state_audit, get_email_by_id


def parse_read_state_request(args: dict[str, Any]) -> tuple[list[int], bool] | tuple[None, str]:
    ids_raw = args.get("ids")
    if not isinstance(ids_raw, list) or len(ids_raw) == 0:
        return None, "ids 须为非空整数数组"

    parsed: list[int] = []
    for x in ids_raw[:200]:
        try:
            parsed.append(int(x))
        except (TypeError, ValueError):
            continue
    if not parsed:
        return None, "ids 中无有效整数"

    rarg = args.get("read")
    if rarg is None:
        return None, "缺少 read：true 为已读，false 为未读"

    if isinstance(rarg, bool):
        read = rarg
    elif isinstance(rarg, str):
        read = rarg.strip().lower() in ("1", "true", "yes", "已读")
    else:
        read = bool(rarg)

    return list(dict.fromkeys(parsed)), read


def run_set_emails_read_state(
    conn: Any,
    args: dict[str, Any],
    *,
    apply_bulk_fn: Callable[[Any, list[int], bool], dict[str, Any]],
    actor: str = "chat_ai",
    source: str = "chat_tool",
) -> dict[str, Any]:
    parsed = parse_read_state_request(args)
    if parsed[0] is None:
        return {"ok": False, "error": parsed[1]}

    ids_u, read = parsed
    out = apply_bulk_read_state_with_audit(
        conn,
        ids=ids_u,
        read=read,
        actor=actor,
        source=source,
        apply_bulk_fn=apply_bulk_fn,
    )
    return {
        "ok": out.get("ok", True),
        "read": read,
        "updated": out.get("updated", 0),
        "errors": out.get("errors", []),
        "imap": out.get("imap"),
        "hint": "仅在用户明确要求时调用本工具；本地与邮箱状态已按 read 参数更新（未配置 IMAP 时可能仅本地）。",
    }


def apply_single_read_state_with_audit(
    conn: Any,
    *,
    email_id: int,
    read: bool,
    actor: str,
    source: str,
    apply_single_fn: Callable[[Any, int, bool], dict[str, Any]],
) -> dict[str, Any]:
    row = get_email_by_id(conn, email_id)
    read_before = None
    if row is not None:
        rv = row.get("imap_seen")
        read_before = 1 if (rv == 1 or rv is True) else 0
    out = apply_single_fn(conn, email_id, read)
    success = bool(out.get("ok"))
    add_read_state_audit(
        conn,
        actor=actor,
        source=source,
        email_id=email_id,
        read_before=read_before,
        read_after=1 if read else 0,
        success=success,
        error=None if success else str(out.get("error") or out),
    )
    conn.commit()
    return out


def apply_bulk_read_state_with_audit(
    conn: Any,
    *,
    ids: list[int],
    read: bool,
    actor: str,
    source: str,
    apply_bulk_fn: Callable[[Any, list[int], bool], dict[str, Any]],
) -> dict[str, Any]:
    uniq = list(dict.fromkeys(ids))
    before_map: dict[int, int | None] = {}
    for eid in uniq:
        row = get_email_by_id(conn, eid)
        if row is None:
            before_map[eid] = None
        else:
            rv = row.get("imap_seen")
            before_map[eid] = 1 if (rv == 1 or rv is True) else 0
    out = apply_bulk_fn(conn, uniq, read)
    errors = {int(e.get("id")): str(e.get("error")) for e in (out.get("errors") or []) if isinstance(e, dict) and e.get("id") is not None}
    for eid in uniq:
        err = errors.get(eid)
        add_read_state_audit(
            conn,
            actor=actor,
            source=source,
            email_id=eid,
            read_before=before_map.get(eid),
            read_after=1 if read else 0,
            success=err is None,
            error=err,
        )
    conn.commit()
    return out
