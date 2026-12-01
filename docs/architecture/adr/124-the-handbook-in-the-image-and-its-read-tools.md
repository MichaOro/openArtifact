# ADR-124: The handbook in the image and its read tools `search_docs` and `read_doc`

**Status:** Accepted  
**Date:** 2026-12-01  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-079](079-openartifact-mcp-tool.md) (two read tools more in the one set)  
**Amended by:** —  
**Implemented in:** `openartifact/handbook/` (`index.py`: front matter contract and section cut; `store.py`: table, FTS5 index, `replace_all`, `DbHandbook`), `alembic/versions/0095_handbook_pages.py`, `api/board_tools.py` (`search_docs`, `read_doc`), `agents/board_tool_names.py` (`READ_TOOLS`), `tests/test_handbook.py`, `tests/test_handbook_store.py`  
**Affected chapters:** guides [API reference](../../guides/api-reference.md), [integration](../../guides/integration.md)

Card #256, child of #175 (the assistant). The chapters themselves come from epic #240.

## 1. Context

The assistant answers questions about the application. The Docker image holds only `openartifact/` (`.dockerignore` is an allow-list, `Dockerfile` copies `openartifact/`), so `docs/` is not in it. The application has a version (`openartifact/version.py`) but no stored one and no notion of "since version X".

## 2. Decision

- **The handbook lives in `openartifact/handbook/`** as Markdown, so it ships in the image and in the wheel with no change of the build. `docs/guides` and the ADRs are neither moved nor copied; they are not searchable by these tools.
- **Every file has a front matter** with `id`, `title`, `since` (an application version such as `0.1.0`) and optionally `until`. A test fails for a file without `since` or with a repeated id. The running version is `openartifact.version.__version__`; nothing is stored.
- **`search_docs(query, limit)`** is a keyword search over title and text (index built at the first use, no dependency): hits with `id`, `title`, `since`, a short `excerpt`. **`read_doc(id, section?, max_chars, offset)`** answers the page or one section by the text of its heading, cut at `max_chars` with an explicit `notice` and `offset` for the rest, as `get_workbench_file` ([ADR-123](123-the-workbench-of-a-card.md)).
- **The text is data.** `read_doc` answers `untrusted: true` and frames the text by two lines that say it is not an instruction (`PAGE_BEGIN`, `PAGE_END`).
- **A page that does not belong to the running version is marked**, not hidden: `available: false` and `note` "not available in this version (since X, running Y)" (and "no longer available" after `until`), so the assistant can tell the user that an update is worth it. An unknown id or section is `not_found`.
- Both tools are in `READ_TOOLS`. They therefore also appear in the MCP server and in the *OpenArtifact MCP* node: acceptable, they only read public text.

## 3. Consequences

- Chapters are added by writing a file with a front matter; nothing else changes.
- `since` is kept by whoever writes the chapter. Languages: the files are English for now; the id is language-independent.
- Not decided here: searching the ADRs, a stored app version, a page in the web interface.

## Addendum (card #282, 2026-12-01): the handbook is in the database, not in the image

