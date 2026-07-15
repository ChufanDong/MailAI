from app.services.tool_registry_service import build_tool_registry, get_tool_by_name


def test_registry_contains_required_tools():
    names = {x["name"] for x in build_tool_registry()}
    expected = {
        "list_calendar_events",
        "prepare_calendar_changes",
        "confirm_calendar_changes",
        "create_calendar_event",
        "update_calendar_event",
        "delete_calendar_event",
        "check_calendar_conflicts",
        "list_unread_emails",
        "summarize_email",
        "classify_email",
        "extract_event_from_email",
        "draft_email_reply",
        "mark_email_read",
        "archive_email",
        "delete_email",
        "get_user_preferences",
        "update_user_preference",
        "add_important_contact",
        "infer_user_preference_from_behavior",
        "scan_important_emails",
        "detect_calendar_conflicts",
        "generate_daily_briefing",
    }
    assert expected.issubset(names)


def test_registry_risk_and_confirmation_flags():
    tool = get_tool_by_name("prepare_calendar_changes")
    assert tool is not None
    assert tool["risk_level"] == "high"
    assert tool["needs_confirmation"] is True
