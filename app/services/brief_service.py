from __future__ import annotations

from datetime import datetime
import json
import os
import sqlite3
import time
from typing import Any, Callable

from app.fetch import load_imap_unseen_for_brief
from app.tzutil import SYDNEY_TZ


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


def resolve_brief_system_prompt(
    conn: Any,
    *,
    kv_get_fn: Callable[[Any, str], str | None],
    key_brief_prompt: str,
    default_brief_prompt: str,
) -> str:
    raw = (kv_get_fn(conn, key_brief_prompt) or "").strip()
    return raw if raw else default_brief_prompt


def get_brief_panel_state(
    conn: Any,
    *,
    kv_get_fn: Callable[[Any, str], str | None],
    key_brief_prompt: str,
    key_brief_last: str,
    key_brief_at: str,
    key_brief_count: str,
    default_brief_prompt: str,
) -> dict[str, Any]:
    return {
        "brief_system_prompt": resolve_brief_system_prompt(
            conn,
            kv_get_fn=kv_get_fn,
            key_brief_prompt=key_brief_prompt,
            default_brief_prompt=default_brief_prompt,
        ),
        "last_brief": kv_get_fn(conn, key_brief_last) or "",
        "last_brief_at": kv_get_fn(conn, key_brief_at) or "",
        "last_brief_count": kv_get_fn(conn, key_brief_count) or "",
    }


def _build_brief_user_blob(rows: list[dict[str, Any]], max_body_each: int) -> str:
    parts: list[str] = []
    for i, r in enumerate(rows, 1):
        subj = r.get("subject") or ""
        frm = r.get("from_display") or r.get("from_addr") or ""
        to_ = r.get("to_addrs") or ""
        dt = r.get("date_iso") or r.get("fetched_at") or ""
        imap_seen = r.get("imap_seen")
        if imap_seen is None:
            seen_line = "- 本地状态: （未知）\n"
        else:
            seen_line = "- 本地状态: " + ("已读" if int(imap_seen) else "未读") + "\n"
        body = (r.get("body_text") or "").strip()
        if len(body) > max_body_each:
            body = body[:max_body_each] + "\n…[正文已截断]"
        asum = (r.get("ai_summary") or "").strip()
        asum_line = (
            f"\n单封 AI 摘要(JSON):\n{asum[:1200]}" + ("…" if len(asum) > 1200 else "")
            if asum
            else ""
        )
        parts.append(
            f"### 邮件 {i} · [ID: {r.get('id')}]\n"
            f"- 主题: {subj}\n"
            f"- 发件人: {frm}\n"
            f"- 收件人: {to_}\n"
            f"- 时间: {dt}\n"
            f"{seen_line}"
            f"{asum_line}"
            f"- 正文摘录:\n{body or '（无正文）'}"
        )
    return "\n\n---\n\n".join(parts)


