# API Contracts (Current)

## Health

- `GET /api/health`

## Email Data

- `POST /api/fetch`
  - fetch unread from IMAP to local DB

- `GET /api/emails?limit=&unread_only=`
  - list emails

- `GET /api/emails/{email_id}`
  - single email detail

## Read State

- `PUT /api/emails/{email_id}/read-state`
  - body: `{ "read": true|false }`

- `PUT /api/emails/read-state`
  - body: `{ "ids": [int...], "read": true|false }`

- `GET /api/audit/read-state?limit=`
  - read-state mutation audit stream

## AI Settings / Execution

- `GET /api/ai/settings`
- `PUT /api/ai/settings`
  - includes model/base/prompts/chat defaults

- `POST /api/ai/run`
  - batch summarize pending emails

- `POST /api/ai/brief`
  - body includes:
    - `limit`
    - `max_body_each`
    - `mail_filter` (`unread` default endpoint behavior)

- `POST /api/ai/chat`
  - chat completion with tool calling
  - server-side deterministic pipeline enabled by default:
    - pending action intercept (scope isolated)
    - intent router + parameter extractor
    - confirmation layer + tool executor
    - LLM fallback
  - controlled by env: `AI_ROUTER_V2_ENABLED=true|false`

- `POST /api/ai/summarize/{email_id}`
  - summarize one email

- `GET /api/chat/pending-action`
  - query current scope-bound pending confirmation action for web chat UI buttons

- `POST /api/chat/pending-action/confirm`
  - body: `{ "confirm": true|false, "scope": "web_shared", "user_id": "..."? }`
  - executes confirm/cancel on current bound pending action

## Actions (Phase 2)

- `GET /api/actions/schema`
  - current structured action schema contract

- `POST /api/actions/extract/{email_id}`
  - extract structured actions from one email

- `POST /api/actions/extract`
  - batch extraction from recent emails

- `GET /api/actions?status=&limit=`
  - list actions

- `PUT /api/actions/{action_id}/status`
  - body: `{ "status": "open|done|dismissed" }`

## Workflow Intelligence (Phase 3)

- `GET /api/actions/intelligence?limit=`
  - returns overdue/conflicts/ranked/recommendations snapshot

## Agent Memory (Phase 4)

- `GET /api/agent/memory`
  - returns normalized memory snapshot (`preferences`, `contacts`, `important_contacts`)

- `PUT /api/agent/memory/preferences/{key}`
  - body: `{ "value": <json>, "source": "...", "actor": "..." }`
  - source: `explicit_user_feedback|manual_api|confirmed_action`

- `POST /api/agent/memory/contacts`
  - body: `{ "contact": "...", "importance": 0-10, "notes": "...", "tags": [], "source": "...", "actor": "..." }`

- `POST /api/agent/memory/learn`
  - body: `{ "feedback_type": "confirm|cancel|rewrite", "key": "...", "value": <json>, "source": "...", "actor": "..." }`

- `GET /api/agent/memory/events?limit=`
  - preference/contact write event stream

## Proactive Alerts (Phase 5)

- `POST /api/agent/alerts/scan?limit_actions=`
  - trigger deterministic proactive scan

- `GET /api/agent/alerts?status=&limit=`
  - list alerts (`open` by default)

- `PUT /api/agent/alerts/{alert_id}/status`
  - body: `{ "status": "open|acting|resolved|dismissed" }`

- `POST /api/agent/alerts/{alert_id}/act`
  - body: `{ "scope": "web_shared" }`
  - bind this alert into scope-bound pending action (proposal only, no direct mutation)

## Action Planner (Phase 6)

- `POST /api/agent/plans`
  - body: `{ "intent": "...", "scope": "...", "context": {...}, "steps": [...]? }`
  - creates multi-step plan run

- `GET /api/agent/plans/{run_id}`
  - returns run metadata + ordered steps

- `PUT /api/agent/plans/{run_id}/steps/{step_no}`
  - body: `{ "status": "pending|running|waiting_confirmation|completed|failed|cancelled|skipped", "result": {...}? }`
  - updates a step and rolls up run status

- `POST /api/agent/plans/{run_id}/execute-next`
  - body: `{ "scope": "web_shared"? }`
  - executes the next pending step with planner runtime executor

- `POST /api/agent/plans/{run_id}/steps/{step_no}/execute`
  - body: `{ "scope": "web_shared"? }`
  - executes one target step immediately

- `POST /api/agent/plans/{run_id}/steps/{step_no}/retry`
  - body: `{ "scope": "web_shared"? }`
  - retries failed step (compensation/retry path)

- `POST /api/agent/plans/{run_id}/cancel`
  - cancel remaining pending/running steps for this run

## Unified Tool Registry / Router

- `GET /api/agent/tools`
  - returns unified Tool Registry metadata (domain/risk/confirmation/executor/examples)

- `POST /api/agent/router/route`
  - body: `{ "user_message": "...", "conversation_context": [...], "scope": "...", "user_id": "..."? }`
  - returns strict JSON router output (`intent/actions/missing_fields/needs_confirmation/reply_to_user`)

## Email -> Calendar Closed Loop

- `POST /api/agent/email-to-calendar`
  - body: `{ "email_id": 123, "scope": "web_shared", "user_id": "...", "fallback_start_iso": "..."? }`
  - flow: extract event -> check conflicts -> prepare changes -> wait confirmation

## Behavior Observation / Inference

- `POST /api/agent/behavior/observe`
  - body: `{ "user_id": "...", "event_type": "...", "target_type": "...", "target_id": "...", "metadata": {...} }`

- `POST /api/agent/behavior/infer?user_id=&min_confidence=`
  - infer preferences from observations and emit suggestions

- `GET /api/agent/behavior/snapshot?user_id=&limit=`
  - query observation stream summary

## Calendar Selection State

- `PUT /api/calendar/events/{event_id}/selected-state`
  - body: `{ "selected": true|false }`

- `PUT /api/calendar/events/selected-state`
  - body: `{ "ids": [int...], "selected": true|false }`

- `GET /api/calendar/events?date=...`
  - each event now includes `selected` (`0|1`)

## Contract Guarantees

- JSON response is preferred even on failures.
- Brief/tool failure must return machine-readable reason.
- No hidden read-state mutation from summarize/brief/fulltext fetch.
- All read-state mutations must produce auditable records.
- Confirm/cancel only affects scope-bound pending target IDs, no global scan execution.
- Proactive alerts and planner runs are auditable records, not implicit mutation channels.
- Router actions are validated against unified Tool Registry; unknown tool names are rejected.
