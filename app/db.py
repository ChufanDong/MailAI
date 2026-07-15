import sqlite3
import os
import threading
import time
import json
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Generator

from app.tzutil import now_sydney_iso

SQLITE_CONNECT_TIMEOUT_SECONDS = 15.0
SQLITE_BUSY_TIMEOUT_MS = 8000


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


SCHEMA = """
CREATE TABLE IF NOT EXISTS emails (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    folder TEXT NOT NULL,
    uid TEXT NOT NULL,
    message_id TEXT,
    subject TEXT,
    from_addr TEXT,
    from_display TEXT,
    to_addrs TEXT,
    cc_addrs TEXT,
    date_iso TEXT,
    body_text TEXT,
    ai_summary TEXT,
    imap_seen INTEGER NOT NULL DEFAULT 0,
    archived INTEGER NOT NULL DEFAULT 0,
    fetched_at TEXT,
    UNIQUE(folder, uid)
);
CREATE INDEX IF NOT EXISTS idx_emails_fetched ON emails(fetched_at DESC);

CREATE TABLE IF NOT EXISTS app_kv (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_preferences (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    value_type TEXT NOT NULL DEFAULT 'json',
    source TEXT NOT NULL DEFAULT 'explicit_user_feedback',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS contact_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contact TEXT NOT NULL UNIQUE,
    importance INTEGER NOT NULL DEFAULT 0,
    notes TEXT,
    tags_json TEXT,
    source TEXT NOT NULL DEFAULT 'explicit_user_feedback',
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_contact_profiles_importance ON contact_profiles(importance DESC, updated_at DESC);

CREATE TABLE IF NOT EXISTS preference_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL,
    key TEXT,
    value_json TEXT,
    source TEXT NOT NULL,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_preference_events_created ON preference_events(created_at DESC);

CREATE TABLE IF NOT EXISTS read_state_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor TEXT NOT NULL,
    source TEXT NOT NULL,
    email_id INTEGER,
    read_before INTEGER,
    read_after INTEGER,
    success INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_read_state_audit_created ON read_state_audit(created_at DESC);

CREATE TABLE IF NOT EXISTS actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email_id INTEGER,
    source_type TEXT NOT NULL,
    action_type TEXT NOT NULL,
    title TEXT NOT NULL,
    detail TEXT,
    deadline_iso TEXT,
    event_time_iso TEXT,
    owner TEXT,
    urgency_score INTEGER NOT NULL DEFAULT 1,
    confidence REAL NOT NULL DEFAULT 0.5,
    status TEXT NOT NULL DEFAULT 'open',
    metadata_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_actions_status_deadline ON actions(status, deadline_iso);
CREATE INDEX IF NOT EXISTS idx_actions_urgency ON actions(urgency_score DESC, updated_at DESC);

CREATE TABLE IF NOT EXISTS calendar_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    source_type TEXT NOT NULL,
    url TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    last_sync_at TEXT,
    last_error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS calendar_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER,
    proposal_id INTEGER,
    external_uid TEXT,
    title TEXT NOT NULL,
    detail TEXT,
    start_iso TEXT NOT NULL,
    end_iso TEXT,
    timezone TEXT,
    date_key TEXT NOT NULL,
    selected INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_calendar_events_date_key ON calendar_events(date_key, start_iso);

CREATE TABLE IF NOT EXISTS calendar_change_proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    op_type TEXT NOT NULL DEFAULT 'create',
    target_event_id INTEGER,
    action_id INTEGER,
    title TEXT NOT NULL,
    detail TEXT,
    start_iso TEXT NOT NULL,
    end_iso TEXT,
    timezone TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    reason TEXT,
    created_at TEXT NOT NULL,
    decided_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_calendar_proposals_status ON calendar_change_proposals(status, created_at DESC);

CREATE TABLE IF NOT EXISTS agent_alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_type TEXT NOT NULL,
    title TEXT NOT NULL,
    detail TEXT,
    severity TEXT NOT NULL DEFAULT 'medium',
    score REAL NOT NULL DEFAULT 0.5,
    signature TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'open',
    metadata_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_agent_alerts_status_score ON agent_alerts(status, score DESC, updated_at DESC);

CREATE TABLE IF NOT EXISTS action_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT,
    scope TEXT NOT NULL,
    goal TEXT,
    intent TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'planned',
    context_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_action_runs_scope ON action_runs(scope, created_at DESC);

CREATE TABLE IF NOT EXISTS action_run_steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    step_no INTEGER NOT NULL,
    tool_name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    error TEXT,
    retry_count INTEGER NOT NULL DEFAULT 0,
    requires_confirmation INTEGER NOT NULL DEFAULT 0,
    pending_action_id INTEGER,
    payload_json TEXT,
    result_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(run_id, step_no)
);
CREATE INDEX IF NOT EXISTS idx_action_run_steps_run ON action_run_steps(run_id, step_no ASC);

CREATE TABLE IF NOT EXISTS pending_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT,
    scope TEXT NOT NULL,
    action_type TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    arguments_json TEXT,
    state TEXT NOT NULL DEFAULT 'draft',
    selected_index INTEGER,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pending_actions_scope_state ON pending_actions(scope, state, updated_at DESC);

CREATE TABLE IF NOT EXISTS pending_action_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pending_action_id INTEGER NOT NULL,
    from_state TEXT,
    to_state TEXT NOT NULL,
    actor TEXT NOT NULL,
    note TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pending_action_logs_pending ON pending_action_logs(pending_action_id, id DESC);

CREATE TABLE IF NOT EXISTS behavior_observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT,
    event_type TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT,
    metadata_json TEXT,
    timestamp TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_behavior_observations_user_event ON behavior_observations(user_id, event_type, timestamp DESC);

CREATE TABLE IF NOT EXISTS inferred_preferences (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    confidence REAL NOT NULL DEFAULT 0.0,
    source TEXT NOT NULL DEFAULT 'behavior_inference',
    evidence_count INTEGER NOT NULL DEFAULT 0,
    last_updated TEXT NOT NULL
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
    if "imap_seen" not in cols:
        alters.append("ALTER TABLE emails ADD COLUMN imap_seen INTEGER NOT NULL DEFAULT 0")
    if "archived" not in cols:
        alters.append("ALTER TABLE emails ADD COLUMN archived INTEGER NOT NULL DEFAULT 0")
    for sql in alters:
        conn.execute(sql)
    # calendar_change_proposals 迁移（旧表缺列时补齐）
    ccols = {row[1] for row in conn.execute("PRAGMA table_info(calendar_change_proposals)")}
    if ccols:
        if "op_type" not in ccols:
            conn.execute("ALTER TABLE calendar_change_proposals ADD COLUMN op_type TEXT NOT NULL DEFAULT 'create'")
        if "target_event_id" not in ccols:
            conn.execute("ALTER TABLE calendar_change_proposals ADD COLUMN target_event_id INTEGER")
    ecols = {row[1] for row in conn.execute("PRAGMA table_info(calendar_events)")}
    if ecols and "selected" not in ecols:
        conn.execute("ALTER TABLE calendar_events ADD COLUMN selected INTEGER NOT NULL DEFAULT 0")
    run_cols = {row[1] for row in conn.execute("PRAGMA table_info(action_runs)")}
    if run_cols:
        if "user_id" not in run_cols:
            conn.execute("ALTER TABLE action_runs ADD COLUMN user_id TEXT")
        if "goal" not in run_cols:
            conn.execute("ALTER TABLE action_runs ADD COLUMN goal TEXT")
    step_cols = {row[1] for row in conn.execute("PRAGMA table_info(action_run_steps)")}
    if step_cols:
        if "error" not in step_cols:
            conn.execute("ALTER TABLE action_run_steps ADD COLUMN error TEXT")
        if "retry_count" not in step_cols:
            conn.execute("ALTER TABLE action_run_steps ADD COLUMN retry_count INTEGER NOT NULL DEFAULT 0")
        if "requires_confirmation" not in step_cols:
            conn.execute("ALTER TABLE action_run_steps ADD COLUMN requires_confirmation INTEGER NOT NULL DEFAULT 0")
        if "pending_action_id" not in step_cols:
            conn.execute("ALTER TABLE action_run_steps ADD COLUMN pending_action_id INTEGER")


def init_db(db_path: Path) -> None:
    """创建/迁移表；若文件被清空、损坏或非 SQLite，删除后重建一次。"""
    db_path.parent.mkdir(parents=True, exist_ok=True)

    def _connect(path: Path) -> sqlite3.Connection:
        conn = sqlite3.connect(path, timeout=SQLITE_CONNECT_TIMEOUT_SECONDS)
        conn.execute(f"PRAGMA busy_timeout={SQLITE_BUSY_TIMEOUT_MS}")
        jm = conn.execute("PRAGMA journal_mode=WAL").fetchone()
        conn.execute("PRAGMA synchronous=NORMAL")
        # region agent log
        _debug_log(
            "H5",
            "app/db.py:init_db._connect",
            "init_db_connection_configured",
            {
                "pid": os.getpid(),
                "db_path": str(path),
                "journal_mode": str(jm[0]) if jm else "",
                "busy_timeout_ms": SQLITE_BUSY_TIMEOUT_MS,
            },
        )
        # endregion
        return conn

    def _apply() -> None:
        with _connect(db_path) as conn:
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
    conn = sqlite3.connect(db_path, timeout=SQLITE_CONNECT_TIMEOUT_SECONDS)
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout={SQLITE_BUSY_TIMEOUT_MS}")
    jm = conn.execute("PRAGMA journal_mode=WAL").fetchone()
    conn.execute("PRAGMA synchronous=NORMAL")
    # region agent log
    _debug_log(
        "H1",
        "app/db.py:get_conn",
        "db_connection_opened",
        {
            "pid": os.getpid(),
            "thread_id": threading.get_ident(),
            "db_path": str(db_path),
            "journal_mode": str(jm[0]) if jm else "",
            "busy_timeout_ms": SQLITE_BUSY_TIMEOUT_MS,
        },
    )
    # endregion
    try:
        yield conn
    except Exception as exc:
        # region agent log
        _debug_log(
            "H1",
            "app/db.py:get_conn",
            "db_connection_body_exception",
            {
                "pid": os.getpid(),
                "thread_id": threading.get_ident(),
                "exc_type": exc.__class__.__name__,
                "exc": str(exc),
            },
        )
        # endregion
        raise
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
    imap_seen: int = 0,
    fetched_at: str | None = None,
) -> bool:
    """Returns True if inserted, False if duplicate。fetched_at 默认悉尼时刻 ISO。"""
    fa = fetched_at if fetched_at is not None else now_sydney_iso()
    try:
        conn.execute(
            """
            INSERT INTO emails (
                folder, uid, message_id, subject, from_addr, from_display,
                to_addrs, cc_addrs, date_iso, body_text, imap_seen, fetched_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                int(bool(imap_seen)),
                fa,
            ),
        )
        return True
    except sqlite3.IntegrityError:
        return False


