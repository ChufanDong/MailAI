from __future__ import annotations

import json
from typing import Any

from app.db import (
    add_behavior_observation,
    list_behavior_observations,
    list_contact_profiles,
    list_user_preferences,
    upsert_contact_profile,
    upsert_inferred_preference,
)


def record_observation(
    conn: Any,
    *,
    user_id: str | None,
    event_type: str,
    target_type: str,
    target_id: str | None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    oid = add_behavior_observation(
        conn,
        user_id=user_id,
        event_type=event_type,
        target_type=target_type,
        target_id=target_id,
        metadata_json=json.dumps(metadata or {}, ensure_ascii=False),
    )
    conn.commit()
    return {"ok": True, "observation_id": oid}


def infer_preferences_from_observations(
    conn: Any,
    *,
    user_id: str | None,
    min_confidence: float = 0.75,
) -> dict[str, Any]:
    obs = list_behavior_observations(conn, user_id=user_id, limit=500)
    counters = {
        "reject_morning": 0,
        "quick_reply_contact": {},
        "duration_60": 0,
        "short_reply_edit": 0,
        "ignore_marketing": 0,
    }
    for item in obs:
        event_type = str(item.get("event_type") or "")
        target_id = str(item.get("target_id") or "")
        try:
            meta = json.loads(str(item.get("metadata_json") or "{}"))
            if not isinstance(meta, dict):
                meta = {}
        except json.JSONDecodeError:
            meta = {}
        if event_type == "calendar_reject_morning":
            counters["reject_morning"] += 1
        elif event_type == "email_quick_reply":
            counters["quick_reply_contact"][target_id] = int(counters["quick_reply_contact"].get(target_id, 0)) + 1
        elif event_type == "calendar_set_duration":
            if int(meta.get("minutes") or 0) == 60:
                counters["duration_60"] += 1
        elif event_type == "email_reply_style_edit":
            if str(meta.get("style") or "") == "short_professional":
                counters["short_reply_edit"] += 1
        elif event_type == "email_ignore_marketing":
            counters["ignore_marketing"] += 1

    inferred: list[dict[str, Any]] = []
    if counters["reject_morning"] >= 3:
        confidence = min(0.95, 0.55 + 0.08 * counters["reject_morning"])
        upsert_inferred_preference(
            conn,
            key="avoid_morning_meetings",
            value="true",
            confidence=confidence,
            evidence_count=counters["reject_morning"],
        )
        inferred.append(
            {
                "key": "avoid_morning_meetings",
                "value": True,
                "confidence": confidence,
                "source": "behavior_inference",
                "evidence_count": counters["reject_morning"],
            }
        )
    if counters["duration_60"] >= 3:
        confidence = min(0.9, 0.55 + 0.08 * counters["duration_60"])
        upsert_inferred_preference(
            conn,
            key="default_meeting_duration",
            value="60",
            confidence=confidence,
            evidence_count=counters["duration_60"],
        )
        inferred.append(
            {
                "key": "default_meeting_duration",
                "value": 60,
                "confidence": confidence,
                "source": "behavior_inference",
                "evidence_count": counters["duration_60"],
            }
        )
    if counters["short_reply_edit"] >= 3:
        confidence = min(0.9, 0.55 + 0.08 * counters["short_reply_edit"])
        upsert_inferred_preference(
            conn,
            key="preferred_reply_style",
            value="short_professional",
            confidence=confidence,
            evidence_count=counters["short_reply_edit"],
        )
        inferred.append(
            {
                "key": "preferred_reply_style",
                "value": "short_professional",
                "confidence": confidence,
                "source": "behavior_inference",
                "evidence_count": counters["short_reply_edit"],
            }
        )
    if counters["ignore_marketing"] >= 3:
        confidence = min(0.9, 0.55 + 0.08 * counters["ignore_marketing"])
        upsert_inferred_preference(
            conn,
            key="marketing_email_priority",
            value="low",
            confidence=confidence,
            evidence_count=counters["ignore_marketing"],
        )
        inferred.append(
            {
                "key": "marketing_email_priority",
                "value": "low",
                "confidence": confidence,
                "source": "behavior_inference",
                "evidence_count": counters["ignore_marketing"],
            }
        )

    for contact, count in counters["quick_reply_contact"].items():
        if count < 3 or not contact:
            continue
        confidence = min(0.92, 0.55 + 0.08 * count)
        # 提升联系人重要度（不覆盖到 10，最多到 8）
        cur_profiles = {str(x.get("contact") or ""): x for x in list_contact_profiles(conn)}
        prev = cur_profiles.get(contact)
        prev_imp = int((prev or {}).get("importance") or 0)
        new_imp = max(prev_imp, 8)
        upsert_contact_profile(
            conn,
            contact=contact,
            importance=new_imp,
            notes=(prev or {}).get("notes"),
            tags_json=(prev or {}).get("tags_json"),
            source="behavior_inference",
        )
        inferred.append(
            {
                "key": f"contact_importance:{contact}",
                "value": new_imp,
                "confidence": confidence,
                "source": "behavior_inference",
                "evidence_count": count,
            }
        )

    conn.commit()
    suggestion_prompts = []
    for item in inferred:
        if float(item.get("confidence") or 0) >= float(min_confidence):
            if item["key"] == "avoid_morning_meetings":
                suggestion_prompts.append("我注意到你经常拒绝早晨会议。以后要不要我优先避免上午安排？")
            elif item["key"] == "preferred_reply_style":
                suggestion_prompts.append("我注意到你经常把回复改成简短专业风格。以后默认按这个风格生成吗？")
    return {"ok": True, "inferred": inferred, "suggestions": suggestion_prompts}


def get_behavior_snapshot(conn: Any, *, user_id: str | None, limit: int = 100) -> dict[str, Any]:
    prefs = list_user_preferences(conn)
    obs = list_behavior_observations(conn, user_id=user_id, limit=limit)
    return {"ok": True, "observations": obs, "explicit_preferences_count": len(prefs)}
