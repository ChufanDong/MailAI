"""单封 AI 摘要成功后：在 IMAP 上标记已读，并可移入归档文件夹（与 Gmail/邮箱同步）。"""
from __future__ import annotations

import socket
import sqlite3
from typing import Any

from imap_tools import MailBox, MailMessageFlags
from imap_tools.errors import MailboxLoginError

from app.config import settings
from app.db import get_email_by_id, get_email_read_state_rows_by_ids


def mark_read_and_archive_after_ai(conn: sqlite3.Connection, email_id: int) -> dict[str, Any]:
    """
    将对应邮件在服务器上标为已读；若配置了 IMAP_ARCHIVE_FOLDER 则移动到该文件夹并更新本地 folder。
    未配置 IMAP 或缺少 folder/uid 时跳过（不视为错误）。
    """
    if not settings.imap_host or not settings.imap_user:
        return {"ok": True, "skipped": True, "reason": "imap_not_configured"}

    row = get_email_by_id(conn, email_id)
    if not row:
        return {"ok": False, "error": "邮件不存在"}

    folder = (row.get("folder") or "").strip()
    uid_raw = row.get("uid")
    if not folder or uid_raw is None or str(uid_raw).strip() == "":
        return {"ok": True, "skipped": True, "reason": "no_folder_or_uid"}

    try:
        uid_s = str(int(str(uid_raw).strip()))
    except ValueError:
        return {"ok": False, "error": "无效 IMAP UID"}

    try:
        mailbox_cm = MailBox(settings.imap_host, port=settings.imap_port).login(
            settings.imap_user, settings.imap_password
        )
    except (socket.gaierror, OSError, MailboxLoginError) as e:
        return {"ok": False, "error": f"IMAP 连接/登录失败: {e}"}

    dest = (settings.imap_archive_folder or "").strip()

    with mailbox_cm as mailbox:
        try:
            mailbox.folder.set(folder)
        except Exception as e:
            return {"ok": False, "error": f"无法选择文件夹 {folder!r}: {e}"}

        try:
            mailbox.flag([uid_s], MailMessageFlags.SEEN, True)
        except Exception as e:
            return {"ok": False, "error": f"标记已读失败: {e}"}

        new_folder = folder
        archived = 0
        if dest:
            try:
                mailbox.move([uid_s], dest)
                new_folder = dest
                archived = 1
            except Exception as e:
                conn.execute(
                    "UPDATE emails SET imap_seen = 1 WHERE id = ?",
                    (email_id,),
                )
                conn.commit()
                return {
                    "ok": True,
                    "warning": f"已标已读，但归档失败（可检查 IMAP_ARCHIVE_FOLDER 名称）: {e}",
                    "imap_seen": 1,
                }
        conn.execute(
            "UPDATE emails SET imap_seen = 1, archived = ?, folder = ? WHERE id = ?",
            (archived, new_folder, email_id),
        )
        conn.commit()

    return {"ok": True, "imap_seen": 1, "folder": new_folder, "archived": bool(archived)}


def apply_email_read_state(conn: sqlite3.Connection, email_id: int, read: bool) -> dict[str, Any]:
    """
    手动设置本地 imap_seen，并尽量在 IMAP 上同步 \\Seen（与邮箱/Gmail 一致）。
    read=True → 已读；read=False → 未读。
    """
    row = get_email_by_id(conn, email_id)
    if not row:
        return {"ok": False, "error": "邮件不存在"}

    seen_int = 1 if read else 0
    conn.execute("UPDATE emails SET imap_seen = ? WHERE id = ?", (seen_int, email_id))
    conn.commit()

    imap = _imap_sync_seen_flag(row, read)
    return {
        "ok": True,
        "email_id": email_id,
        "imap_seen": seen_int,
        "imap": imap,
    }