def list_emails(
    conn: sqlite3.Connection, limit: int = 100, *, unread_only: bool = False
) -> list[dict[str, Any]]:
    lim = max(1, min(500, int(limit)))
    where = "WHERE COALESCE(imap_seen, 0) = 0" if unread_only else ""
    cur = conn.execute(
        f"""
        SELECT id, folder, uid, message_id, subject,
               from_addr, from_display, to_addrs, cc_addrs, date_iso,
               substr(body_text, 1, 500) AS body_preview,
               substr(ai_summary, 1, 160) AS ai_summary_preview,
               fetched_at, imap_seen, archived
        FROM emails
        {where}
        ORDER BY fetched_at DESC
        LIMIT ?
        """,
        (lim,),
    )
    return [dict(row) for row in cur.fetchall()]


def get_email_read_state_rows_by_ids(
    conn: sqlite3.Connection, email_ids: list[int]
) -> dict[int, dict[str, Any]]:
    """按 id 批量取 folder、uid，用于已读/未读同步（含 IMAP）。"""
    if not email_ids:
        return {}
    uniq = list(dict.fromkeys(email_ids))
    placeholders = ",".join("?" * len(uniq))
    cur = conn.execute(
        f"SELECT id, folder, uid FROM emails WHERE id IN ({placeholders})",
        uniq,
    )
    return {int(row["id"]): dict(row) for row in cur.fetchall()}


