import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Generator


SCHEMA = """
CREATE TABLE IF NOT EXISTS emails (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    folder TEXT NOT NULL,
    uid TEXT NOT NULL,
    message_id TEXT,
    subject TEXT,
    from_addr TEXT,
    date_iso TEXT,
    body_text TEXT,
    fetched_at TEXT DEFAULT (datetime('now')),
    UNIQUE(folder, uid)
);
CREATE INDEX IF NOT EXISTS idx_emails_fetched ON emails(fetched_at DESC);

CREATE TABLE IF NOT EXISTS app_kv (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _migrate(conn: sqlite3.Connection) -> None:
    """为旧库补充列（发件人展示名、收件人、抄送，便于展示与喂 AI）。"""
    cols = {row[1] for row in conn.execute("PRAGMA table_info(emails)")}
    alters = []
    if "from_display" not in cols:
        alters.append("ALTER TABLE emails ADD COLUMN from_display TEXT")
    if "to_addrs" not in cols:
        alters.append("ALTER TABLE emails ADD COLUMN to_addrs TEXT")
    if "cc_addrs" not in cols:
        alters.append("ALTER TABLE emails ADD COLUMN cc_addrs TEXT")
    if "ai_summary" not in cols:
        alters.append("ALTER TABLE emails ADD COLUMN ai_summary TEXT")
    for sql in alters:
        conn.execute(sql)


def init_db(db_path: Path) -> None:
    """创建/迁移表；若文件被清空、损坏或非 SQLite，删除后重建一次。"""
    db_path.parent.mkdir(parents=True, exist_ok=True)

    def _apply() -> None:
        with sqlite3.connect(db_path) as conn:
            conn.executescript(SCHEMA)
            _migrate(conn)
            conn.commit()

    try:
        _apply()
    except sqlite3.Error:
        if db_path.is_file():
            try:
                db_path.unlink()
            except OSError:
                pass
        _apply()


@contextmanager
def get_conn(db_path: Path) -> Generator[sqlite3.Connection, None, None]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def insert_email(
    conn: sqlite3.Connection,
    *,
    folder: str,
    uid: str,
    message_id: str | None,
    subject: str | None,
    from_addr: str | None,
    from_display: str | None,
    to_addrs: str | None,
    cc_addrs: str | None,
    date_iso: str | None,
    body_text: str | None,
) -> bool:
    """Returns True if inserted, False if duplicate."""
    try:
        conn.execute(
            """
            INSERT INTO emails (
                folder, uid, message_id, subject, from_addr, from_display,
                to_addrs, cc_addrs, date_iso, body_text
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                folder,
                uid,
                message_id,
                subject,
                from_addr,
                from_display,
                to_addrs,
                cc_addrs,
                date_iso,
                body_text,
            ),
        )
        return True
    except sqlite3.IntegrityError:
        return False


def list_emails(conn: sqlite3.Connection, limit: int = 100) -> list[dict[str, Any]]:
    cur = conn.execute(
        """
        SELECT id, folder, uid, message_id, subject,
               from_addr, from_display, to_addrs, cc_addrs, date_iso,
               substr(body_text, 1, 500) AS body_preview,
               substr(ai_summary, 1, 160) AS ai_summary_preview,
               fetched_at
        FROM emails
        ORDER BY fetched_at DESC
        LIMIT ?
        """,
        (limit,),
    )
    return [dict(row) for row in cur.fetchall()]


def get_email_by_id(conn: sqlite3.Connection, email_id: int) -> dict[str, Any] | None:
    cur = conn.execute(
        """
        SELECT id, folder, uid, message_id, subject, from_addr, from_display,
               to_addrs, cc_addrs, date_iso, body_text, ai_summary, fetched_at
        FROM emails
        WHERE id = ?
        """,
        (email_id,),
    )
    row = cur.fetchone()
    return dict(row) if row else None


def get_email_by_folder_uid(
    conn: sqlite3.Connection, folder: str, uid: str
) -> dict[str, Any] | None:
    cur = conn.execute(
        """
        SELECT id, folder, uid, message_id, subject, from_addr, from_display,
               to_addrs, cc_addrs, date_iso, body_text, ai_summary, fetched_at
        FROM emails
        WHERE folder = ? AND uid = ?
        """,
        (folder, uid),
    )
    row = cur.fetchone()
    return dict(row) if row else None


def kv_get(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM app_kv WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


def kv_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT OR REPLACE INTO app_kv (key, value) VALUES (?, ?)", (key, value))


def format_ai_context(row: dict[str, Any]) -> str:
    """固定键名、便于 LLM 消费的纯文本块（与网页「复制给 AI」一致）。"""
    lines = [
        "--- email_meta ---",
        f"id: {row.get('id')}",
        f"subject: {row.get('subject') or ''}",
        f"from_display: {row.get('from_display') or row.get('from_addr') or ''}",
        f"from_addr: {row.get('from_addr') or ''}",
        f"to: {row.get('to_addrs') or ''}",
        f"cc: {row.get('cc_addrs') or ''}",
        f"date_iso: {row.get('date_iso') or ''}",
        f"message_id: {row.get('message_id') or ''}",
        f"folder: {row.get('folder') or ''}",
        f"imap_uid: {row.get('uid') or ''}",
        f"fetched_at: {row.get('fetched_at') or ''}",
        "--- body ---",
        row.get("body_text") or "",
    ]
    return "\n".join(lines)