def _run_brief_llm_and_save(
    conn: Any,
    cfg: Any,
    rows: list[dict[str, Any]],
    *,
    max_body_each: int,
    mode: str,
    mail_filter: str | None,
    resolve_ai_config_fn: Callable[[Any, Any], dict[str, Any]],
    make_client_fn: Callable[[str, str], Any],
    augment_prompt_fn: Callable[[str], str],
    kv_get_fn: Callable[[Any, str], str | None],
    kv_set_fn: Callable[[Any, str, str], None],
    key_brief_prompt: str,
    key_brief_last: str,
    key_brief_at: str,
    key_brief_count: str,
    default_brief_prompt: str,
) -> dict[str, Any]:
    if not rows:
        return {"ok": False, "error": "没有可用于简报的邮件", "mode": mode}
    conf = resolve_ai_config_fn(conn, cfg)
    if not conf["api_key"]:
        return {"ok": False, "error": "未配置 AI_API_KEY（请在 .env 中设置）", "mode": mode}

    mbe = max(200, min(16000, int(max_body_each)))
    user_blob = _build_brief_user_blob(rows, max_body_each=mbe)
    brief_prompt = resolve_brief_system_prompt(
        conn,
        kv_get_fn=kv_get_fn,
        key_brief_prompt=key_brief_prompt,
        default_brief_prompt=default_brief_prompt,
    )
    system_prompt = augment_prompt_fn(brief_prompt)
    client = make_client_fn(conf["api_key"], conf["base_url"])
    try:
        resp = client.chat.completions.create(
            model=conf["model"],
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"以下共 {len(rows)} 封邮件，请生成一份合并简报：\n\n{user_blob}"},
            ],
        )
        text = (resp.choices[0].message.content or "").strip()
    except Exception as e:
        return {"ok": False, "error": str(e), "mode": mode}

    now = datetime.now(SYDNEY_TZ).strftime("%Y-%m-%d %H:%M Australia/Sydney")
    # region agent log
    _debug_log(
        "H4",
        "app/services/brief_service.py:_run_brief_llm_and_save",
        "brief_before_kv_commit",
        {"pid": os.getpid(), "rows_count": len(rows), "mode": mode, "mail_filter": mail_filter or ""},
    )
    # endregion
    last_exc: Exception | None = None
    for attempt in range(1, 4):
        try:
            kv_set_fn(conn, key_brief_last, text)
            kv_set_fn(conn, key_brief_at, now)
            kv_set_fn(conn, key_brief_count, str(len(rows)))
            conn.commit()
            last_exc = None
            if attempt > 1:
                # region agent log
                _debug_log(
                    "H4",
                    "app/services/brief_service.py:_run_brief_llm_and_save",
                    "brief_kv_commit_retry_succeeded",
                    {"pid": os.getpid(), "attempt": attempt},
                    run_id="post-fix",
                )
                # endregion
            break
        except sqlite3.OperationalError as exc:
            if "database is locked" not in str(exc).lower():
                raise
            last_exc = exc
            try:
                conn.rollback()
            except Exception:
                pass
            # region agent log
            _debug_log(
                "H4",
                "app/services/brief_service.py:_run_brief_llm_and_save",
                "brief_kv_commit_retry_locked",
                {"pid": os.getpid(), "attempt": attempt, "exc": str(exc)},
                run_id="post-fix",
            )
            # endregion
        except Exception:
            raise
    if last_exc is not None:
        # region agent log
        _debug_log(
            "H4",
            "app/services/brief_service.py:_run_brief_llm_and_save",
            "brief_kv_commit_failed",
            {"pid": os.getpid(), "exc_type": last_exc.__class__.__name__, "exc": str(last_exc)},
            run_id="post-fix",
        )
        # endregion
        raise last_exc
    # region agent log
    _debug_log(
        "H4",
        "app/services/brief_service.py:_run_brief_llm_and_save",
        "brief_kv_commit_succeeded",
        {"pid": os.getpid(), "rows_count": len(rows), "mode": mode},
    )
    # endregion
    custom_brief_sys = bool((kv_get_fn(conn, key_brief_prompt) or "").strip())
    email_ids = [int(r["id"]) for r in rows if r.get("id") is not None]
    out: dict[str, Any] = {
        "ok": True,
        "brief": text,
        "used_count": len(rows),
        "email_ids": email_ids,
        "last_brief_at": now,
        "mode": mode,
        "brief_system_prompt_source": "dashboard_kv" if custom_brief_sys else "default_builtin",
    }
    if mail_filter is not None:
        out["mail_filter"] = mail_filter
    return out


