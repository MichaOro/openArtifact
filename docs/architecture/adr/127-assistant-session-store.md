# ADR-127: The storage of assistant sessions (tables, service, retention)

**Status:** Accepted  
**Date:** 2026-12-01  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-084](084-data-storage.md) (two tables that the user can see, removed only by their cap)  
**Amended by:** [ADR-141](141-the-assistant-and-the-agent-node-share-one-turn-loop-and-one-sink.md) (proposed: the transcript is written while the session runs)  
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

The newest **50 sessions** stay (`MAX_SESSIONS`); creating one more deletes the oldest, and the messages follow by the cascade. A message text is cut to **100000 characters** (the standard length, [ADR-142](142-one-standard-length-for-content-strings-and-long-values-are-files.md); it was 20000 for the model and the tools) and ends with the marker `\n[cut]` (the total stays within the limit). Both are constants, not settings. Under ADR-084 the tables are **visible**: the cleaning pass never touches them, only the cap and `delete_session` remove rows.

### 2.4 The service

`assistant/store.py`: `create_session`, `append_message` (the next `seq` is the highest plus one), `finish_session`, `list_sessions` (newest first, `limit` 1 to 200, `offset`), `get_session` (with the messages in order), `delete_session`. They work in the caller's transaction (flush, no commit). An unknown role or final status is a `ValueError`, an unknown session a `SessionNotFoundError`. What a session writes elsewhere uses `Author("assistant", name)`; that is not part of this card.

## 3. Consequences

- No route and no UI yet; the run is in the addendum (section 4).
- A running session is not protected from the cap; with 50 kept and one session at a time it is never the oldest.
- A crash leaves a session `running`; closing such sessions at start is for card #268.
- Datetimes are stored naive, as in the other tables.

## 4. Addendum (card #268, 2026-12-01): the run of a session

`assistant/session.py` runs a session with the turn loop of the agent runtime (`agents/loop.py:run_turns`), without a pipeline, a card or an execution. `run_node` is not used: it fills the user prompt as a template (a `${...}` in the user's message would be resolved) and takes one prompt, no history.

- **API (no route yet):** `start_session(app, first_message) -> id`, `send_message(app, id, text)`, `stop_session(app, id) -> bool`, `wait_session`, `recover()`. The run is a background task; the registry is `app.state.assistant_run`.
- **One at a time:** a second start or message while one runs raises `AssistantBusyError` (the place is claimed before the first `await`). The emergency stop being on refuses a start (`AssistantError`, the message of `stop_switch`).
- **Toolbox, an allow-list:** `allowed_names` keeps the frozen names that are on `assistant.config.allowed_tools()`, are no run-only tool and, unless *Allow writes* is on, no write tool; `board_toolbox.board_tools` builds only those from `BoardTools(channel="assistant")`. A name outside is not offered and the loop answers a call of it with "there is no tool named ...". The channel `assistant` acts as `Author("assistant", "Assistant")` and, having no run, is held to the rules of `mcp` (a card that is processed is locked for it); cards it creates count as made by the MCP channel until a later card needs a value of its own.
- **Limits:** the iterations, the token budget and the total time of the frozen definition are the `Budget` of the loop. A limit does not fail the session: the model writes a last answer without tools and the session ends as `limit` (`done` when no limit was hit, `failed` when a request failed for good).
- **Stop and emergency stop:** `run_turns` looks at neither. `stop_session` cancels the loop; a watcher task of the session reads the emergency stop every `WATCH_SECONDS` (1 s) and cancels it too. Both end the session as `stopped` (the emergency stop with the error "Emergency stop"); what was done up to then is stored.
- **Transcript:** the user's message first, then per request the assistant message with its tool calls (name, cleaned and cut arguments, ok) and one `tool` message per result. *Changed by [ADR-141](141-the-assistant-and-the-agent-node-share-one-turn-loop-and-one-sink.md): the messages are written while the loop works, round by round, not when it has ended; a stop, a restart and a crash keep every round written so far, and a tool result is stored as the model read it.* (Until then: written when the loop had ended, so a crash kept only the user's message.) A continued session (`send_message`) is set back to `running` (`store.reopen_session`), the token totals add up, and the model reads only the user messages and answers of the transcript, not the tool calls (their arguments are cut in the store).
- **Secret:** the provider's key is resolved like `_with_secrets` and masked (`mask_text`) in every text before it is stored, in the error and in the tool results; the log filter is on while the run lasts.
- **Events:** `assistant.turn` and `assistant.tool_call` carry the session id, the turn, the state, counts, tokens and the tool name; never an argument, a result or a text (an error is only `true`). No page listens yet (`SERVER_ONLY`).
- **Recovery:** `recover()` runs at the start of the application beside `engine.recover()` and sets every `running` session to `failed` with the error "Interrupted by restart" (`store.close_running`).

## 5. Addendum (card #262, 2026-12-01): the routes, reachable from the application window only

`api/assistant_chat.py` (`/api/assistant/sessions...`, listed in `docs/guides/api-reference.md`) puts the session of section 4 behind HTTP: start, message, stop, confirm-start, list, read, delete. The router is mounted on `/api` only (`app.py`), not on `/api/v1` and not in the MCP server; `tests/test_assistant_routes.py` checks the OpenAPI document and the MCP tool list.

- **The gate:** the dependency `browser_only` refuses with `403` ("The assistant is only available from the application window.") every request for which `security.principal` is set, i.e. every request with a valid Bearer header (the environment token or a managed token). This is the existing rule "only a bearer header makes a principal: a session cookie is the browser". A wrong token is refused earlier with `401` by the access gate. Limits: it separates a Bearer header from a cookie; it does not tell a person from a script that holds the session cookie (the cookie is `HttpOnly` and `SameSite=Strict`), and with no token configured at all the instance is open for every route, these included.
- **No stream:** a start returns the id at once and the page polls `GET .../{id}`; the events `assistant.turn` and `assistant.tool_call` need no listener yet.
- **Confirm start:** `POST .../confirm-start` calls `start_grant.grant_start` for the session that runs now in this process (`session.is_running`), else `404` or `409`. With card #275 `POST .../messages` takes an optional `confirm_start` (default false) that grants the token to the NEW run (after the claim, before the first model turn; revoked at its end, and at once when the claim fails): the panel's Confirm click needs it, because the run that asked for a start has ended. These two routes are the only callers of `grant_start`, and both exist only on this browser-only router, so a token or a text the model reads cannot make a confirmation.
- **Audit:** `assistant.start` and `assistant.confirm_start` are security events (`api/audit.py`), also when the gate refuses them (`refused`).
- **Errors:** `409` for a running session, the emergency stop or a session that does not run; `422` for a blank or over-long message (at most the system's body limit, 100000 characters since card #429; the first version took 4000) and for a definition that cannot run (the message of `freeze_assistant`); `404` for an unknown id; `DELETE` refuses a running session.

## 6. Addendum: clearing the history

`DELETE /api/assistant/sessions` (`store.delete_finished`) removes every session whose status is not `running` with its messages (the cascade of section 2.1) in one statement, so a session that runs is never touched, also when it ends or a message reopens a session meanwhile; the answer is the number removed. It is a browser route like the others of section 5 (`403` for a Bearer header) and is not offered to the assistant as a tool: the assistant does not delete its own transcript. It writes no security event, as the delete of one session does not. The panel asks with its confirmation window first; there is no undo and no recycle bin. The sessions held are only these two tables, so nothing else hangs on a session.