def get_email_by_id(conn: sqlite3.Connection, email_id: int) -> dict[str, Any] | None:
    cur = conn.execute(
        """
        SELECT id, folder, uid, message_id, subject, from_addr, from_display,
               to_addrs, cc_addrs, date_iso, body_text, ai_summary, fetched_at,
               imap_seen, archived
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
               to_addrs, cc_addrs, date_iso, body_text, ai_summary, fetched_at,
               imap_seen, archived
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


def upsert_user_preference(
    conn: sqlite3.Connection,
    *,
    key: str,
    value: str,
    value_type: str = "json",
    source: str = "explicit_user_feedback",
) -> None:
    now = now_sydney_iso()
    conn.execute(
        """
        INSERT INTO user_preferences (key, value, value_type, source, updated_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET
            value = excluded.value,
            value_type = excluded.value_type,
            source = excluded.source,
            updated_at = excluded.updated_at
        """,
        (key.strip(), value, value_type.strip() or "json", source.strip() or "explicit_user_feedback", now),
    )


def list_user_preferences(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    cur = conn.execute(
        """
        SELECT key, value, value_type, source, updated_at
        FROM user_preferences
        ORDER BY key ASC
        """
    )
    return [dict(r) for r in cur.fetchall()]


def add_preference_event(
    conn: sqlite3.Connection,
    *,
    event_type: str,
    key: str | None,
    value_json: str | None,
    source: str,
    actor: str,
) -> int:
    now = now_sydney_iso()
    conn.execute(
        """
        INSERT INTO preference_events (event_type, key, value_json, source, actor, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (event_type.strip(), (key or "").strip() or None, value_json, source.strip(), actor.strip(), now),
    )
    return int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])


def list_preference_events(conn: sqlite3.Connection, *, limit: int = 100) -> list[dict[str, Any]]:
    lim = max(1, min(500, int(limit)))
    cur = conn.execute(
        """
        SELECT id, event_type, key, value_json, source, actor, created_at
        FROM preference_events
        ORDER BY id DESC
        LIMIT ?
        """,
        (lim,),
    )
    return [dict(r) for r in cur.fetchall()]


