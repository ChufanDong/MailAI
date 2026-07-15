from __future__ import annotations

from datetime import datetime
from typing import Any

from app.tzutil import SYDNEY_TZ


def _to_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=SYDNEY_TZ)
    return dt.astimezone(SYDNEY_TZ)


def detect_overdue(actions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    now = datetime.now(SYDNEY_TZ)
    out: list[dict[str, Any]] = []
    for a in actions:
        if (a.get("status") or "open") != "open":
            continue
        dd = _parse_date(a.get("deadline_iso"))
        if dd and dd < now:
            out.append({"action_id": a.get("id"), "reason": "overdue", "deadline_iso": a.get("deadline_iso")})
    return out


def detect_conflicts(actions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: dict[str, list[int]] = {}
    for a in actions:
        if (a.get("status") or "open") != "open":
            continue
        key = (a.get("deadline_iso") or "").strip()
        if not key:
            continue
        seen.setdefault(key, []).append(_to_int(a.get("id"), 0))
    out: list[dict[str, Any]] = []
    for k, ids in seen.items():
        ids2 = [i for i in ids if i > 0]
        if len(ids2) > 1:
            out.append({"reason": "deadline_conflict", "deadline_iso": k, "action_ids": ids2})
    return out


def rank_priority(actions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ranked = sorted(
        actions,
        key=lambda a: (
            _to_int(a.get("urgency_score"), 1),
            1 if a.get("deadline_iso") else 0,
            -_to_int(a.get("id"), 0),
        ),
        reverse=True,
    )
    return ranked


def build_recommendations(actions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ranked = rank_priority([a for a in actions if (a.get("status") or "open") == "open"])
    recs: list[dict[str, Any]] = []
    for a in ranked[:5]:
        recs.append(
            {
                "action_id": a.get("id"),
                "recommendation": "优先处理",
                "reason": f"urgency={a.get('urgency_score')} deadline={a.get('deadline_iso') or 'none'}",
            }
        )
    return recs


def intelligence_snapshot(actions: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "overdue": detect_overdue(actions),
        "conflicts": detect_conflicts(actions),
        "ranked": rank_priority(actions)[:20],
        "recommendations": build_recommendations(actions),
    }
