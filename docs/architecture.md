# Architecture

## Current Layering

### API Layer

- `app/main.py`
  - FastAPI routes and request/response models
  - no heavy business logic

### Orchestration Layer

- `app/ai_worker.py`
  - pre-process + pending intercept + router/extractor/confirmation/executor orchestration
  - model client invocation loop (fallback and tool-call rounds)
  - system prompt assembly
  - should not own deep business rules; business mutations delegated to services

### Service Layer

- `app/services/intent_router_service.py`
  - deterministic first-pass intent routing
  - outputs `intent/confidence/candidate_tools`

- `app/services/parameter_extractor_service.py`
  - natural-language parameter extraction
  - outputs structured fields only, no side-effect execution

- `app/services/confirmation_service.py`
  - unified confirm/cancel binding against scoped pending state
  - enforce "confirm only bound target_ids"

- `app/services/tool_executor_service.py`
  - unified execution wrappers and error normalization for mutation paths

- `app/services/brief_service.py`
  - brief generation workflows
  - data selection + AI call + result persistence
  - no read-state side effects unless explicitly requested elsewhere

- `app/services/brief_params_service.py`
  - defaults and parameter resolution
  - explicit-request vs dashboard-default precedence logic

- `app/services/read_state_service.py`
  - read/unread mutation validation and execution wrapper
  - single mutation path for tool-driven state updates

- `app/services/chat_tools_service.py`
  - tool schema definitions
  - tool registry metadata (`risk_level/requires_confirmation/examples`)
  - tool dispatch and serialization helpers
  - email index block generation for chat context

- `app/services/action_extraction_service.py`
  - deterministic action extraction and persistence wrappers
  - schema-driven task/deadline/event conversion

- `app/services/workflow_intelligence_service.py`
  - overdue detection
  - conflict detection
  - priority ranking and recommendation snapshot

- `app/services/memory_service.py`
  - long-term preference and contact profile persistence wrappers
  - feedback-to-memory learning with source validation
  - memory event audit generation

- `app/services/proactive_engine_service.py`
  - scheduled risk scan and alert generation
  - alert lifecycle operations (open/acting/resolved/dismissed)
  - "alert to pending action" support via API integration

- `app/services/action_planner_service.py`
  - intent-to-step plan generation
  - persistent plan run/step lifecycle management (`waiting_confirmation`, retry, cancel)
  - multi-system orchestration logs for replay/debug

- `app/services/tool_registry_service.py`
  - single source of truth for all callable tools
  - stores domain/risk/confirmation/executor metadata

- `app/services/ai_router_service.py`
  - strict JSON router contract
  - pending confirm/cancel short-circuit before normal tool selection
  - tool name validation against unified registry

- `app/services/behavior_service.py`
  - behavior observation writes and inference pipeline
  - inferred preference generation with confidence/evidence

- `app/services/email_calendar_flow_service.py`
  - email->calendar closed loop orchestration (extract, conflict check, prepare, confirm)

- `app/services/telegram_adapter_service.py`
  - polling-oriented adapter stub and message handler boundary
  - enforces pending-action-first behavior for Telegram confirmations

### Integration Layer

- `app/fetch.py`
  - IMAP unread fetch + local upsert

- `app/imap_sync.py`
  - IMAP read-state synchronization
  - batch optimization (grouped by folder)

### Storage Layer

- `app/db.py`
  - schema, migration, repository-like helpers
  - read-state audit, actions, memory, alerts, pending state machine, behavior observations, and action plan run tables

## Design Constraints

- Keep business rules in services, not in route/controller code.
- Keep mutation behavior centralized and explicit.
- Keep tool argument parsing and defaults deterministic.
- High-risk operations are two-stage where required: prepare -> confirm.
- Confirmation executes only pending actions bound to current scope.
- Proactive engine may propose actions, but mutation execution still requires explicit confirmation.
- LLM/Router action tool names must exist in Tool Registry; unknown names are rejected.

## Refactor Direction

- Continue reducing orchestration file size.
- Gradually move SQL-heavy logic into dedicated repository layer.
- Add tests per service to stabilize behavior during future changes.