def upsert_contact_profile(
    conn: sqlite3.Connection,
    *,
    contact: str,
    importance: int,
    notes: str | None = None,
    tags_json: str | None = None,
    source: str = "explicit_user_feedback",
) -> None:
    now = now_sydney_iso()
    conn.execute(
        """
        INSERT INTO contact_profiles (contact, importance, notes, tags_json, source, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(contact) DO UPDATE SET
            importance = excluded.importance,
            notes = excluded.notes,
            tags_json = excluded.tags_json,
            source = excluded.source,
            updated_at = excluded.updated_at
        """,
        (
            contact.strip(),
            max(0, min(10, int(importance))),
            notes,
            tags_json,
            source.strip() or "explicit_user_feedback",
            now,
        ),
    )


def list_contact_profiles(conn: sqlite3.Connection, *, min_importance: int = 0) -> list[dict[str, Any]]:
    cur = conn.execute(
        """
        SELECT id, contact, importance, notes, tags_json, source, updated_at
        FROM contact_profiles
        WHERE importance >= ?
        ORDER BY importance DESC, updated_at DESC
        """,
        (max(0, int(min_importance)),),
    )
    return [dict(r) for r in cur.fetchall()]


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


def add_read_state_audit(
    conn: sqlite3.Connection,
    *,
    actor: str,
    source: str,
    email_id: int | None,
    read_before: int | None,
    read_after: int | None,
    success: bool,
    error: str | None = None,
    created_at: str | None = None,
) -> None:
    ts = created_at if created_at is not None else now_sydney_iso()
    conn.execute(
        """
        INSERT INTO read_state_audit (
            actor, source, email_id, read_before, read_after, success, error, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            actor,
            source,
            email_id,
            read_before,
            read_after,
            1 if success else 0,
            error,
            ts,
        ),
    )


def list_read_state_audit(conn: sqlite3.Connection, limit: int = 100) -> list[dict[str, Any]]:
    lim = max(1, min(500, int(limit)))
    cur = conn.execute(
        """
        SELECT id, actor, source, email_id, read_before, read_after, success, error, created_at
        FROM read_state_audit
        ORDER BY id DESC
        LIMIT ?
        """,
        (lim,),
    )
    return [dict(r) for r in cur.fetchall()]


def upsert_action(
    conn: sqlite3.Connection,
    *,
    email_id: int | None,
    source_type: str,
    action_type: str,
    title: str,
    detail: str | None,
    deadline_iso: str | None,
    event_time_iso: str | None,
    owner: str | None,
    urgency_score: int,
    confidence: float,
    status: str = "open",
    metadata_json: str | None = None,
) -> int:
    now = now_sydney_iso()
    conn.execute(
        """
        INSERT INTO actions (
            email_id, source_type, action_type, title, detail,
            deadline_iso, event_time_iso, owner, urgency_score, confidence,
            status, metadata_json, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            email_id,
            source_type,
            action_type,
            title,
            detail,
            deadline_iso,
            event_time_iso,
            owner,
            max(1, min(5, int(urgency_score))),
            max(0.0, min(1.0, float(confidence))),
            status,
            metadata_json,
            now,
            now,
        ),
    )
    return int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])


