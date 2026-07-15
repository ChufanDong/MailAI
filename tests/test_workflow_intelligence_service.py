from app.services.workflow_intelligence_service import detect_conflicts, rank_priority


def test_rank_priority_handles_non_integer_fields():
    items = [
        {"id": "bad", "urgency_score": "x", "deadline_iso": None},
        {"id": 2, "urgency_score": 3, "deadline_iso": "2026-01-01"},
    ]
    ranked = rank_priority(items)
    assert ranked[0]["id"] == 2


def test_detect_conflicts_ignores_invalid_ids():
    items = [
        {"id": "oops", "status": "open", "deadline_iso": "2026-01-01"},
        {"id": 5, "status": "open", "deadline_iso": "2026-01-01"},
        {"id": 6, "status": "open", "deadline_iso": "2026-01-01"},
    ]
    out = detect_conflicts(items)
    assert len(out) == 1
    assert out[0]["action_ids"] == [5, 6]
