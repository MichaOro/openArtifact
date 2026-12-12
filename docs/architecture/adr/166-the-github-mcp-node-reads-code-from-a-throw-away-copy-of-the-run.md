# ADR-166: The GitHub MCP node reads code from a throw-away copy of the run

**Status:** Accepted  
**Date:** 2026-12-09  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-165](165-the-github-mcp-node-reads-the-repository-tolerantly-and-keeps-a-search-budget.md) (the tools `get_file_contents` and `search_code` are answered here when a local copy can answer them; the budget counts only what goes to GitHub)  
**Amended by:** —  
**Implemented in:** `openartifact/agents/github_copy.py` (download, safe extraction, the copies of a run, the sweeper), `openartifact/agents/github_local.py` (the reads: file, directory, search, `find_files`), `openartifact/agents/github_search_job.py` (the query and the search, standard library only, run in a child process for a regular expression), `openartifact/agents/github_scope.py` (`GithubTool` routes), `openartifact/agents/tools.py` (`_github_tools`, the copies closed with the toolbox, `ToolContext.copy_root`), `openartifact/agents/mcp_client.py` (`includes`), `openartifact/agents/runtime.py` (the notes of the step), `openartifact/engine/executors.py` (`Limits.github_copies`), `openartifact/lifecycle.py` (`start_recover` sweeps), `openartifact/graph/nodes/github_tool.yaml` (one setting), `openartifact/i18n/locales/de.json`, `tests/test_github_copy.py`, `tests/test_github_local.py`, `tests/test_github_routing.py`, `tests/github_copy_support.py`; no migration, no route  
**Affected chapters:** the handbook pages *GitHub MCP* (`docs/handbook/node-github-tool.md`) and *GitHub MCP, reading code from a local copy* (`docs/handbook/node-github-tool-copy.md`)

## 1. Context

After [ADR-165](165-the-github-mcp-node-reads-the-repository-tolerantly-and-keeps-a-search-budget.md) the GitHub errors of an agent were gone and the budget held. A real run of an agent on a one-line CSS bug still made 48 `search_code` calls (10 reached GitHub, 38 were answered by the budget), 54 iterations and about 1.49 million prompt tokens. The agent searches because it has no cheap way to look at code: the only reads GitHub's remote server offers are one request per file or directory and a search that is limited per token. A human, or a coding tool, works on a local checkout and meets no limit.

What the code did before this decision (read in `agents/tools.py`, `agents/github_scope.py`, `agents/mcp_client.py`): the toolbox of an agent node is opened for the run (`open_toolbox`, an async context manager that holds an `AsyncExitStack`), connects to GitHub's server, and gives each of the server's tools to the model behind a `GithubTool` that normalises owner and repository, binds a fixed repository and counts searches. Every call went to the server.

Where the card text that asked for this change did not hold, it is settled here:

- *"A clone in a job of the runner."* A job of the runner runs without network on this instance (`OPENARTIFACT_CODE_NETWORK_ALLOWED` is off by default), a job per read is heavy (a process and a mount per call), and nothing in a job gives the agent a faster answer than a read in the process. See the options below.
- *"A shallow clone."* GitHub serves an archive of one commit (a tarball) from the normal REST API. It needs no `git`, it is one request, and it is counted against the ordinary limit (5,000 an hour), not the search limit.
- *"Read tools with a line range."* The owner decided that the agent stays a plain user of the tool: same names, same arguments. A line range would be a new argument; it is not added (see 4).

## 2. Decision drivers

- The agent does not know which way an answer came. The tool decides: what can be answered locally is answered locally, the rest goes to GitHub.
- Nothing is kept. The copy lives as long as the toolbox of the node run and is gone when the run ends, fails or is stopped; leftovers of a crash are removed when the application starts.
- A repository of unknown content is read as data and is never executed.
- Smallest change: the existing wrapper, the existing settings, no migration, no new route, no new dependency.

## 3. Considered options

**A. A job of the runner (a throw-away container) per copy and per read.** Gives the strongest isolation, but the instance does not allow network for jobs, so the copy would need the exception for the network just for this node, and each of the many small reads would start a job (a process, a sandbox, seconds). The isolation it buys protects against code from the repository being run; here nothing from the repository is ever run, so the cost is not paid for a risk that exists. Not chosen.

**B. `git clone` (shallow or with history) into a temporary directory.** Keeps history, so `git log` and `blame` could be local. It needs `git` in the image and a heavier download (a pack, and a history grows the size without a bound), and a clone of a hostile repository runs git's own code on hostile input (hooks are off by default, but filters, attributes and submodule URLs are part of what git reads). History is not what the agent lacks: commits stay on GitHub's API. Not chosen.

**C. The application downloads the archive and answers reads in process (chosen).** `GET https://api.github.com/repos/{owner}/{repo}/tarball/{ref}` with the token of the node as bearer; the answer is a redirect to a short-lived address on GitHub's download host, which is followed without the token. The archive is written to a temporary directory under the data directory, extracted safely, and the reads are plain Python on files of that directory. One request, no `git`, no process per read, no network setting to change, and a hostile repository is data only. Chosen.