def list_actions(
    conn: sqlite3.Connection,
    *,
    status: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    lim = max(1, min(500, int(limit)))
    if status:
        cur = conn.execute(
            """
            SELECT id, email_id, source_type, action_type, title, detail,
                   deadline_iso, event_time_iso, owner, urgency_score, confidence,
                   status, metadata_json, created_at, updated_at
            FROM actions
            WHERE status = ?
            ORDER BY urgency_score DESC, updated_at DESC
            LIMIT ?
            """,
            (status, lim),
        )
    else:
        cur = conn.execute(
            """
            SELECT id, email_id, source_type, action_type, title, detail,
                   deadline_iso, event_time_iso, owner, urgency_score, confidence,
                   status, metadata_json, created_at, updated_at
            FROM actions
            ORDER BY urgency_score DESC, updated_at DESC
            LIMIT ?
            """,
            (lim,),
        )
    return [dict(r) for r in cur.fetchall()]


def update_action_status(conn: sqlite3.Connection, action_id: int, status: str) -> bool:
    now = now_sydney_iso()
    cur = conn.execute(
        "UPDATE actions SET status = ?, updated_at = ? WHERE id = ?",
        (status, now, action_id),
    )
    return cur.rowcount > 0


def add_calendar_source(
    conn: sqlite3.Connection,
    *,
    name: str,
    source_type: str,
    url: str,
    enabled: bool = True,
) -> int:
    now = now_sydney_iso()
    conn.execute(
        """
        INSERT INTO calendar_sources (
            name, source_type, url, enabled, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (name.strip(), source_type.strip(), url.strip(), 1 if enabled else 0, now, now),
    )
    return int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])


def list_calendar_sources(conn: sqlite3.Connection, *, enabled_only: bool = False) -> list[dict[str, Any]]:
    if enabled_only:
        cur = conn.execute(
            """
            SELECT id, name, source_type, url, enabled, last_sync_at, last_error, created_at, updated_at
            FROM calendar_sources
            WHERE enabled = 1
            ORDER BY id DESC
            """
        )
    else:
        cur = conn.execute(
            """
            SELECT id, name, source_type, url, enabled, last_sync_at, last_error, created_at, updated_at
            FROM calendar_sources
            ORDER BY id DESC
            """
        )
    return [dict(r) for r in cur.fetchall()]


def get_calendar_source(conn: sqlite3.Connection, source_id: int) -> dict[str, Any] | None:
    cur = conn.execute(
        """
        SELECT id, name, source_type, url, enabled, last_sync_at, last_error, created_at, updated_at
        FROM calendar_sources
        WHERE id = ?
        """,
        (source_id,),
    )
    row = cur.fetchone()
    return dict(row) if row else None


def update_calendar_source_sync_status(
    conn: sqlite3.Connection,
    source_id: int,
    *,
    last_sync_at: str | None,
    last_error: str | None,
) -> None:
    now = now_sydney_iso()
    conn.execute(
        """
        UPDATE calendar_sources
        SET last_sync_at = ?, last_error = ?, updated_at = ?
        WHERE id = ?
        """,
        (last_sync_at, last_error, now, source_id),
    )


def clear_calendar_events_for_source(conn: sqlite3.Connection, source_id: int) -> None:
    conn.execute("DELETE FROM calendar_events WHERE source_id = ?", (source_id,))


def add_calendar_event(
    conn: sqlite3.Connection,
    *,
    source_id: int | None,
    proposal_id: int | None,
    external_uid: str | None,
    title: str,
    detail: str | None,
    start_iso: str,
    end_iso: str | None,
    timezone: str | None,
    date_key: str,
    selected: int = 0,
) -> int:
    now = now_sydney_iso()
    conn.execute(
        """
        INSERT INTO calendar_events (
            source_id, proposal_id, external_uid, title, detail,
            start_iso, end_iso, timezone, date_key, selected, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            source_id,
            proposal_id,
            external_uid,
            title,
            detail,
            start_iso,
            end_iso,
            timezone,
            date_key,
            1 if int(selected) == 1 else 0,
            now,
            now,
        ),
    )
    return int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])


def list_calendar_events(
    conn: sqlite3.Connection,
    *,
    date_key: str | None = None,
    limit: int = 500,
) -> list[dict[str, Any]]:
    lim = max(1, min(1000, int(limit)))
    if date_key:
        cur = conn.execute(
            """
            SELECT id, source_id, proposal_id, external_uid, title, detail,
                   start_iso, end_iso, timezone, date_key, selected, created_at, updated_at
            FROM calendar_events
            WHERE date_key = ?
            ORDER BY start_iso ASC, id ASC
            LIMIT ?
            """,
            (date_key, lim),
        )
    else:
        cur = conn.execute(
            """
            SELECT id, source_id, proposal_id, external_uid, title, detail,
                   start_iso, end_iso, timezone, date_key, selected, created_at, updated_at
            FROM calendar_events
            ORDER BY start_iso ASC, id ASC
            LIMIT ?
            """,
            (lim,),
        )
    return [dict(r) for r in cur.fetchall()]


def delete_calendar_event(conn: sqlite3.Connection, event_id: int) -> bool:
    cur = conn.execute("DELETE FROM calendar_events WHERE id = ?", (event_id,))
    return cur.rowcount > 0


def add_calendar_change_proposal(
    conn: sqlite3.Connection,
    *,
    action_id: int | None,
    title: str,
    detail: str | None,
    start_iso: str,
    end_iso: str | None,
    timezone: str | None,
    reason: str | None,
    op_type: str = "create",
    target_event_id: int | None = None,
) -> int:
    now = now_sydney_iso()
    conn.execute(
        """
        INSERT INTO calendar_change_proposals (
            op_type, target_event_id, action_id, title, detail, start_iso, end_iso, timezone, status, reason, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
        """,
        (op_type, target_event_id, action_id, title, detail, start_iso, end_iso, timezone, reason, now),
    )
    return int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])