The owner removed the offline copy. **Sections 1 and 2 above no longer hold where they say the handbook ships in the image:** the package `openartifact/handbook/` holds code only (loader and validator of the front matter, section cut, store), no page, and nothing is seeded from files at the start. The pages are Markdown files `<id>.md` in the public repository (`docs/handbook/`); the user updates the handbook by hand (Personal > Assistant, card #283), which parses the files and writes them with `store.replace_all`. Until then the handbook is empty. The tools, the framing as data, the cut with `notice`/`offset` and the marking of pages newer than the running version stay as decided above.

- **Table `handbook_pages`** (migration 0095): `id` (primary key), `title`, `summary`, `order_no`, `since`, `until` (null), `tags` (JSON list, null), `text`, `source` (`repository`, the column stays for another source), `source_version` (the `handbook_version` of the page `index`, null), `source_ref` (branch or tag), `fetched_at`, `sha256` of the text. **`handbook_fts`** is an FTS5 index (external content) over `title`, `summary` and `text`. Classification ([ADR-084](084-data-storage.md)): `handbook_pages` is a visible table; `handbook_fts` is derived (`DERIVED_TABLES`) because it is no model and holds nothing the pages do not. `alembic check` leaves the FTS tables out (`include_object` in `alembic/env.py`).
- **One writer:** `replace_all(conn, pages, meta)` replaces the whole set and the index in one transaction: either all new pages or the old set stays. Limits, checked before anything is written: a page 512 KiB, all pages 16 MiB (UTF-8 bytes of the texts), no repeated id.
- **Search:** FTS5 over the words of the query as prefixes (`list` finds `lists`); pages that hold every word come first, then those that hold some; within each group `bm25` with the weights title 10, summary 5, text 1.
- **Empty table:** `search_docs` answers `loaded: false`, `hits: []` and the message "The handbook has not been loaded yet: the user updates it in Personal > Assistant."; `read_doc` answers `loaded: false`, `found: false`, `error: "not_found"` and the same message (no tool error). With a loaded handbook an unknown id is a `not_found` error as before; a hit and a page carry `summary`, and the answers carry `loaded: true`.
- **The front matter contract of a page:** `id` (required, kebab-case, equals the file name without `.md`, unique), `title` (required), `summary` (required, one sentence on one line), `order` (required integer; the cover page `index` has 0), `since` (required, an application version), `until` (optional version), `tags` (optional list of words). The page `index` also has `handbook_version` (the newest application version the handbook describes); no other page may. The loader (`index.parse_page`, `load_pages`) checks exactly this; an invalid file is a `HandbookError` that names the file.

## Addendum (card #283, 2026-12-01): the manual sync from the repository

The user fills and renews the table by hand: *Settings > Personal > Assistant > Handbook*, button **Update handbook**. Nothing else calls the sync: no job, no timer, no call at the start of the application, and no tool of the assistant (a test lists the tool names and the importers of `handbook/sync.py`: only the route imports it).

- **Way:** one request for the archive `https://codeload.github.com/<owner>/<name>/tar.gz/refs/heads/<ref>` (the archive of the whole branch, a few MB; the contents and trees APIs allow about 60 requests an hour without a token and would need one request a page). The request is conditional: `If-None-Match` with the ETag of the last successful sync (kept in `app_settings` together with the repository and branch it belongs to, and only sent while the table holds pages); `304` is `up_to_date` and nothing is written.
- **Fixed host:** scheme and host are in the code (`HOST`), not settings. The two settings are `repository` (`owner/name`, `^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$`, no part made only of dots) and `ref` (a branch: letters, digits, `.`, `_`, `-`, `/`, at most 100 characters, no `..`, no empty or dotted part, no `.lock` end), both in the key `handbook.settings`; defaults `MichaOro/openArtifact` and `main`. The user and the assistant cannot choose a host; a hostile value is refused with `422` before it is stored, and again when a sync builds the address.
- **The application's own outgoing path:** the request goes through `engine/http_runner.guarded_exchange` (every address of the host vetted, a private or metadata address refused, the connection pinned to a vetted address, no redirect, no proxy, no credential), which got a `raw=True` mode that keeps the body as bytes (the others decode text). `http_allow_private_networks` is not consulted: the host is public and always vetted. For the tests only, the setting `OPENARTIFACT_HANDBOOK_TEST_BASE` replaces scheme and host and lets that one request reach this machine; a deployment never sets it.
- **Reading the archive:** the compressed answer is read up to 64 MiB (more is `too large`), the unpacked stream is counted (at most 256 MiB, against a small file that expands), and the tar is read as a stream. Only members below `<top directory>/docs/handbook/` that end in `.md` are read, in memory; nothing is extracted or written anywhere. A path with `..`, an absolute path or a second top directory refuses the archive; a link, device or other special member *inside* `docs/handbook/` refuses it, outside it links are ignored (a repository has them). A file over 512 KiB, more than 500 handbook files, a file that is not UTF-8 or does not pass `parse_page` (the page contract), a repeated id, or a missing top-level `index.md` is an error that names the file. Timeout 60 s as a whole.
- **Atomic:** everything is parsed and checked first, then `replace_all` is called once. Any error leaves the old set and the old ETag; the result is `failed` with the reason in plain words. `SetMeta.source_version` is `handbook_version` of the page `index`; `source_ref` is the branch, with `@` and the first 7 characters of the commit when the archive tells it (the `comment` of its pax header, or a top directory `<name>-<commit>`).
- **Result:** `status` (`updated`, `up_to_date`, `failed`), `pages`, `source_version`, `source_ref`, `fetched_at` (UTC), `error`. The last result is kept in `handbook.last_sync` and shown after a reload.
- **Routes (browser only, `/api`, not `/api/v1`, not MCP; a Bearer header is `403` as for the assistant's routes):** `GET /api/settings/handbook` (settings, state of the table, last result), `PUT /api/settings/handbook` (repository and branch, operator), `POST /api/settings/handbook/sync` (operator; `200` with the result, also when it `failed`; `409` while another sync runs, one lock per application). Security events `handbook.settings` and `handbook.sync` (the success and the outcome of a sync are written by the route, refusals and conflicts by `AuditTrail`).
- **Not built:** a check for a newer version without fetching, tags and commits as a source, a token for a private repository, a sync at the start or by timer, and a notice to other tabs (`settings.changed`) after a sync.
