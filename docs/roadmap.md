# Roadmap

## Phase 1: Stabilization (Implemented baseline)

- stabilize email fetch/list/brief/chat workflows
- added initial service-level tests for rule-critical logic
- added read/unread mutation audit trail (`read_state_audit`)
- moved inline frontend logic to external module entry (`static/js/app.js`)

## Phase 2: Action Extraction (Implemented baseline)

- action schema contract endpoint
- deterministic extraction service and persistence in `actions`
- extraction APIs (single + batch)

## Phase 3: Workflow Intelligence (Implemented baseline)

- deterministic overdue/conflict/priority/recommendation services
- intelligence snapshot API for explainable ranking output
- leaves room for future scheduled recomputation

## Phase 4: Memory System (Implemented baseline)

- preference persistence with auditable events (`user_preferences`, `contact_profiles`, `preference_events`)
- memory service for snapshot/read-write/feedback learning
- API endpoints for preference updates and contact importance curation

## Phase 5: Proactive Engine (Implemented baseline)

- periodic proactive scan for overdue workload, dense deadline day, and important unread senders
- alert persistence (`agent_alerts`) and status lifecycle
- API endpoints for scan/list/status update and "alert -> pending action" handoff

## Phase 6: Cross-System Action Planner (Implemented baseline)

- multi-step action plan run logging (`action_runs`, `action_run_steps`)
- planner service for intent-to-steps conversion and run/step lifecycle updates
- API endpoints to create, inspect, and progress plan steps

## Not In Scope (for now)

- WeChat integration
- autonomous browsing agent
- full multi-user collaboration
- broad plugin ecosystem
