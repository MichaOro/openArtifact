# ADR-165: The GitHub MCP node reads the repository tolerantly and keeps a search budget

**Status:** Accepted  
**Date:** 2026-12-09  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-041](041-github-and-postgres-nodes.md) (the GitHub MCP node no longer passes the arguments of the model on untouched)  
**Amended by:** [ADR-166](166-the-github-mcp-node-reads-code-from-a-throw-away-copy-of-the-run.md) (the reads of code are answered from a copy of the run)  
**Implemented in:** `openartifact/agents/github_scope.py` (reading of owner and repository, the bound repository, the budget, the conversion of GitHub's answers), `openartifact/agents/tools.py` (`_github_tools`: `open_toolbox` builds the GitHub tools through it), `openartifact/agents/mcp_client.py` (`McpServer.call_hidden`), `openartifact/graph/nodes/github_tool.yaml` (four settings), `openartifact/i18n/locales/de.json`, `tests/test_github_scope.py`, `tests/test_github_tool.py`, `tests/test_handbook_examples_agent_tools.py`, `tests/mcp_support.py`; no migration, no route  
**Affected chapters:** the handbook page *GitHub MCP* (`docs/handbook/node-github-tool.md`)

## 1. Context

An agent that is given a repository in its prompt used the GitHub MCP node badly. A dry run of a card (54 turns, about 1.45 million prompt tokens, 55 calls of the node, 34 of them failed) shows two causes:

- **The repository was written in the wrong shape.** The card field held only the name of the repository. GitHub's tools want `owner` and `repo` as two separate values, each a single path segment. The agent put `owner/repo` into `owner` seven times and got `invalid owner: must be a single URL path segment`. It then gave up reading files and searched.
- **The searches ran into GitHub's limits.** Twenty-seven of the failures were `GitHub API rate limit exceeded. Retry after 27-46s`, all on `search_code` (38 calls in about 80 seconds). GitHub allows 9 code searches and 30 other searches per minute for one token (docs.github.com, *Rate limits for the REST API*). The limit is per token, so every run that uses the token shares it.

What the code did about it before this decision, checked in `agents/tools.py` and `agents/mcp_client.py`: the node opens GitHub's remote server (`GITHUB_MCP_URL`) with the token as bearer, lists its tools, filters them by *Tools to include* and by the read-only hold, and hands each tool to the model with the schema the server gave. A call goes to the server exactly as the model wrote it (`_mcp_call`). Nothing reads, corrects, counts or limits the arguments, and the answer comes back as the server wrote it.

Two things in the card text that proposed this change did not hold and are settled here:

- A reference such as `${card.repository}` in the settings of a **tool node** was resolved nowhere. The settings of a node that runs are resolved by the engine; the tool nodes of an agent are frozen into it as they are and `open_toolbox` used them as they were. The prompt of the agent resolves its references itself (`agents/render.py`), the tools did not.
- The card asked for the owner of the token "through the same connection or the REST API". The connection offers the tool `get_me`, but the node's *Tools to include* may leave it out, and `McpServer.call` refuses a tool that is not offered. The lookup therefore needs a way to ask the server for a tool that the model does not see.

## 2. Decision

**The action and its prompt stay generic.** The card supplies the repository through a reference in the prompt, as before. The node adds no check of its own and never ends a run because of a missing or wrong repository: a tool answers with a plain sentence and the agent reports it.

### 2.1 Tolerant owner and repository

A tool of the server that has both parameters `owner` and `repo` (found in its schema, not by name) is called through a function that reads them first. The reading is a plain function of two texts (`read_repository`); a table test pins it.

| The agent wrote | Read as |
|---|---|
| `owner` = `MichaOro`, `repo` = `openArtifact` | as written (no note) |
| `owner` = `MichaOro/openArtifact` (and `repo` empty or the same name) | owner `MichaOro`, repo `openArtifact` |
| `repo` = `MichaOro/openArtifact` | the same; the full form wins over an `owner` that disagrees |
| `owner` = `https://github.com/MichaOro/openArtifact`, with `.git`, a trailing slash, a deeper path (`/tree/main/x`), `http`, `www.`, `git@github.com:o/r.git` | the first two segments of the path |
| `repo` = `openArtifact`, no `owner` | owner is the login of the token's user |
| `repo` = `openArtifact.git` | repo `openArtifact` |
| an address of another host, or a segment with characters a GitHub name cannot have | no call: one sentence says what was not understood and shows the form that works |

- **The login of the token** is asked once per run through `get_me` on the same connection (`McpServer.call_hidden`, which does not require the tool to be offered and is used for nothing else) and kept for the run. When the server has no such tool or does not answer, the answer says that the owner was needed and could not be found and asks for `owner/repo`.
- **The answer says what was corrected:** `Read as owner MichaOro, repo openArtifact.` in front of the result (after it when the result is an error, so that it still starts with `Error:`). A call that was written right gets no note.
- **A repository that does not exist or that the token cannot see:** when a call with `owner` and `repo` fails with GitHub's not-found answer, the node asks `list_branches` for that repository (one more read, no search). If that is not found either, the answer is one sentence: `The repository O/R was not found, or the token cannot see it. ...`, and the agent can report it as an open point. If the probe works, the original answer stands (the issue or file was missing, not the repository). No exception reaches the run in either case.

For the tools that carry `owner` but need only the repository name, `owner` is no longer *required* in the schema the model reads, and its text says what may be given.

### 2.2 An optional fixed repository on the node

Two settings, **Owner** and **Repository** (`owner`, `repository`), both optional, empty by default, text that may point at a card field (`names: card_field`, stored as text or `${card.NAME}`). *Repository* alone may be `owner/repo` or an address; *Owner* then only fills what is missing.

- **Empty (default):** the arguments of the agent are used (2.1). The action stays generic.
- **Set:** every tool with `owner` and `repo` is **bound**. Both parameters are removed from the schema the model reads and from `required`, the description says which repository the tool works on, and the call sends the node's values whatever the model passes. The agent cannot read another repository through them. The values are resolved when the toolbox opens, with the card of the run (`ToolContext.view`, the same `render` the prompt uses).
- **A bound node whose reference does not resolve or is empty on this card** stays bound and answers `The repository of this node is not set on this card (...)`. It never falls back to the model's arguments: a setting the owner made must not silently become the opposite.
- **Search queries are narrowed too.** `search_code`, `search_issues`, `search_pull_requests` and `search_commits` take the repository as a qualifier inside the query text. A bound node removes `repo:`, `org:` and `user:` qualifiers from the model's query and appends `repo:O/R`. `search_repositories`, `search_users` and `search_orgs` look for repositories and people, not inside one, and are not changed.

### 2.3 A call budget per token

GitHub's search limits are per token and shared by every run, and the node is opened once per run, so the counter lives in the process (`github_scope.BUDGET`, in memory; the instance is one process per data directory, [ADR-094](094-one-process-per-data-directory-lock.md)) and is keyed by a hash of the token, never the token. Nothing is stored.

- **Two groups:** `search_code` (default **6** a minute, below GitHub's 9) and **every other tool whose name starts with `search_`** (default **20** a minute, below 30): on the server's current list `search_repositories`, `search_issues`, `search_pull_requests`, `search_users`, `search_orgs` (and `search_commits` should it be offered). The rule is by name prefix so that a tool the server adds follows without a change here. Tools that do not search are not counted.
- **A sliding window of 60 seconds.** A call that finds the group used up is **not sent**. It is answered at once: `Search budget used up, available again in 38 s. Do not repeat this call now: use other tools (for example read files directly) or continue with other work.` The agent never waits and the node never sleeps. The budget is used by calls that were sent, successful or not.
- **GitHub's own answer** (`rate limit exceeded`, `Retry after 27-46s`, also a secondary limit) is turned into the same sentence with the larger number of seconds, and the group is held closed for that time, so the next calls are answered locally. The wait is 60 s when the text names none.
- **Settings:** *Code searches per minute* (`search_code_per_minute`, 6) and *Other searches per minute* (`search_per_minute`, 20), whole numbers from 1 to 600, level Advanced. GitHub's numbers (9 and 30) are written in the handbook, not read at runtime.

An answer of the budget or of the reading of the repository is a sentence, not an `Error:`: the step does not count it as a failed tool call, the agent reads it as information.

## 3. Consequences

- The model sees `owner` and `repo` in the schema of a bound node no more; the tool descriptions the server gives are kept and the node adds one sentence. The node kinds golden changes (four settings).
- A second process on the same token (another instance, another machine, the person using GitHub at the same time) is not seen by the budget. The numbers are 6 and 20, below GitHub's, so a small outside use does not break it, and GitHub's own answer is converted when it comes.
- The probe after a not-found answer costs one call of `list_branches` and only in that case. An empty repository answers the probe with an empty list: it is not reported as missing.
- The narrowing of search queries is a text rule: a qualifier written in a form the rule does not read (a quoted value, `repo:"a/b"`) is passed on. The `owner` and `repo` parameters that some search tools have are bound in any case.

## 4. Left to a later decision

Cloning the repository for work that needs many files (a read of the whole tree without search) builds on this: the bound repository and the budget stay as they are. It is not part of this decision.
