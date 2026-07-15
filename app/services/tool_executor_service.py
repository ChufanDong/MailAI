from __future__ import annotations

from typing import Any


def normalize_executor_result(ok: bool, *, data: Any = None, error: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"ok": bool(ok)}
    if data is not None:
        out["data"] = data
    if error:
        out["error"] = str(error)
    return out


def execute_confirm_changes(*, confirm_fn: Any, conn: Any, proposal_ids: list[int], confirm: bool) -> dict[str, Any]:
    try:
        return confirm_fn(conn, proposal_ids=proposal_ids, confirm=confirm)
    except Exception as exc:  # pragma: no cover
        return normalize_executor_result(False, error=f"confirm_changes_failed: {exc}")


def execute_prepare_changes(*, prepare_fn: Any, conn: Any, operations: list[dict[str, Any]]) -> dict[str, Any]:
    try:
        return prepare_fn(conn, operations=operations)
    except Exception as exc:  # pragma: no cover
        return normalize_executor_result(False, error=f"prepare_changes_failed: {exc}")


def execute_create_proposal(*, create_fn: Any, conn: Any, title: str, start_iso: str, detail: str | None = None) -> dict[str, Any]:
    try:
        return create_fn(conn, title=title, start_iso=start_iso, detail=detail)
    except Exception as exc:  # pragma: no cover
        return normalize_executor_result(False, error=f"create_proposal_failed: {exc}")
