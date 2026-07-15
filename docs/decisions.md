# Decision Log

## 2026-04-27

### Decision

AI-generated summaries/briefs/fulltext fetch do **not** automatically change read/unread state.

### Reason

Implicit state mutation reduced user trust and made behavior unpredictable.

### Consequence

Read/unread changes require explicit user intent and pass through dedicated mutation service.

---

## 2026-04-27

### Decision

Brief parameter precedence is fixed:

1. explicit user request
2. dashboard defaults
3. system defaults

### Reason

Avoid mismatch between user intent and generated brief scope.

### Consequence

Server-side parameter resolution and validation are mandatory.

---

## 2026-04-27

### Decision

Move business logic out of `ai_worker.py` into `app/services/*`.

### Reason

Keep orchestration readable and reduce risk of regressions from cross-cutting changes.

### Consequence

Future features must be implemented service-first, with orchestration glue only.

---

## 2026-04-27

### Decision

Read-state mutations now emit per-target audit rows (`read_state_audit`) including actor/source/before/after/success/error.

### Reason

Mutation debugging and trust require a reproducible trail, especially for bulk/chat-triggered actions.

### Consequence

Dashboard and chat mutation paths are centralized through service wrappers with audit writes.

---

## 2026-04-27

### Decision

Introduce deterministic Phase 2/3 baseline services for structured actions and workflow intelligence.

### Reason

Move the product from passive summarization to reusable action objects and explainable prioritization.

### Consequence

New `actions` storage + extraction/intelligence endpoints become the extensibility foundation for later model-assisted upgrades.
