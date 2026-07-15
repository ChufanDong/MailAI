import json

from app.services.chat_tools_service import CHAT_TOOL_FETCH_EMAIL, run_chat_tool


def test_run_chat_tool_fetch_email_success():
    def get_email_by_id(_conn, _eid):
        return {
            "id": 1,
            "subject": "hello",
            "from_addr": "a@b.com",
            "from_display": "A",
            "to_addrs": "c@d.com",
            "date_iso": "2026-01-01",
            "fetched_at": "2026-01-01T00:00:00+10:00",
            "body_text": "body",
        }

    out = run_chat_tool(
        object(),
        object(),
        CHAT_TOOL_FETCH_EMAIL,
        json.dumps({"email_id": 1}),
        get_email_by_id_fn=get_email_by_id,
        resolve_brief_params_fn=lambda c, a: (10, 3500, "unread"),
        resolve_imap_params_fn=lambda c, a: (10, 3500),
        run_email_brief_fn=lambda *args, **kwargs: {"ok": True, "brief": "ok"},
        run_email_brief_imap_fn=lambda *args, **kwargs: {"ok": True, "brief": "ok"},
        run_set_state_fn=lambda *args, **kwargs: {"ok": True},
        run_create_calendar_proposal_fn=lambda *args, **kwargs: {"ok": True, "proposal_id": 1},
        run_confirm_calendar_proposal_fn=lambda *args, **kwargs: {"ok": True, "executed": True},
        run_prepare_calendar_changes_fn=lambda *args, **kwargs: {"ok": True, "proposal_ids": [1]},
        run_confirm_calendar_changes_fn=lambda *args, **kwargs: {"ok": True, "executed": True},
        run_find_calendar_events_fn=lambda *args, **kwargs: {"ok": True, "items": []},
        run_set_calendar_selected_fn=lambda *args, **kwargs: {"ok": True, "updated": 0},
    )
    payload = json.loads(out)
    assert payload["ok"] is True
    assert payload["email_id"] == 1
