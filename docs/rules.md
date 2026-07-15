# System Rules

## 1) Read State Rules

- AI summarization must **NOT** automatically mark emails read/unread.
- `fetch_email_fulltext` must **NOT** mutate read state.
- Only explicit user instruction can trigger read/unread mutation.
- All read/unread mutation must go through `read_state_service` (single source of truth).
- Every mutation attempt (success/failure) must emit an audit record with actor/source/target.

## 2) Filter Priority Rules

When generating briefs, resolve parameters in this order:

1. explicit user request
2. dashboard defaults
3. system defaults

Default `mail_filter` is `unread` for one-click brief endpoint.

## 3) Tool Calling Rules

- Model output is not trusted for validation.
- Server-side validation is mandatory for all tool arguments.
- Tool failures (`ok: false`) must be surfaced to user truthfully.
- Never fabricate brief content when source data is missing.

## 4) Architecture Rules

- `ai_worker.py` is orchestration-only.
- Business logic must live under `app/services`.
- Avoid duplicated rules across multiple files.
- Action extraction and intelligence logic must also live in services, not routes.

## 5) Performance Rules

- Batch read/unread sync should avoid repeated IMAP login.
- Use grouped/bulk operations where possible.

## 6) UX Predictability Rules

- No hidden side effects.
- Dashboard actions should match visible filters and labels.
- Status/error messages should explain what happened and what to do next.

## 7) Memory Rules

- Long-term memory writes must come from explicit user feedback or auditable system events.
- Memory write source must be recorded (`explicit_user_feedback` / `manual_api` / `confirmed_action`).
- Every memory mutation must emit a preference event record for traceability.

## 8) Proactive Agent Rules

- Proactive scans may create alerts and suggestions, but must not perform direct data mutations.
- Any alert-derived mutation must be transformed into pending confirmation first.
- Alert state transitions should be explicit and queryable (`open/acting/resolved/dismissed`).

## 9) Pending State Machine Rules

- Pending action lifecycle follows: `draft -> prepared -> waiting_confirmation -> confirmed -> executed|failed` or `cancelled|expired`.
- Confirm/cancel messages must first resolve current scope waiting action; do not let LLM freely choose targets.
- Pending actions must include scope, tool, action_type, arguments, expires_at.
- Confirm/cancel transitions must be logged.

## 10) Planner Execution Rules

- Planner step statuses: `pending/running/waiting_confirmation/completed/failed/cancelled/skipped`.
- High-risk steps must stop at `waiting_confirmation`; only explicit confirmation can move to `completed`.
- Retry is allowed only on failed steps and increments retry count.
- Plan run status must be derived from step states and support explicit cancel.

## 11) Behavior Inference Rules

- Behavior observations are auditable events; inference results are suggestions, not forced preferences.
- Inferred preferences must include confidence and evidence_count.
- Only after user confirmation should high-confidence inferred preferences become explicit preferences.
