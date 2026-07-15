# Product Vision

ReadMailForMe is **not only** an email summarizer.

It is a local-first, AI-assisted **action management system** that turns fragmented messages into clear next actions.

## Core Philosophy

- Convert email information into actionable outcomes (task, deadline, event, decision).
- Keep user trust by making system behavior predictable and explicit.
- AI assists analysis and prioritization; AI must not perform hidden side effects.
- Privacy-first and local-first architecture are preferred.

## Target Users

- University students
- Researchers
- Busy professionals

## Core Workflow

Email/notification -> fetch & clean -> AI extraction -> structured action output -> user-confirmed state changes

## Product Guardrails

- Read/unread state changes must be explicit and auditable.
- Dashboard defaults must help, but explicit user intent always has higher priority.
- New features must not break workflow consistency or trust.