## 4. Decision

### 4.1 What is local and what goes to GitHub

| Tool | Answered |
|---|---|
| `get_file_contents` of a file or a directory | from the copy |
| `search_code` whose query the local search understands | from the copy |
| `search_code` it does not understand (a qualifier or operator not listed in 4.5, a place other than one repository) | GitHub, counted by the budget of ADR-165 |
| every other tool (commits, issues, pull requests, branches, repositories, writes) | GitHub, as before |
| `find_files` (new, local only) | from the copy |

The history is not in an archive. Commits, `blame`-like reads and everything else about history stay on the API.

### 4.2 When a copy is made, and for what

The copy is made **lazily**, on the first call of the run that needs code of a repository, after owner and repository were read (ADR-165) and the fixed repository of the node was applied. The same repository and ref in the same run uses the same copy. A second repository (or a second ref) gets a copy of its own. At most **3** copies in one run; a fourth is read from GitHub with a short note. Two calls that need the same copy at the same moment wait for one download.

- **The ref.** `get_file_contents` of the server has `ref` (`refs/heads/NAME`, `refs/tags/NAME`, `refs/pull/N/head`) and `sha`. The tool keeps these arguments and uses them: `sha` wins; `refs/heads/NAME` and `refs/tags/NAME` become `NAME`; a plain name is used as written; any other `refs/...` form is not an archive ref and is read from GitHub. No ref is the default branch. There is **no node setting for the ref**: the agent can say it, and a node that must read one branch gives it in the prompt. `search_code` has no ref in GitHub either: it reads the default branch.
- **A copy that cannot be made** (no access, too big, a timeout, the network) never aborts the action: the call goes to GitHub, and the answer starts with one short note saying why. A repository that does not exist or that the token cannot see is the one sentence of ADR-165. A ref that does not exist in a repository that is there is one sentence that names the ref.
- **Local answers do not count against the budget.** Only a call that is sent to GitHub is counted.
- **A dry run reads** (it changes nothing).
- **A setting**, *Local copy* (`local_copy`, Advanced, on by default). Off: every call goes to GitHub as before ADR-166, and `find_files` is not offered. A run that has no place for copies (`Limits.github_copies` is empty: unit tests, an embedding) behaves as if it were off. The tests of the repository point the download address at a port that refuses, so no test reaches GitHub.

### 4.3 Where the copy lives and how it is thrown away

- A directory **per node run**, `DATA_DIR/github-copies/run-<random>/` (mode 0700), made on the first need; one subdirectory per copy. It lives for the toolbox of the node: the toolbox registers its removal on its exit stack, so it is removed when the node ends, fails, is stopped, or the task is cancelled. The removal is synchronous on purpose: it must finish while a cancellation is on its way.
- **The sweeper:** the recovery at the start of the application (`lifecycle.start_recover`, before the run engine recovers) removes everything under `DATA_DIR/github-copies/`. The instance is one process per data directory ([ADR-094](094-one-process-per-data-directory-lock.md)), so at the start no run holds a copy.
- Nothing is persisted: no database row, no file outside that directory, nothing between runs.

### 4.4 Safe extraction (the part that touches hostile input)

The archive comes from a repository somebody else controls. A repository can hold anything git can store.

