# ADR-127: The storage of assistant sessions (tables, service, retention)

**Status:** Accepted  
**Date:** 2026-12-01  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-084](084-data-storage.md) (two tables that the user can see, removed only by their cap)  
**Amended by:** —  
**Implemented in:** migration `0094_assistant_sessions`; `models/assistant.py` (`AssistantSession`, `AssistantMessage`), `assistant/store.py`, `engine/storage.py` (`assistant_sessions`, `assistant_messages`)  
**Affected chapters:** arc42 [9](../arc42/09-architecture-decisions.md)

Card #258, the storage half of "Assistant 6" (#175). The run of a session (loop, limits, stop, events) is card #268.

## 1. Context

A session of the assistant ([ADR-125](125-the-definition-of-the-assistant.md)) runs without a card and without an execution, so the steps of an execution (`run_node_results.detail`) cannot hold its transcript. It needs rows of its own.

## 2. Decision

### 2.1 Two tables (migration 0094, `CREATE TABLE` only)

`assistant_sessions`: `id` (uuid), `started_at`, `ended_at` (null while running), `status` (`running`, `done`, `stopped`, `failed`, `limit`), `origin` (the word `assistant`), `title` (the first message cut to 60 characters), `definition` (JSON), `tokens_in`, `tokens_out`, `error` (at most 200 characters); index on `started_at`.

`assistant_messages`: `id`, `session_id` (foreign key, `ON DELETE CASCADE`), `seq` (from 1), `role` (`user`, `assistant`, `tool`), `text`, `tool_calls` (JSON list of `{name, arguments, ok}`), `tokens`, `created_at`; unique `(session_id, seq)`. No existing table is rebuilt, so the guard views are not touched.

### 2.2 No secrets

The `definition` is the frozen definition reduced by `snapshot_of` to the provider NAME, the model, the limits, the tools and `allow_writes`: no system prompt, no base URL, no secret name. `create_session` also passes it through `changes.recorder.clean`, which hides the value under a key that names a secret (`***`). The numbers under `limits` are exempt: `token_budget` contains "token", and a number is no secret. The arguments of a tool call are parsed when they are JSON text, cleaned the same way and cut to 200 characters; the result of a tool is a message of role `tool` and is only cut. This is a net: a secret in a free text (the user's message, a tool result) cannot be recognised, so the run (card #268) must not put secret values into messages (it resolves them only for the provider call).

### 2.3 Retention

The newest **50 sessions** stay (`MAX_SESSIONS`); creating one more deletes the oldest, and the messages follow by the cascade. A message text is cut to **20000 characters** and ends with the marker `\n[cut]` (the total stays within the limit). Both are constants, not settings. Under ADR-084 the tables are **visible**: the cleaning pass never touches them, only the cap and `delete_session` remove rows.

### 2.4 The service

`assistant/store.py`: `create_session`, `append_message` (the next `seq` is the highest plus one), `finish_session`, `list_sessions` (newest first, `limit` 1 to 200, `offset`), `get_session` (with the messages in order), `delete_session`. They work in the caller's transaction (flush, no commit). An unknown role or final status is a `ValueError`, an unknown session a `SessionNotFoundError`. What a session writes elsewhere uses `Author("assistant", name)`; that is not part of this card.

## 3. Consequences

- No route, no UI, no event and no loop yet: nothing writes these tables until card #268.
- A running session is not protected from the cap; with 50 kept and one session at a time it is never the oldest.
- A crash leaves a session `running`; closing such sessions at start is for card #268.
- Datetimes are stored naive, as in the other tables.
