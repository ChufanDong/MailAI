import sqlite3

from app.db import SCHEMA, add_calendar_event
from app.services.calendar_service import (
    confirm_chat_calendar_change_batch,
    create_chat_calendar_change_batch,
)


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def test_prepare_batch_create_and_delete_preview():
    conn = _conn()
    eid = add_calendar_event(
        conn,
        source_id=None,
        proposal_id=None,
        external_uid="u1",
        title="旧日程",
        detail=None,
        start_iso="2026-05-01T09:00:00+10:00",
        end_iso=None,
        timezone="Australia/Sydney",
        date_key="2026-05-01",
    )
    conn.commit()
    out = create_chat_calendar_change_batch(
        conn,
        operations=[
            {"op": "create", "title": "新作业", "start_iso": "2026-05-02T10:00:00+10:00"},
            {"op": "delete", "event_id": eid},
        ],
    )
    assert out["ok"] is True
    assert len(out["proposal_ids"]) == 2
    assert len(out["affected_preview"]) == 2


def test_confirm_batch_executes_create_and_delete():
    conn = _conn()
    eid = add_calendar_event(
        conn,
        source_id=None,
        proposal_id=None,
        external_uid="u2",
        title="待删",
        detail=None,
        start_iso="2026-05-01T09:00:00+10:00",
        end_iso=None,
        timezone="Australia/Sydney",
        date_key="2026-05-01",
    )
    conn.commit()
    prepared = create_chat_calendar_change_batch(
        conn,
        operations=[
            {"op": "create", "title": "新增日程", "start_iso": "2026-05-03T11:00:00+10:00"},
            {"op": "delete", "event_id": eid},
        ],
    )
    out = confirm_chat_calendar_change_batch(
        conn,
        proposal_ids=prepared["proposal_ids"],
        confirm=True,
    )
    assert out["executed"] is True
    assert len(out["results"]) == 2
    assert all("db_verified" in x for x in out["results"])
    assert all(x["db_verified"] is True for x in out["results"])