def list_calendar_change_proposals(
    conn: sqlite3.Connection,
    *,
    status: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    lim = max(1, min(1000, int(limit)))
    if status:
        cur = conn.execute(
            """
            SELECT id, action_id, title, detail, start_iso, end_iso, timezone, status, reason, created_at, decided_at
            , op_type, target_event_id
            FROM calendar_change_proposals
            WHERE status = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (status, lim),
        )
    else:
        cur = conn.execute(
            """
            SELECT id, action_id, title, detail, start_iso, end_iso, timezone, status, reason, created_at, decided_at
            , op_type, target_event_id
            FROM calendar_change_proposals
            ORDER BY id DESC
            LIMIT ?
            """,
            (lim,),
        )
    return [dict(r) for r in cur.fetchall()]


def get_calendar_change_proposal(conn: sqlite3.Connection, proposal_id: int) -> dict[str, Any] | None:
    cur = conn.execute(
        """
        SELECT id, action_id, title, detail, start_iso, end_iso, timezone, status, reason, created_at, decided_at
        , op_type, target_event_id
        FROM calendar_change_proposals
        WHERE id = ?
        """,
        (proposal_id,),
    )
    row = cur.fetchone()
    return dict(row) if row else None


def decide_calendar_change_proposal(conn: sqlite3.Connection, proposal_id: int, *, status: str) -> bool:
    now = now_sydney_iso()
    cur = conn.execute(
        """
        UPDATE calendar_change_proposals
        SET status = ?, decided_at = ?
        WHERE id = ? AND status = 'pending'
        """,
        (status, now, proposal_id),
    )
    return cur.rowcount > 0


def get_calendar_event_by_id(conn: sqlite3.Connection, event_id: int) -> dict[str, Any] | None:
    cur = conn.execute(
        """
        SELECT id, source_id, proposal_id, external_uid, title, detail,
               start_iso, end_iso, timezone, date_key, selected, created_at, updated_at
        FROM calendar_events
        WHERE id = ?
        """,
        (event_id,),
    )
    row = cur.fetchone()
    return dict(row) if row else None


def upsert_agent_alert(
    conn: sqlite3.Connection,
    *,
    alert_type: str,
    title: str,
    detail: str | None,
    severity: str,
    score: float,
    signature: str,
    metadata_json: str | None = None,
    status: str = "open",
) -> int:
    now = now_sydney_iso()
    conn.execute(
        """
        INSERT INTO agent_alerts (
            alert_type, title, detail, severity, score, signature, status, metadata_json, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(signature) DO UPDATE SET
            title = excluded.title,
            detail = excluded.detail,
            severity = excluded.severity,
            score = excluded.score,
            metadata_json = excluded.metadata_json,
            status = CASE WHEN agent_alerts.status = 'resolved' THEN agent_alerts.status ELSE excluded.status END,
            updated_at = excluded.updated_at
        """,
        (
            alert_type.strip(),
            title.strip(),
            detail,
            severity.strip() or "medium",
            max(0.0, min(1.0, float(score))),
            signature.strip(),
            status.strip() or "open",
            metadata_json,
            now,
            now,
        ),
    )
    row = conn.execute("SELECT id FROM agent_alerts WHERE signature = ?", (signature.strip(),)).fetchone()
    return int(row[0]) if row else 0


def list_agent_alerts(
    conn: sqlite3.Connection,
    *,
    status: str | None = "open",
    limit: int = 100,
) -> list[dict[str, Any]]:
    lim = max(1, min(500, int(limit)))
    if status:
        cur = conn.execute(
            """
            SELECT id, alert_type, title, detail, severity, score, signature, status, metadata_json, created_at, updated_at
            FROM agent_alerts
            WHERE status = ?
            ORDER BY score DESC, updated_at DESC
            LIMIT ?
            """,
            (status, lim),
        )
    else:
        cur = conn.execute(
            """
            SELECT id, alert_type, title, detail, severity, score, signature, status, metadata_json, created_at, updated_at
            FROM agent_alerts
            ORDER BY score DESC, updated_at DESC
            LIMIT ?
            """,
            (lim,),
        )
    return [dict(r) for r in cur.fetchall()]


def update_agent_alert_status(conn: sqlite3.Connection, alert_id: int, *, status: str) -> bool:
    now = now_sydney_iso()
    cur = conn.execute(
        "UPDATE agent_alerts SET status = ?, updated_at = ? WHERE id = ?",
        (status.strip(), now, int(alert_id)),
    )
    return cur.rowcount > 0


def get_agent_alert_by_id(conn: sqlite3.Connection, alert_id: int) -> dict[str, Any] | None:
    cur = conn.execute(
        """
        SELECT id, alert_type, title, detail, severity, score, signature, status, metadata_json, created_at, updated_at
        FROM agent_alerts
        WHERE id = ?
        """,
        (int(alert_id),),
    )
    row = cur.fetchone()
    return dict(row) if row else None


def create_action_run(
    conn: sqlite3.Connection,
    *,
    user_id: str | None = None,
    scope: str,
    goal: str | None = None,
    intent: str,
    status: str = "planned",
    context_json: str | None = None,
) -> int:
    now = now_sydney_iso()
    conn.execute(
        """
        INSERT INTO action_runs (user_id, scope, goal, intent, status, context_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (user_id, scope.strip() or "default", goal, intent.strip(), status.strip(), context_json, now, now),
    )
    return int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])


def add_action_run_step(
    conn: sqlite3.Connection,
    *,
    run_id: int,
    step_no: int,
    tool_name: str,
    status: str = "pending",
    error: str | None = None,
    retry_count: int = 0,
    requires_confirmation: bool = False,
    pending_action_id: int | None = None,
    payload_json: str | None = None,
    result_json: str | None = None,
) -> int:
    now = now_sydney_iso()
    conn.execute(
        """
        INSERT INTO action_run_steps (
            run_id, step_no, tool_name, status, error, retry_count, requires_confirmation, pending_action_id,
            payload_json, result_json, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            int(run_id),
            int(step_no),
            tool_name.strip(),
            status.strip(),
            error,
            max(0, int(retry_count)),
            1 if requires_confirmation else 0,
            pending_action_id,
            payload_json,
            result_json,
            now,
            now,
        ),
    )
    return int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])


def list_action_run_steps(conn: sqlite3.Connection, run_id: int) -> list[dict[str, Any]]:
    cur = conn.execute(
        """
        SELECT id, run_id, step_no, tool_name, status, error, retry_count, requires_confirmation, pending_action_id,
               payload_json, result_json, created_at, updated_at
        FROM action_run_steps
        WHERE run_id = ?
        ORDER BY step_no ASC
        """,
        (int(run_id),),
    )
    return [dict(r) for r in cur.fetchall()]


def update_action_run_step(
    conn: sqlite3.Connection,
    *,
    run_id: int,
    step_no: int,
    status: str,
    error: str | None = None,
    bump_retry: bool = False,
    pending_action_id: int | None = None,
    result_json: str | None = None,
) -> bool:
    now = now_sydney_iso()
    cur = conn.execute(
        """
        UPDATE action_run_steps
        SET status = ?,
            error = COALESCE(?, error),
            retry_count = CASE WHEN ? THEN retry_count + 1 ELSE retry_count END,
            pending_action_id = COALESCE(?, pending_action_id),
            result_json = COALESCE(?, result_json),
            updated_at = ?
        WHERE run_id = ? AND step_no = ?
        """,
        (
            status.strip(),
            error,
            1 if bump_retry else 0,
            pending_action_id,
            result_json,
            now,
            int(run_id),
            int(step_no),
        ),
    )
    return cur.rowcount > 0


def update_action_run_status(conn: sqlite3.Connection, run_id: int, *, status: str) -> bool:
    now = now_sydney_iso()
    cur = conn.execute(
        "UPDATE action_runs SET status = ?, updated_at = ? WHERE id = ?",
        (status.strip(), now, int(run_id)),
    )
    return cur.rowcount > 0


def get_action_run(conn: sqlite3.Connection, run_id: int) -> dict[str, Any] | None:
    cur = conn.execute(
        """
        SELECT id, user_id, scope, goal, intent, status, context_json, created_at, updated_at
        FROM action_runs
        WHERE id = ?
        """,
        (int(run_id),),
    )
    row = cur.fetchone()
    return dict(row) if row else None


def create_pending_action_record(
    conn: sqlite3.Connection,
    *,
    user_id: str | None,
    scope: str,
    action_type: str,
    tool_name: str,
    arguments_json: str | None,
    state: str,
    expires_at: str,
    selected_index: int | None = None,
) -> int:
    now = now_sydney_iso()
    conn.execute(
        """
        INSERT INTO pending_actions (
            user_id, scope, action_type, tool_name, arguments_json, state, selected_index, expires_at, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            scope.strip() or "default",
            action_type.strip() or "generic",
            tool_name.strip() or "unknown_tool",
            arguments_json,
            state.strip(),
            selected_index,
            expires_at,
            now,
            now,
        ),
    )
    return int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])