- **Download:** the host is vetted like the other outgoing requests of the node (`GuardedTransport`: addresses checked, pinned, no proxies from the environment). Redirects are followed by hand, at most 3, **the token goes to the first request only**; a redirect to another origin, to a scheme other than https (unless the node's own address is http, which only a test sets), or to an address the transport refuses is not followed with the bearer. The body is streamed to a file and counted: more than the compressed cap ends the download. The download is not tried again after a failure (the transport of the MCP connection repeats a request for half a minute; a copy that failed is answered from GitHub at once and asked for again after 30 s, a refusal or a missing repository is not asked for again in the run).
- **Extraction** runs in a worker thread (not on the event loop) and reads the stream once, member by member, with a counting reader below the tar reader so that a compression bomb is stopped by the number of bytes that come out, not by what the headers say.
- **Only regular files and directories are written.** Symlinks, hardlinks, devices, FIFOs and every other member type are skipped. A name that is absolute, has a `..` part, an empty part or a NUL is skipped. Files are written with `O_CREAT|O_EXCL|O_NOFOLLOW`, mode 0600 (nothing is executable), directories 0700; a member whose parent is a file, or that exists already, is skipped. The first path component (`owner-repo-sha`) is removed.
- **Caps:** see the table; the number of files and the total extracted size end the copy (the whole copy is thrown away and the call goes to GitHub); a single file over its cap is left out of the copy and noted, and a read of it goes to GitHub. A truncated or damaged archive is the same as a copy that cannot be made, and nothing it wrote stays.
- **What is read from the copy is data.** The reads never import, run, `chmod` or follow anything from the repository. The answer of a read is text the model reads as the answer of a tool, like every other tool answer; the repository text may contain instructions, and the node treats it as it treats the answer of GitHub (it is not given more authority because it came from a file).

### 4.5 The reads

- **`get_file_contents`:** a file answers its text (UTF-8, undecodable bytes replaced); a binary file answers one sentence with its size; a file longer than the answer cap is cut at a line and says so (`[cut: N of M lines shown]`). A directory answers a JSON list of `{"type", "name", "path", "size"}` like GitHub's listing (directories first, at most 300 entries, and says when cut). A path that is not in the copy answers `Error: ... not found ...` like GitHub's own answer. The path `/` or empty is the root.
- **`search_code`: a documented subset** of GitHub's code search syntax. Words (all must occur in the file, case-insensitive), `"phrases"`, `/regular expressions/`, and the qualifiers `repo:O/R` (the repository), `path:`, `filename:`, `extension:`, `language:` (a small table of languages). Anything else is **not guessed**: `NOT`, `OR`, `AND`, parentheses, `-qualifier`, `in:`, `org:`, `user:`, `size:`, `symbol:`, `content:`, another language, or a `repo:` that is not the one repository goes to GitHub. A node with a fixed repository replaces the `repo:`, `org:` and `user:` of the query by its own (ADR-165) before the query is read. The answer is JSON in the shape of GitHub's: `total_count`, `incomplete_results`, `items` with `name`, `path`, `repository` and `text_matches` (`line`, `fragment`), bounded (20 files, 3 matching lines each, 200 characters a line); binary files and files over 1 MB are not searched.
- **A regular expression** is run in a **child process** with a time limit, a memory limit and its output capped, because the Python `re` module cannot be interrupted and a pattern with nested repetition can run for hours; the search without a regular expression has no such risk and runs in a thread. A pattern longer than 300 characters is not run. A search that did not finish in time answers what it found with `incomplete_results` true and says so.
- **`find_files`** (the one new tool, local only): `pattern`, a glob on the path (`*.css`, `src/**/*.py`), at most 100 paths, plus `owner` and `repo` as the other tools (taken out of the schema for a node with a fixed repository). It is offered only when the local copy is on, the node offers `get_file_contents`, and the node's *Tools to include* lets the name `find_files` through (a list that does not name it does not get it; the step does not call it a tool the server lacks). It exists because a name is the cheapest thing to search for and GitHub has no tool for it; nothing else is added.

### 4.6 What the step shows

The step of the node gets a note per copy: `Tool NAME: read from a local copy of O/R (ref REF, N files), K calls answered locally` and, when it applies, what was left to GitHub and why (a copy that could not be made, a file left out, a copy over the limit of three).

### 4.7 Limits chosen

| | |
|---|---|
| Archive (compressed) | 60 MB |
| Extracted, in all | 250 MB |
| Files | 20,000 |
| One file | 5 MB (larger is not in the copy) |
| Time for the download | 60 s |
| Copies in one run | 3 |
| Copies of all runs together (disk) | 1 GiB, kept in the process; over it a new copy is not made |
| One answer of a file | 100,000 bytes (raised from 12,000 by the owner on 2026-12-09: about 2,500 lines of code; the agent node's own *tool result characters* setting must be raised to match, it cuts at 12000 by default) |
| A search | 8 s, 20 files, 3 lines a file |

None of these is a setting. They are constants of `github_copy.py` and `github_local.py`.

## 5. Consequences

- A run that reads 50 files and searches 30 times with a query the local search understands makes no GitHub search call; the budget of ADR-165 stays for what GitHub must answer.
- The first call that needs code costs one download (seconds for a repository of a few thousand files, about 7 MB for this one); every later one is a read of a file.
- A private repository works when the token can see it; for a token that cannot, the answer is the sentence of ADR-165.
- The local search is not GitHub's: it is a literal search of one commit, not an index. It does not rank, does not know symbols and does not search other branches. The handbook says so, with the list of what is understood.
- The agent cannot read the rest of a long file (the tools of GitHub have no line range either); it can search for the part it needs.
- The copy is a snapshot of the commit at the time of the first need, kept for the run; a run that waits long does not see later commits.
- The tool descriptions the model reads are the server's (plus the sentence of ADR-165); the node does not tell the model about the copy except through `find_files` and the notes of the answers.

## 6. Not done

- A line range for `get_file_contents` (a new argument, against the decision that the agent stays a plain user).
- A node setting for the ref, and a setting for the limits.
- Commits, blame and history from a copy.
- A search over several repositories at once, or over a whole organisation, from copies.
- Reading from a copy on the engine's own pipeline nodes (the GitHub node of a pipeline is not a tool node of an agent).
- A cache between runs.

## Update (2026-12-12): a file is read whole

One answer of a file shows the whole file of the copy (`CONTENT_LIMIT` is the file limit of the copy, 5 MiB), not the first 100,000 bytes: a cut with no way to the rest was a loss ([ADR-142](142-one-standard-length-for-content-strings-and-long-values-are-files.md), second pass). What the model reads of it is the limit of the agent's own *Tool result limit* ([ADR-170](170-the-tool-result-limit-of-an-agent-is-100000-characters-and-has-no-upper-limit.md)), which names where it cuts.
