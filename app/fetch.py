import socket
import sqlite3
import json
import os
import time
from datetime import timezone
from typing import Any

from imap_tools import AND, MailBox

from app.tzutil import SYDNEY_TZ
from imap_tools.errors import MailboxLoginError

from app.config import settings
from app.db import get_conn, get_email_by_folder_uid, insert_email
from app.html_clean import extract_body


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


def _msg_date_iso(msg) -> str | None:
    if msg.date is None:
        return None
    try:
        dt = msg.date
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        dt = dt.astimezone(SYDNEY_TZ)
        return dt.isoformat()
    except Exception:
        return None


def _body_text(msg) -> str:
    """第一层 msg.text；空则第二层 msg.html + BeautifulSoup（含图片 alt 占位）。"""
    return extract_body(text=msg.text, html=msg.html)


def _message_id(msg) -> str | None:
    t = msg.headers.get("message-id")
    if not t:
        return None
    return t[0] if isinstance(t, tuple) else str(t)


def _from_display(msg) -> str:
    if msg.from_values:
        return msg.from_values.full
    return msg.from_ or ""


def _join_emails(addrs: tuple[str, ...]) -> str | None:
    if not addrs:
        return None
    return ", ".join(addrs)


def fetch_unread() -> dict[str, Any]:
    """抓取未读邮件；需配置 IMAP。返回统计与错误信息。"""
    if not settings.imap_host or not settings.imap_user:
        return {
            "ok": False,
            "error": "未配置 IMAP：请在 .env 中设置 IMAP_HOST、IMAP_USER、IMAP_PASSWORD",
            "fetched": 0,
            "skipped": 0,
        }

    fetched = 0
    skipped = 0
    processed = 0
    fetch_limit = max(1, int(settings.imap_fetch_limit))
    errors: list[str] = []

    try:
        mailbox_cm = MailBox(settings.imap_host, port=settings.imap_port).login(
            settings.imap_user, settings.imap_password
        )
    except socket.gaierror as e:
        return {
            "ok": False,
            "error": (
                "无法解析 IMAP 服务器域名（DNS）。请检查 .env 里 IMAP_HOST 是否写对、"
                "是否为纯主机名（不要加 https://）、网络是否正常。"
            ),
            "detail": f"{e} host={settings.imap_host!r}",
            "fetched": 0,
            "skipped": 0,
            "errors": [],
        }
    except OSError as e:
        return {
            "ok": False,
            "error": "连接 IMAP 服务器失败（网络或端口被拦）。请检查 IMAP_HOST、IMAP_PORT、防火墙与代理。",
            "detail": str(e),
            "fetched": 0,
            "skipped": 0,
            "errors": [],
        }
    except MailboxLoginError as e:
        return {
            "ok": False,
            "error": "IMAP 登录失败。请检查 IMAP_USER、IMAP_PASSWORD（多为邮箱「授权码」而非登录密码）。",
            "detail": str(e),
            "fetched": 0,
            "skipped": 0,
            "errors": [],
        }

    with mailbox_cm as mailbox:
        mailbox.folder.set(settings.imap_folder)
        with get_conn(settings.db_path) as conn:
            tx_start = time.time()
            # region agent log
            _debug_log(
                "H3",
                "app/fetch.py:fetch_unread",
                "fetch_unread_db_write_started",
                {"pid": os.getpid(), "folder": settings.imap_folder},
            )
            # endregion
            for msg in mailbox.fetch(
                AND(seen=False),
                mark_seen=settings.imap_mark_seen,
                limit=fetch_limit,
            ):
                processed += 1
                uid = msg.uid
                if not uid:
                    errors.append("missing uid on a message; skipped")
                    continue
                uid_s = str(uid)
                try:
                    mid = _message_id(msg)
                    subject = msg.subject or ""
                    from_addr = msg.from_ or ""
                    fd = _from_display(msg)
                    to_addrs = _join_emails(msg.to)
                    cc_addrs = _join_emails(msg.cc)
                    date_iso = _msg_date_iso(msg)
                    body = _body_text(msg)
                    if insert_email(
                        conn,
                        folder=settings.imap_folder,
                        uid=uid_s,
                        message_id=mid,
                        subject=subject,
                        from_addr=from_addr,
                        from_display=fd,
                        to_addrs=to_addrs,
                        cc_addrs=cc_addrs,
                        date_iso=date_iso,
                        body_text=body,
                        imap_seen=1 if settings.imap_mark_seen else 0,
                    ):
                        conn.commit()
                        fetched += 1
                    else:
                        skipped += 1
                except sqlite3.OperationalError as e:
                    if "database is locked" in str(e).lower():
                        try:
                            conn.rollback()
                        except Exception:
                            pass
                        # region agent log
                        _debug_log(
                            "H3",
                            "app/fetch.py:fetch_unread",
                            "fetch_unread_insert_locked",
                            {"pid": os.getpid(), "uid": uid_s},
                            run_id="post-fix",
                        )
                        # endregion
                        errors.append(f"uid={uid_s}: database is locked")
                        continue
                    errors.append(f"uid={uid_s}: {e!s}")
                except Exception as e:
                    errors.append(f"uid={uid_s}: {e!s}")
            # region agent log
            _debug_log(
                "H3",
                "app/fetch.py:fetch_unread",
                "fetch_unread_db_write_committed",
                {
                    "pid": os.getpid(),
                    "fetched": fetched,
                    "skipped": skipped,
                    "processed": processed,
                    "limit": fetch_limit,
                    "duration_ms": int((time.time() - tx_start) * 1000),
                },
            )
            # endregion

    out: dict[str, Any] = {
        "ok": True,
        "fetched": fetched,
        "skipped": skipped,
        "errors": errors,
        "limit": fetch_limit,
        "truncated": processed >= fetch_limit,
    }
    if errors:
        out["ok"] = False
    return out


