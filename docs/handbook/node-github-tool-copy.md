---
id: node-github-tool-copy
title: GitHub MCP, reading code from a local copy
summary: How the GitHub MCP tool answers file reads and code searches from a throw-away copy of the repository that exists for one run, what still goes to GitHub, what a search understands, the limits and the messages.
order: 1281
since: 0.7.0
tags: [agent tools, github, mcp, local copy, code search, find_files, rate limit, search budget, repository]
---

# GitHub MCP, reading code from a local copy

GitHub's server answers a file with one request, and a code search is limited per token (see [GitHub MCP](node-github-tool.md)). An agent that has to look at code searches again and again and runs into the limit. To spare it that, the application keeps a **throw-away copy** of the repository for the run and reads code from it. The agent notices nothing: the tools have the same names and arguments as before, and the node decides where an answer comes from. The setting **Local copy** (Advanced) is on by default.

## What is answered from the copy

| The agent asks for | Answered by |
|---|---|
| `get_file_contents` of a file or of a directory | the copy |
| `search_code` with words, `"phrases"`, `/regular expressions/` and the qualifiers `repo:`, `path:`, `filename:`, `extension:`, `language:` | the copy |
| `search_code` with anything else (`NOT`, `OR`, `AND`, a minus sign, `in:`, `org:`, `user:`, `size:`, `symbol:`, a language the table does not know, no repository) | GitHub, and it counts against the search budget |
| `find_files`, a glob on the path such as `*.css` or `src/**/*.py` (at most 100 paths; the one tool the node adds, offered as long as **Tools to include** lets it through) | the copy only |
| commits, issues, pull requests, branches, repositories, everything that writes | GitHub |

The history is not in the copy: commits stay with GitHub's server. A local answer does **not** count against the search budget. A query the copy does not understand is not guessed: it goes to GitHub as it is.

## How the copy is made and thrown away

- **On the first need.** The first call of the run that needs code of a repository makes the application download the archive of the repository from GitHub's REST API: one request with the token of the node, counted against the ordinary limit and not the search limit. It is unpacked into a directory of the run under the data directory, and every later read of the run uses it.
- **One copy for each repository and ref.** Another repository, or another branch, gets a copy of its own, at most three in a run. The agent can name a branch, a tag or a commit with the `ref` or `sha` argument of `get_file_contents`, as it can on GitHub; `search_code` reads the default branch.
- **Private repositories** work when the token can see them. A repository the token cannot see is answered with one sentence, as before.
- **Thrown away.** The copy is deleted when the run ends, fails or is stopped, and when the application starts it removes whatever a crash left. Nothing is kept between runs.
- **Only data.** The archive is somebody else's data: only plain files are unpacked (no link, no path that leaves the directory), sizes are capped, and nothing in the repository is ever run.

## What a search understands

- **Words:** all of them must occur in the file, in any order, without regard to case, as part of the text (`login` finds `Login` and `loginForm`). A phrase in quotes must occur as written, also without regard to case.
- **`/regular expressions/`** are matched line by line, without regard to case, up to 300 characters. A pattern that does not finish in time is stopped; the answer says so and gives what was found.
- **Qualifiers:** `path:src` finds files below a directory called `src` anywhere in the path, `path:/src` only at the top, `path:*.md` is a glob. `filename:app.css` is the file name, `extension:css` the ending, `language:python` uses a short table of languages. `repo:owner/name` names the repository; a node with a **Repository** set puts its own in.
- Binary files and files over 1 MB are not searched. The answer has at most 20 files and three lines for each, and says how many files matched in all.

## Limits

A download of at most 60 MB and 60 seconds; unpacked at most 250 MB and 20,000 files; a file over 5 MB is not in the copy (a read of it goes to GitHub). A read of a file shows at most 100,000 bytes (about 2,500 lines) and says where it was cut; the agent node's own setting *Tool result characters* (default 12,000, at most 100,000) cuts the answer again for the model, so raise it to read long files whole; a directory lists at most 300 entries. The copies of all runs together may use 1 GiB.

A run that goes over a limit is not stopped: the call goes to GitHub and the answer starts with the reason. The step of the node shows what was read locally.

## The setting and the dry run

**Local copy** off: every call goes to GitHub, as before, and `find_files` is not offered. In a [dry run](agent-tools-writes.md) the copy is read as well, because reading changes nothing.

## Typical messages

| What you see | Why | Cure |
|--------------|-----|------|
| `Read from GitHub, not from a local copy: ...` | The copy could not be made (the token was refused, the repository is too large, the download took too long) and GitHub answered instead. | Nothing, the answer is right. Check the token's rights if it should have worked. |
| `Tool Hub: read from a local copy of MichaOro/openArtifact (default branch, 2104 files), 31 call(s) answered locally` | A note of the step: what the copy answered. | Nothing. |
| `This search cannot be run: a regular expression that is not valid ...` | The pattern between slashes is no regular expression, or is longer than 300 characters. | Write it again, or search for words. |
| `The ref nope was not found in the repository MichaOro/openArtifact.` | The branch, tag or commit does not exist. | Check its name. |
| `The search with the regular expression did not finish in time and was stopped` | The pattern is too slow for the files. | Use a simpler pattern, or words. |
| `find_files could not read MichaOro/openArtifact: ...` | The copy could not be made and `find_files` has no answer of GitHub to give. | Read the directory with `get_file_contents`. |

## Related

[GitHub MCP](node-github-tool.md) · [Agent tools](agent-tools.md) · [Reading and writing tools](agent-tools-writes.md)