def _imap_sync_seen_flag(row: dict[str, Any], read: bool) -> dict[str, Any]:
    """在服务器上设置 \\Seen；未配置 IMAP 或缺少 folder/uid 时跳过。"""
    if not settings.imap_host or not settings.imap_user:
        return {"ok": True, "skipped": True, "reason": "imap_not_configured"}

    folder = (row.get("folder") or "").strip()
    uid_raw = row.get("uid")
    if not folder or uid_raw is None or str(uid_raw).strip() == "":
        return {"ok": True, "skipped": True, "reason": "no_folder_or_uid"}

    try:
        uid_s = str(int(str(uid_raw).strip()))
    except ValueError:
        return {"ok": False, "error": "无效 IMAP UID"}

    try:
        mailbox_cm = MailBox(settings.imap_host, port=settings.imap_port).login(
            settings.imap_user, settings.imap_password
        )
    except (socket.gaierror, OSError, MailboxLoginError) as e:
        return {"ok": False, "error": f"IMAP 连接/登录失败: {e}"}

    with mailbox_cm as mailbox:
        try:
            mailbox.folder.set(folder)
        except Exception as e:
            return {"ok": False, "error": f"无法选择文件夹 {folder!r}: {e}"}
        try:
            mailbox.flag([uid_s], MailMessageFlags.SEEN, read)
        except Exception as e:
            return {"ok": False, "error": f"同步 IMAP 已读状态失败: {e}"}

    return {"ok": True, "synced": True, "seen": read}


def apply_emails_read_state_bulk(
    conn: sqlite3.Connection, email_ids: list[int], read: bool
) -> dict[str, Any]:
    """
    批量标记已读/未读：本地一次事务；IMAP 仅建立一次连接，按文件夹合并 UID 后各调用一次 flag。
    （避免对每封邮件重复登录 IMAP，否则全选几十封会极慢。）
    """
    ids = list(dict.fromkeys(email_ids))
    rows = get_email_read_state_rows_by_ids(conn, ids)
    seen_int = 1 if read else 0
    missing = [i for i in ids if i not in rows]

    for eid in rows:
        conn.execute(
            "UPDATE emails SET imap_seen = ? WHERE id = ?",
            (seen_int, eid),
        )
    conn.commit()

    errors = [{"id": eid, "error": "邮件不存在"} for eid in missing]

    imap_meta: dict[str, Any] = {}
    if not settings.imap_host or not settings.imap_user:
        imap_meta = {"skipped": True, "reason": "imap_not_configured"}
        return {
            "ok": len(errors) == 0,
            "read": read,
            "updated": len(rows),
            "errors": errors,
            "imap": imap_meta,
        }

    by_folder: dict[str, list[str]] = {}
    for _eid, row in rows.items():
        folder = (row.get("folder") or "").strip()
        uid_raw = row.get("uid")
        if not folder or uid_raw is None or str(uid_raw).strip() == "":
            continue
        try:
            uid_s = str(int(str(uid_raw).strip()))
        except ValueError:
            continue
        by_folder.setdefault(folder, []).append(uid_s)

    for folder in by_folder:
        by_folder[folder] = list(dict.fromkeys(by_folder[folder]))

    if not by_folder:
        imap_meta = {"skipped": True, "reason": "no_folder_or_uid"}
        return {
            "ok": len(errors) == 0,
            "read": read,
            "updated": len(rows),
            "errors": errors,
            "imap": imap_meta,
        }

    imap_errors: list[dict[str, str]] = []
    try:
        mailbox_cm = MailBox(settings.imap_host, port=settings.imap_port).login(
            settings.imap_user, settings.imap_password
        )
    except (socket.gaierror, OSError, MailboxLoginError) as e:
        imap_meta = {"error": f"IMAP 连接/登录失败: {e}"}
        return {
            "ok": len(errors) == 0,
            "read": read,
            "updated": len(rows),
            "errors": errors,
            "imap": imap_meta,
        }

    synced_folders = 0
    with mailbox_cm as mailbox:
        for folder, uids in by_folder.items():
            try:
                mailbox.folder.set(folder)
                mailbox.flag(uids, MailMessageFlags.SEEN, read)
                synced_folders += 1
            except Exception as e:
                imap_errors.append({"folder": folder, "error": str(e)})

    imap_meta = {
        "synced": True,
        "folders": synced_folders,
        "uids_total": sum(len(u) for u in by_folder.values()),
    }
    if imap_errors:
        imap_meta["folder_errors"] = imap_errors

    return {
        "ok": len(errors) == 0,
        "read": read,
        "updated": len(rows),
        "errors": errors,
        "imap": imap_meta,
    }
