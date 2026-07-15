# AI Controller Protocol (V1)

## Goal

Unify AI decision-making with a controller-style contract while keeping existing tool-calling behavior compatible.

## Layering

- AI Router: picks functions from a registered list
- Tool Executor: executes validated server-side handlers
- Safety Layer: enforces confirmation for mutation actions

## Function Registry

Current registry is centralized in `app/services/ai_controller_service.py`:

- `fetch_email_fulltext`
- `generate_email_brief`
- `generate_email_brief_imap_unread`
- `set_emails_read_state`
- `get_user_preference_snapshot`
- `set_user_preference`
- `list_agent_alerts`
- `create_action_plan`
- `find_calendar_events`
- `prepare_calendar_changes`
- `confirm_calendar_changes`

## Safety Rule

Actions that mutate state require confirmation:

- `set_emails_read_state`
- `create_calendar_proposal`
- `confirm_calendar_proposal`
- `prepare_calendar_changes`
- `confirm_calendar_changes`

## Controller JSON (for gradual migration)

Target output shape (supported parser exists):

```json
{
  "actions": [
    {
      "function": "prepare_calendar_changes",
      "arguments": {
        "operations": []
      }
    }
  ],
  "needs_confirmation": true,
  "reason": "User data will change."
}
```

Parser utility: `parse_controller_json()` in `app/services/ai_controller_service.py`.

## Migration Strategy

1. Keep existing native tool-calling active.
2. Inject controller protocol block into system prompt.
3. Keep server-side fallback and safety confirmation logic.
4. In a later phase, optionally switch to strict JSON controller mode.