def update_pending_action_state(
    conn: sqlite3.Connection,
    *,
    pending_action_id: int,
    state: str,
    selected_index: int | None = None,
) -> bool:
    now = now_sydney_iso()
    cur = conn.execute(
        """
        UPDATE pending_actions
        SET state = ?, selected_index = COALESCE(?, selected_index), updated_at = ?
        WHERE id = ?
        """,
        (state.strip(), selected_index, now, int(pending_action_id)),
    )
    return cur.rowcount > 0


def get_latest_pending_action(
    conn: sqlite3.Connection,
    *,
    scope: str,
    user_id: str | None = None,
    state: str | None = None,
) -> dict[str, Any] | None:
    where = ["scope = ?"]
    args: list[Any] = [scope.strip() or "default"]
    if user_id is not None:
        where.append("(user_id = ? OR user_id IS NULL)")
        args.append(user_id)
    if state:
        where.append("state = ?")
        args.append(state.strip())
    cur = conn.execute(
        f"""
        SELECT id, user_id, scope, action_type, tool_name, arguments_json, state, selected_index, expires_at, created_at, updated_at
        FROM pending_actions
        WHERE {' AND '.join(where)}
        ORDER BY id DESC
        LIMIT 1
        """,
        args,
    )
    row = cur.fetchone()
    return dict(row) if row else None


