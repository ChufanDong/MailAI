# Workflows

## Workflow: Fetch Unread

1. User clicks fetch unread.
2. Server connects IMAP and pulls unseen emails.
3. Emails are cleaned and upserted into local DB.
4. Inbox list refreshes (default unread view).
5. Optional background auto-fetch loop can perform the same pull periodically.

## Workflow: One-Click Brief

1. User chooses filter/limit (`unread` by default).
2. Server resolves final parameters.
3. Emails are selected from local DB (or IMAP-unread path when explicitly used).
4. AI generates markdown brief.
5. Response includes `email_ids` of used emails.
6. No automatic read/unread mutation.

## Workflow: Chat Brief Tool

1. User asks in chat.
2. Orchestration performs deterministic pre-routing:
   - pending confirmation handler (confirm/cancel)
   - intent router
   - parameter extractor
   - confirmation layer / executor
3. Tool parameters are resolved by priority:
   - explicit user instruction
   - dashboard defaults
   - system defaults
4. Tool executes and returns structured result.
5. If `ok: false`, assistant must explain truthfully.

## Workflow: Read/Unread Mutation

1. User gives explicit command (UI action or chat intent).
2. Request goes through read-state service validation.
3. Local DB updated.
4. IMAP sync attempted (batched/grouped where possible).
5. Result returned with success/errors.
6. Audit row written for each attempted target email id (success/failure).

## Workflow: Calendar Mutation (Router V2)

1. User sends add/delete/confirm/cancel intent in chat.
2. Pending handler checks scope-bound pending state first.
3. Router chooses intent; extractor parses operation arguments.
4. For risky mutations, system prepares proposal(s) and binds `target_ids` to pending state.
5. User confirms/cancels.
6. Confirmation layer executes only current scope-bound IDs.
7. Executor returns DB-verified success/failure payload and user-facing summary.

## Workflow: Fetch Full Text in Chat

1. User references specific email ID.
2. Tool returns full text + metadata.
3. Deep prompt mode may activate for detailed analysis.
4. No read/unread mutation side effect.

## Workflow: Action Extraction

1. User triggers extraction (single email or recent batch).
2. Service converts email text into structured action schema.
3. Validation clamps urgency/confidence and writes to `actions`.
4. API returns created IDs for traceability.

## Workflow: Workflow Intelligence Snapshot

1. Server reads open actions.
2. Detect overdue and date conflicts deterministically.
3. Rank priorities via urgency/deadline hybrid.
4. Return recommendations with explainable reason strings.

## Workflow: Memory Update

1. User gives explicit preference/contact feedback (or a confirmed/cancelled action is captured as feedback).
2. Memory service validates write source.
3. Preference/contact row is upserted.
4. Preference event audit row is written.
5. Snapshot API exposes normalized memory view for decision-time use.

## Workflow: Proactive Alerts

1. Scheduler or manual endpoint triggers proactive scan.
2. Engine computes deterministic risk signals from actions, deadlines, unread senders, and contact importance.
3. Alerts are upserted by stable signature into `agent_alerts`.
4. User can mark alert status or convert one alert into a scope-bound pending action.
5. Any mutation suggestion still requires explicit confirmation flow.

## Workflow: Action Plan Run

1. User intent and context create a plan run.
2. Planner outputs ordered steps (tool name + payload).
3. Steps are persisted in `action_run_steps` with lifecycle status.
4. Runtime executor can execute next step or one specified step:
   - use `tool_executor_service` wrappers for prepare/confirm calendar changes
   - bind proposal IDs to `pending_action_service` scope when confirmation is required
5. High-risk steps produce pending action and enter `waiting_confirmation` until user confirms.
6. On failure, step can be retried via explicit retry API (`failed -> pending -> execute`, retry_count++).
7. Step updates roll up to run status (`running/waiting_confirmation/completed/failed/cancelled`).
8. Run can be cancelled via `POST /api/agent/plans/{run_id}/cancel`.
9. Run logs are queryable for replay, debugging, and compensation planning.

## Workflow: Router JSON Contract

1. Input includes user message, context, scope, tool registry, preferences, and pending state.
2. If message is confirm/cancel and waiting pending exists, router returns pending action execution intent directly.
3. Otherwise router selects tools only from unified tool registry.
4. Missing required fields are returned in `missing_fields`; assistant asks only for those fields.
5. High-risk actions set `needs_confirmation=true`.

## Workflow: Email -> Calendar Closed Loop

1. Identify selected email (`email_id`).
2. Extract event fields from email content.
3. Check conflicts against existing calendar events.
4. If conflict exists, return conflict details and stop auto creation.
5. If no conflict, prepare calendar changes and create pending confirmation.
6. User confirms/cancels; only then execute final DB mutation.
7. Record behavior observation for later preference inference.

## Workflow: Behavior Learning

1. System records behavior observations for user actions (calendar/email/chat confirmations).
2. Inference service aggregates repeated patterns (e.g. reject morning meetings, quick reply contacts).
3. Inferred preferences are written with confidence and evidence count.
4. When confidence exceeds threshold, system can ask user whether to promote suggestion to explicit preference.