def _ensure_msg_in_db(conn: sqlite3.Connection, msg) -> dict[str, Any] | None:
    """将单封 IMAP 消息写入库（若已存在则跳过插入），返回含正文的完整行。"""
    uid = msg.uid
    if not uid:
        return None
    uid_s = str(uid)
    folder = settings.imap_folder
    existing = get_email_by_folder_uid(conn, folder, uid_s)
    if existing:
        return dict(existing)
    mid = _message_id(msg)
    subject = msg.subject or ""
    from_addr = msg.from_ or ""
    fd = _from_display(msg)
    to_addrs = _join_emails(msg.to)
    cc_addrs = _join_emails(msg.cc)
    date_iso = _msg_date_iso(msg)
    body = _body_text(msg)
    insert_email(
        conn,
        folder=folder,
        uid=uid_s,
        message_id=mid,
        subject=subject,
        from_addr=from_addr,
        from_display=fd,
        to_addrs=to_addrs,
        cc_addrs=cc_addrs,
        date_iso=date_iso,
        body_text=body,
        imap_seen=0,
    )
    conn.commit()
    row = get_email_by_folder_uid(conn, folder, uid_s)
    return dict(row) if row else None


def load_imap_unseen_for_brief(conn: sqlite3.Connection, *, max_emails: int = 30) -> dict[str, Any]:
    """
    从当前 IMAP 文件夹拉取未读邮件（mark_seen=False，不标记已读），保证写入本地库并返回行列表。
    顺序为信箱中从新到旧（reverse=True），最多 max_emails 封。
    """
    if not settings.imap_host or not settings.imap_user:
        return {
            "ok": False,
            "error": "未配置 IMAP：请在 .env 中设置 IMAP_HOST、IMAP_USER、IMAP_PASSWORD",
            "rows": [],
        }

    cap = max(1, min(30, int(max_emails)))
    rows: list[dict[str, Any]] = []

    try:
        mailbox_cm = MailBox(settings.imap_host, port=settings.imap_port).login(
            settings.imap_user, settings.imap_password
        )
    except socket.gaierror as e:
        return {
            "ok": False,
            "error": "无法解析 IMAP 服务器域名（DNS）。",
            "detail": f"{e} host={settings.imap_host!r}",
            "rows": [],
        }
    except OSError as e:
        return {
            "ok": False,
            "error": "连接 IMAP 服务器失败。",
            "detail": str(e),
            "rows": [],
        }
    except MailboxLoginError as e:
        return {
            "ok": False,
            "error": "IMAP 登录失败。",
            "detail": str(e),
            "rows": [],
        }

    with mailbox_cm as mailbox:
        mailbox.folder.set(settings.imap_folder)
        try:
            for msg in mailbox.fetch(
                AND(seen=False),
                mark_seen=False,
                reverse=True,
                limit=cap,
            ):
                row = _ensure_msg_in_db(conn, msg)
                if row:
                    rows.append(row)
        except Exception as e:
            return {"ok": False, "error": f"IMAP 拉取未读失败: {e}", "rows": rows}

    if not rows:
        return {
            "ok": True,
            "message": "当前邮箱中没有未读邮件（或均未成功入库）。",
            "rows": [],
            "unread_count": 0,
        }

    return {"ok": True, "rows": rows, "unread_count": len(rows)}