def list_pending_actions(
    conn: sqlite3.Connection,
    *,
    scope: str,
    user_id: str | None = None,
    state: str | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    where = ["scope = ?"]
    args: list[Any] = [scope.strip() or "default"]
    if user_id is not None:
        where.append("(user_id = ? OR user_id IS NULL)")
        args.append(user_id)
    if state:
        where.append("state = ?")
        args.append(state.strip())
    lim = max(1, min(200, int(limit)))
    cur = conn.execute(
        f"""
        SELECT id, user_id, scope, action_type, tool_name, arguments_json, state, selected_index, expires_at, created_at, updated_at
        FROM pending_actions
        WHERE {' AND '.join(where)}
        ORDER BY id DESC
        LIMIT ?
        """,
        (*args, lim),
    )
    return [dict(r) for r in cur.fetchall()]


def add_pending_action_log(
    conn: sqlite3.Connection,
    *,
    pending_action_id: int,
    from_state: str | None,
    to_state: str,
    actor: str,
    note: str | None = None,
) -> int:
    now = now_sydney_iso()
    conn.execute(
        """
        INSERT INTO pending_action_logs (pending_action_id, from_state, to_state, actor, note, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (int(pending_action_id), from_state, to_state.strip(), actor.strip() or "system", note, now),
    )
    return int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])


def add_behavior_observation(
    conn: sqlite3.Connection,
    *,
    user_id: str | None,
    event_type: str,
    target_type: str,
    target_id: str | None,
    metadata_json: str | None = None,
    timestamp: str | None = None,
) -> int:
    ts = timestamp if timestamp is not None else now_sydney_iso()
    conn.execute(
        """
        INSERT INTO behavior_observations (user_id, event_type, target_type, target_id, metadata_json, timestamp)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (user_id, event_type.strip(), target_type.strip(), target_id, metadata_json, ts),
    )
    return int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])


def list_behavior_observations(
    conn: sqlite3.Connection,
    *,
    user_id: str | None = None,
    event_type: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    where = ["1=1"]
    args: list[Any] = []
    if user_id is not None:
        where.append("(user_id = ? OR user_id IS NULL)")
        args.append(user_id)
    if event_type:
        where.append("event_type = ?")
        args.append(event_type.strip())
    lim = max(1, min(500, int(limit)))
    cur = conn.execute(
        f"""
        SELECT id, user_id, event_type, target_type, target_id, metadata_json, timestamp
        FROM behavior_observations
        WHERE {' AND '.join(where)}
        ORDER BY id DESC
        LIMIT ?
        """,
        (*args, lim),
    )
    return [dict(r) for r in cur.fetchall()]


def upsert_inferred_preference(
    conn: sqlite3.Connection,
    *,
    key: str,
    value: str,
    confidence: float,
    source: str = "behavior_inference",
    evidence_count: int = 0,
) -> None:
    now = now_sydney_iso()
    conn.execute(
        """
        INSERT INTO inferred_preferences (key, value, confidence, source, evidence_count, last_updated)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET
            value = excluded.value,
            confidence = excluded.confidence,
            source = excluded.source,
            evidence_count = excluded.evidence_count,
            last_updated = excluded.last_updated
        """,
        (
            key.strip(),
            value,
            max(0.0, min(1.0, float(confidence))),
            source.strip() or "behavior_inference",
            max(0, int(evidence_count)),
            now,
        ),
    )


def list_inferred_preferences(conn: sqlite3.Connection, *, min_confidence: float = 0.0) -> list[dict[str, Any]]:
    cur = conn.execute(
        """
        SELECT key, value, confidence, source, evidence_count, last_updated
        FROM inferred_preferences
        WHERE confidence >= ?
        ORDER BY confidence DESC, evidence_count DESC
        """,
        (max(0.0, min(1.0, float(min_confidence))),),
    )
    return [dict(r) for r in cur.fetchall()]

def update_calendar_event_selected(conn: sqlite3.Connection, event_id: int, *, selected: bool) -> bool:
    now = now_sydney_iso()
    cur = conn.execute(
        """
        UPDATE calendar_events
        SET selected = ?, updated_at = ?
        WHERE id = ?
        """,
        (1 if selected else 0, now, int(event_id)),
    )
    return cur.rowcount > 0


def update_calendar_events_selected_bulk(conn: sqlite3.Connection, ids: list[int], *, selected: bool) -> dict[str, Any]:
    if not ids:
        return {"ok": False, "error": "ids 不能为空", "updated": 0}
    uniq: list[int] = []
    for x in ids:
        try:
            uniq.append(int(x))
        except (TypeError, ValueError):
            return {"ok": False, "error": "ids 必须全部为整数", "updated": 0}
    uniq = list(dict.fromkeys(uniq))
    placeholders = ",".join("?" * len(uniq))
    now = now_sydney_iso()
    cur = conn.execute(
        f"""
        UPDATE calendar_events
        SET selected = ?, updated_at = ?
        WHERE id IN ({placeholders})
        """,
        (1 if selected else 0, now, *uniq),
    )
    return {"ok": True, "updated": int(cur.rowcount), "requested": len(uniq), "selected": bool(selected)}
