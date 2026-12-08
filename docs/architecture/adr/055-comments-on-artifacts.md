# ADR-055: Comments on artifacts

**Status:** Accepted  
**Date:** 2026-11-23  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-051](051-managed-credentials.md) (a managed token also says who is calling), [ADR-054](054-node-kinds-as-yaml-manifests.md) (a 20th kind)  
**Amended by:** [ADR-058](058-activity-log-of-artifacts.md), [ADR-077](077-markdown-in-long-texts.md), [ADR-103](103-questions-to-the-user.md), [ADR-105](105-yes-no-question-resumes-the-pipeline.md), [ADR-111](111-artifact-node-changes-cards.md), [ADR-126](126-change-log-of-definitions.md), [ADR-154](154-the-artifact-node-reads-with-get.md)  
**Implemented in:** migrations 0041 (`task_comments`) and 0042 (kind `artifact`); `models/board.py` (`TaskComment`), `comments/` (`schemas.py`, `service.py`), `api/comments.py` (one router factory for `/api/tasks/{ref}/comments` and `/api/v1/artifacts/{ref}/comments`), `api/mcp.py` (`list_comments`, `add_comment`), `security.py` (`principal`, `managed_token_name`), `credentials/service.py` (`verify` returns the name), `engine/artifact_runner.py`, `graph/nodes/artifact.yaml`; `static/js/tasks/comments-tab.js`, `static/js/components/avatar.js` (the author's avatar; the kind is its icon and accessible name, `initials` is reserved for people later), `static/css/avatar.css`, `comment-format.js`, `comments-api.js`, `templates/components/comments_panel.html`, `static/css/comments.css`; tests `tests/test_comments.py`, `tests/test_artifact_node.py`, `tests/js/comment-format.test.mjs`, `tests/e2e/test_comments.py`  
**Affected chapters:** guides [concepts](../../guides/concepts.md), [execution nodes](../../guides/execution-nodes.md), [API reference](../../guides/api-reference.md), [integration](../../guides/integration.md), [credentials](../../guides/credentials.md)

## 1. Context

A card had a title and a body and nothing else: no place for a person, a script or an agent to say what it found, asked
or did. There is also no user management, so "who wrote this" cannot come from a login. Pipelines that hand work from one
agent to another need exactly such a place.

## 2. Decision

- **A comment** is plain text (1 to 100000 characters, line breaks kept; 65536 until 2026-11-29) with a kind (`user`, `api`, `mcp`, `run`,
  `system`), an author name (at most 64 characters), and for a pipeline node the execution it came from. It belongs to one
  artifact and goes with it (`ON DELETE CASCADE`). The UI shows it with `textContent` and `white-space: pre-wrap`: never
  as markup (markdown may come later without a data change).
- **Who writes is decided by what authenticated the request, never by what the caller says:**
  the browser is kind `user`, name "You"; a request with a **managed token** (ADR-051) is written under the token's *name*
  (kind `api` or `mcp` by the way in) and an `author` in the body is ignored; only the **environment token** may pass
  `author` (1 to 64 characters), else the name is `api` or `mcp`. The gates (`AccessGate`, `TokenProtected`,
  `require_api_token`) put the principal into a context variable (`security.principal`); `CommentService` reads it.
  `CredentialService.verify` therefore returns the credential's name (or `None`) instead of a bool.
- **One service, four ways in:** `CommentService` (list, add, update, delete) is used by the browser's API, `/api/v1`,
  the MCP tools and the Artifact node. It publishes `comment.created`, `comment.updated`, `comment.deleted`; the artifact
  dialog follows them. Refusals use the usual 404/422. The owner may edit or delete any comment (there are no accounts to
  restrict it to); an edited one shows "edited" (`updated_at` differs from `created_at`).
- **The Artifact node** (`artifact`, label "Artifact", the label lives only in the manifest) has two operations on the
  artifact **the run belongs to and no other** (there is no setting for a target, and the executor takes the id from the
  run, not from the node): *Get comments* (the newest N, default 20, at most 100; every body cut to a number of characters
  and the transcript to a total, so the 4 KiB output of a node and the 64 KiB context hold; `data.comments` is a list of
  `{author, kind, body, at}`, and the output says how many older ones were left out) and *Add comment* (text with
  `${node...}`, `${var...}`, `${card...}`; `${secret...}` is refused when the node is saved; the author is the node's
  name, the kind `run`, the execution is recorded and the UI links to it).

## 3. Consequences

- Positive: a place for notes between people, scripts and agents with a trustworthy author for tokens; one code path; the
  node needs no new permissions (no secrets, no network).
- Negative: the browser's "You" is not a person; with no accounts, anyone who can open the board can edit any comment.
  A managed token's comments are only as attributable as the token is private. Renaming a token later does not rename the
  comments it wrote (the name is copied, like an execution's pipeline name).
- Not done: markdown, mentions, a badge on the board card, notifications, comment attachments, per-comment permissions.

## 4. Options considered

- **The caller names itself:** simplest, but any script could write as "You" or as another agent. Refused: the name must come from the credential.
- **A foreign key to the credential:** would break when a token is deleted; the name is copied instead.
- **Comments as an artifact field:** a field is one value; comments are a list with authors and times.

## Update (2026-11-26): Markdown in the long texts

A comment is Markdown by convention from now on: bold, italic, strikethrough and bullet lists are drawn, the rest stays literal, and the comment box has the Markdown bar. The stored text is unchanged ([ADR-077](077-markdown-in-long-texts.md)).

## Addendum (2026-11-28): only the writer edits a comment

The owner decided that **only your own contributions may be changed**, and an answer never. The rule lives in one place (`comments/schemas.py` `edit_refusal`) and is enforced on the server for every way in:

- A comment of the kind `answer` is never edited (it was acknowledged; changing it would violate the history, ADR-103). A comment of the kind `question` is never edited either (a node wrote it, not a person).
- A `comment` is edited only by its own writer: the caller has the same author kind **and** the same name as the comment (the browser is `user` / "You", a managed token is `api` or `mcp` under its own name, the administrative token is `api`; two tokens with different names are different writers). A comment written by a run, the system or another channel is not the browser user's to edit.
- A refused edit is `403` with the code `not_editable` and the plain message *You can only edit your own comments*, *An answer cannot be edited* or *A question cannot be edited*; the comment stays as it is.
- Every read says it: a comment has `editable` (bool), computed for the caller of that request (`/api/tasks`: the browser, `/api/v1`: the token). The events `comment.created` and `comment.updated` go to the browser and carry `editable` for the browser. The Comments tab shows the *Edit* entry of the menu only when `editable` is true and never in the read-only window of an archived card: the client does not guess who wrote a comment.
- **Deleting is unchanged** (any comment of a card that is not archived; the owner has not decided yet). MCP has no tool to edit a comment, so nothing changes there; `list_comments` shows `editable: false` because the MCP token cannot edit.

## Addendum (2026-11-28): who may delete a comment

Deleting follows the rule of editing: only the writer's own comments (same author kind and name) may be deleted, and an **answer** and a **question** never: an answer is not a comment but part of the history (it was acknowledged and may have started a run), a question was written by a node. A refusal is `403` with the code `not_deletable` and the plain reason; nothing changes. Every comment says `deletable` for the caller, like `editable`; the page offers *Delete* only then, and a comment with neither has no menu. The application itself (`SYSTEM`) is not refused. The first version of this rule (the same day) had left deleting open; the owner decided it.
