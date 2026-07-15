# AI Development Protocol

Before changing code, answer first:

1. What rules could this change break?
2. Which workflows are affected?
3. Where should this logic live (orchestration vs service)?

## Mandatory Steps For Any Change

1. Read these docs first:
   - `docs/vision.md`
   - `docs/rules.md`
   - `docs/architecture.md`
   - `docs/workflows.md`
2. Explain affected rules and regression risks.
3. Implement in correct layer (prefer services).
4. Run syntax/lint checks.
5. Report:
   - what changed
   - why it is safe
   - what remains risky

## Prompt Template (Recommended)

Read:
- docs/vision.md
- docs/rules.md
- docs/architecture.md

Before coding:
- list affected rules
- list possible regressions

Task:
- <specific task>

Constraints:
- preserve explicit-user-action-only read-state rule
- keep ai_worker orchestration-only
- avoid repeated IMAP connections in batch flows
