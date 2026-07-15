from app.services.ai_controller_service import (
    build_controller_prompt_block,
    parse_controller_json,
    requires_confirmation,
)


def test_parse_controller_json_valid():
    out = parse_controller_json(
        """
        {
          "actions": [
            {"function": "prepare_calendar_changes", "arguments": {"operations": []}}
          ],
          "needs_confirmation": true,
          "reason": "mutation"
        }
        """
    )
    assert out["ok"] is True
    assert out["actions"][0]["function"] == "prepare_calendar_changes"
    assert out["needs_confirmation"] is True


def test_parse_controller_json_invalid_actions():
    out = parse_controller_json('{"actions": "bad"}')
    assert out["ok"] is False


def test_requires_confirmation():
    assert requires_confirmation("prepare_calendar_changes") is True
    assert requires_confirmation("fetch_email_fulltext") is False


def test_controller_prompt_block_contains_registry():
    text = build_controller_prompt_block()
    assert "AI Controller 协议 V1" in text
    assert "prepare_calendar_changes" in text
