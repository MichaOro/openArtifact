# ADR-124: The handbook in the image and its read tools `search_docs` and `read_doc`

**Status:** Accepted  
**Date:** 2026-12-01  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-079](079-openartifact-mcp-tool.md) (two read tools more in the one set)  
**Amended by:** —  
**Implemented in:** `openartifact/handbook/` (the chapters, `index.py`: loader, search, cut of a section), `api/board_tools.py` (`search_docs`, `read_doc`), `agents/board_tool_names.py` (`READ_TOOLS`), `tests/test_handbook.py`  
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
