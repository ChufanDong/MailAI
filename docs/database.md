# Database Notes

## Engine

- SQLite (local-first)
- default file: `emails.db` in project root

## Main Tables

### `emails`

Key fields used by workflow:

- `id` (PK)
- `folder`, `uid` (unique pair)
- `subject`, `from_addr`, `from_display`, `to_addrs`, `cc_addrs`
- `date_iso`, `fetched_at`
- `body_text` (cleaned text)
- `ai_summary`
- `imap_seen` (read state mirror)
- `archived`

### `app_kv`

Used for runtime configuration/prompt defaults, including:

- AI model/base/system prompts
- brief prompt and last brief metadata
- chat defaults (`limit`, `mail_filter`)

### `read_state_audit`

Read/unread mutation audit rows:

- `actor`, `source`
- `email_id`
- `read_before`, `read_after`
- `success`, `error`
- `created_at`

### `actions`

Structured action persistence:

- `email_id`, `source_type`
- `action_type`, `title`, `detail`
- `deadline_iso`, `event_time_iso`, `owner`
- `urgency_score`, `confidence`
- `status`, `metadata_json`
- `created_at`, `updated_at`

## Consistency Rules

- `imap_seen` mutation should be centralized via read-state services.
- Brief generation should not mutate `imap_seen` automatically.
- Tool-driven state changes must be explicit and validated.

## Migration Principle

- Additive migrations preferred.
- Never silently change user data semantics without decision log entry.
