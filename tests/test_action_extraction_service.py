from app.services.action_extraction_service import extract_actions_from_email_row


def test_extract_actions_empty_row_returns_empty():
    assert extract_actions_from_email_row({"subject": " ", "body_text": ""}) == []


def test_extract_actions_detects_deadline_and_urgent():
    out = extract_actions_from_email_row(
        {
            "id": 9,
            "subject": "请在 2026-05-01 前完成",
            "body_text": "This is urgent, please finish today.",
        }
    )
    assert len(out) == 1
    item = out[0]
    assert item["email_id"] == 9
    assert item["action_type"] == "deadline"
    assert item["deadline_iso"] == "2026-05-01"
    assert item["urgency_score"] == 5


def test_extract_actions_detail_is_clamped():
    long_body = "a" * 1000
    out = extract_actions_from_email_row({"id": 1, "subject": "todo", "body_text": long_body})
    assert len(out[0]["detail"]) <= 601
