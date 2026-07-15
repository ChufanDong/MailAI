import sqlite3

from app.db import SCHEMA
from app.services.confirmation_service import (
    bind_proposals_for_confirmation,
    clear_bound_confirmation,
    get_bound_proposals,
)


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def test_confirmation_bound_by_scope():
    conn = _conn()
    bind_proposals_for_confirmation(conn, scope="web_shared", proposal_ids=[1, 2], title="delete")
    bind_proposals_for_confirmation(conn, scope="telegram:1001", proposal_ids=[9], title="delete")
    assert get_bound_proposals(conn, scope="web_shared") == [1, 2]
    assert get_bound_proposals(conn, scope="telegram:1001") == [9]


def test_confirmation_clear_scope():
    conn = _conn()
    bind_proposals_for_confirmation(conn, scope="web_shared", proposal_ids=[3], title="add")
    clear_bound_confirmation(conn, scope="web_shared")
    assert get_bound_proposals(conn, scope="web_shared") == []