def run_email_brief(
    conn: Any,
    cfg: Any,
    *,
    limit: int,
    max_body_each: int,
    mail_filter: str,
    resolve_ai_config_fn: Callable[[Any, Any], dict[str, Any]],
    make_client_fn: Callable[[str, str], Any],
    augment_prompt_fn: Callable[[str], str],
    kv_get_fn: Callable[[Any, str], str | None],
    kv_set_fn: Callable[[Any, str, str], None],
    key_brief_prompt: str,
    key_brief_last: str,
    key_brief_at: str,
    key_brief_count: str,
    default_brief_prompt: str,
) -> dict[str, Any]:
    lim = max(1, min(30, int(limit)))
    mf = (mail_filter or "all").strip().lower()
    if mf not in ("all", "unread", "read"):
        mf = "all"
    if mf == "unread":
        where = "WHERE COALESCE(imap_seen, 0) = 0"
    elif mf == "read":
        where = "WHERE COALESCE(imap_seen, 0) != 0"
    else:
        where = ""
    cur = conn.execute(
        f"""
        SELECT id, subject, from_addr, from_display, to_addrs, date_iso, fetched_at,
               body_text, ai_summary, imap_seen
        FROM emails
        {where}
        ORDER BY fetched_at DESC
        LIMIT ?
        """,
        (lim,),
    )
    rows = [dict(r) for r in cur.fetchall()]
    if not rows:
        if mf == "unread":
            err = "本地库中没有未读邮件（无 imap_seen=0 的记录）。"
            ah = "请明确告知用户：当前本地库没有未读邮件，无法生成未读简报；不要编造邮件或简报。可提示用户先「抓取未读」、或确认邮件是否已全部标为已读。"
        elif mf == "read":
            err = "本地库中没有已读邮件（无 imap_seen≠0 的记录）。"
            ah = "请明确告知用户：当前没有已读邮件可供该筛选条件下的简报，不要编造内容。"
        else:
            err = "数据库中暂无邮件。"
            ah = "请明确告知用户：本地库尚无邮件，可先配置 IMAP 并抓取；不要编造简报。"
        return {"ok": False, "error": err, "mode": "recent_db", "mail_filter": mf, "assistant_hint": ah}
    return _run_brief_llm_and_save(
        conn,
        cfg,
        rows,
        max_body_each=max_body_each,
        mode="recent_db",
        mail_filter=mf,
        resolve_ai_config_fn=resolve_ai_config_fn,
        make_client_fn=make_client_fn,
        augment_prompt_fn=augment_prompt_fn,
        kv_get_fn=kv_get_fn,
        kv_set_fn=kv_set_fn,
        key_brief_prompt=key_brief_prompt,
        key_brief_last=key_brief_last,
        key_brief_at=key_brief_at,
        key_brief_count=key_brief_count,
        default_brief_prompt=default_brief_prompt,
    )


def run_email_brief_from_imap_unread(
    conn: Any,
    cfg: Any,
    *,
    max_emails: int,
    max_body_each: int,
    resolve_ai_config_fn: Callable[[Any, Any], dict[str, Any]],
    make_client_fn: Callable[[str, str], Any],
    augment_prompt_fn: Callable[[str], str],
    kv_get_fn: Callable[[Any, str], str | None],
    kv_set_fn: Callable[[Any, str, str], None],
    key_brief_prompt: str,
    key_brief_last: str,
    key_brief_at: str,
    key_brief_count: str,
    default_brief_prompt: str,
) -> dict[str, Any]:
    meta = load_imap_unseen_for_brief(conn, max_emails=max_emails)
    if not meta.get("ok"):
        return {
            "ok": False,
            "error": meta.get("error", "IMAP 未读拉取失败"),
            "detail": meta.get("detail"),
            "mode": "imap_unread",
            "assistant_hint": "请如实说明无法从邮箱拉取未读（未配置 IMAP、网络或登录失败等），不要编造简报。可建议用户检查 .env 中的 IMAP 配置。",
        }
    rows = meta.get("rows") or []
    if not rows:
        return {
            "ok": False,
            "error": meta.get("message") or "当前 IMAP 文件夹中没有未读邮件",
            "mode": "imap_unread",
            "unread_count": 0,
            "assistant_hint": "请明确告知用户：当前邮箱（配置的 IMAP 文件夹）里没有未读邮件，或未能成功入库；不要编造邮件或简报。可说明这与「本地库未读」可能不一致，若需可改用本地未读简报。",
        }
    return _run_brief_llm_and_save(
        conn,
        cfg,
        rows,
        max_body_each=max_body_each,
        mode="imap_unread",
        mail_filter=None,
        resolve_ai_config_fn=resolve_ai_config_fn,
        make_client_fn=make_client_fn,
        augment_prompt_fn=augment_prompt_fn,
        kv_get_fn=kv_get_fn,
        kv_set_fn=kv_set_fn,
        key_brief_prompt=key_brief_prompt,
        key_brief_last=key_brief_last,
        key_brief_at=key_brief_at,
        key_brief_count=key_brief_count,
        default_brief_prompt=default_brief_prompt,
    )
