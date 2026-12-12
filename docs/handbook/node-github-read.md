---
id: node-github-read
title: GitHub, reading operations
summary: Every operation of the GitHub node that only reads (repositories, issues, pull requests, files, releases, traffic), what each needs and leaves, an example, limits and typical messages.
order: 1031
since: 0.1.0
tags: [github, read, issue, pull request, file, release, diff, list, limit, rate limit]
---

# GitHub, reading operations

The operations on this page only read. They run without any switch, in a dry run they run for real ([Dry run and observe mode](pipelines-dry-run.md)), and with no credential they read public data at GitHub's low rate limit. Settings and the choice of **Resource** and **Operation** are on [GitHub](node-github.md); the writing operations are on [GitHub, writing operations](node-github-write.md); the operations of the last resource in the list are at the end of [GitHub](node-github.md).

## The operations

Every operation on a repository needs **Repository** (`owner/name`). Here a column says what else is needed, and what the node leaves in `data`. A **list** leaves `items`, `count` and `truncated` (see below); an **object** leaves its facts directly.

| Resource | Operation | Also needs | Leaves |
|----------|-----------|------------|--------|
| Repository | Get repository | nothing | object: `full_name`, `description`, `private`, `archived`, `default_branch`, `language`, `topics`, `stars`, `forks`, `open_issues`, `license`, `html_url`, `created_at`, `pushed_at` |
| Repository | List issues | **State**, **Limit** | list of issues (pull requests are left out) |
| Repository | List pull requests | **State**, **Limit** | list of pull requests |
| Repository | Get license | nothing | the text of the license as output; data `name`, `spdx_id`, `path`, `html_url`, `content`, `truncated` |
| Repository | Get profile | nothing | object: `health_percentage`, `description`, `documentation`, `files` (the names of the community files that exist), `updated_at` |
| Repository | List popular paths | nothing | list: `path`, `title`, `count`, `uniques` |
| Repository | List referrers | nothing | list: `referrer`, `count`, `uniques` |
| Issue | Get issue | **Number** | object: `number`, `title`, `state`, `author`, `labels`, `assignees`, `comments`, `created_at`, `updated_at`, `closed_at`, `html_url`, `body` |
| Issue | List comments | **Number**, **Limit** | list: `id`, `author`, `body`, `created_at`, `updated_at`, `html_url` |
| Pull request | Get pull request | **Number** | the facts of an issue and `draft`, `merged`, `mergeable`, `head`, `head_sha`, `base`, `additions`, `deletions`, `changed_files`, `commits`, `merged_at` |
| Pull request | Get PR diff (`Get pull request diff`) | **Number** | the diff as output; data `diff`, `truncated` |
| Pull request | List PR files (`List pull request files`) | **Number**, **Limit** | list: `filename`, `status`, `additions`, `deletions`, `changes`, `patch` |
| File | Get file | **File path**, optional **Git reference** | the text of the file as output; data `name`, `path`, `type`, `size`, `sha`, `html_url`, `content`, `truncated`. On a folder: a list of `name`, `path`, `type`, `size`, `html_url` |
| Organization | List organization repositories | **Organization or user**, **Limit** | list of repositories |
| Release | Get release | **Release ID**, or `latest` | object: `id`, `tag`, `name`, `draft`, `prerelease`, `author`, `target`, `created_at`, `published_at`, `html_url`, `body` |
| Release | List releases | **Limit** | list of releases |
| User | List user repositories | **Organization or user**, **Limit** (most recently updated first) | list of repositories |

**State** is `open`, `closed` or `all` (default `open`). **Limit** is 1 to 100, 30 by default: one page, not more.

## What a list leaves

A list operation leaves a **list** in `data.items`, the number of items kept in `data.count` and `data.truncated`. The output is the same list as JSON text. The node keeps what fits in 48 KiB: when the next item would not fit, it and the rest are dropped and `truncated` is `true`. Take the list into a [For Each](node-for-each.md) node with `${(Issues).data.items}` to handle each item.

GitHub's objects are large and full of addresses. The node keeps the useful facts only (the table above). In a **list** a text field (`body`) is cut at 8000 characters and the patch of a file at 4000, with `…[cut]` at the end: a list is a survey, and the whole text is one *Get* away. The text of **one** object (*Get issue*, *Get pull request*, *Get release*, *Get review*, and what a write gives back) is never cut: GitHub holds 65,536 characters at most in a body, and the node keeps up to 100,000. The text of a file or a license is the output in full; `data.content` holds the first 48 KiB of it, and `data.truncated` is `true` when that is less.

## Example: read an issue

The node **Issue** reads issue 7 of the repository `acme/tool`. `GITHUB_TOKEN` is a credential of the type GitHub access token ([GitHub](node-github.md)).

```text example=github-issue
Trigger.out -> Issue.in
Issue.pass -> Output.pass
```

```text setting=github-issue.Issue.secret
GITHUB_TOKEN
```

```text setting=github-issue.Issue.resource
Issue
```

```text setting=github-issue.Issue.operation
Get issue
```

```text setting=github-issue.Issue.repository
acme/tool
```

```text setting=github-issue.Issue.number
7
```

The output is the facts as JSON. A later node reads one of them as `${(Issue).data.title}`:

```text expected=github-issue step=Issue
{"number": 7, "title": "Issue 7", "state": "open", "author": "octo", "labels": ["bug"], "assignees": ["octo"], "comments": 2, "created_at": "2026-11-01T10:00:00Z", "updated_at": "2026-11-02T10:00:00Z", "closed_at": null, "html_url": "https://github.example/acme/tool/issues/7", "body": "Body of issue 7"}
```

## Example: read the license

The text of a file or a license is the output of the node. **Get license** needs only the repository.

```text example=github-license
Trigger.out -> Licence.in
Licence.pass -> Output.pass
```

```text setting=github-license.Licence.secret
GITHUB_TOKEN
```

```text setting=github-license.Licence.resource
Repository
```

```text setting=github-license.Licence.operation
Get license
```

```text setting=github-license.Licence.repository
acme/tool
```

```text expected=github-license step=Licence
Apache License
Version 2.0, January 2004
```

`${(Licence).data.spdx_id}` is `Apache-2.0` here, and `${(Licence).data.name}` the name of the license. **Get file** works the same with a **File path**.

## Typical mistakes

| What you see | Why | Cure |
|--------------|-----|------|
| `The repository is not set` | **Repository** is empty (`invalid_input`). | Write `owner/name`. |
| `A repository is written owner/name` | The value has no `/`, or a part is `.` or `..`. | Write `owner/name`. |
| `The number is not set` / `A number is a whole number such as 42` | **Number** is empty or not a whole number. | Write the number without `#`. |
| `A path must not start with /` / `A path must not contain '..'` | **File path** is not a path inside the repository. | Write `docs/README.md`. |
| `GitHub refused the token (HTTP 401)` | The token is wrong or has expired (`permission_denied`). | Store a new token in the credential. |
| `Not found, or the token has no access: acme/nothing` | GitHub says 404 for what does not exist and for what the token may not see (`not_found`). | Check the name and the rights of the token. |
| `GitHub refused the request (HTTP 403): Resource not accessible by personal access token` | The token lacks the right; the part after the colon is what GitHub says (`permission_denied`). | Give the token the right the operation needs. |
| `GitHub rate limit reached; it resets at 2026-11-18T11:06Z` | The limit of requests is used up (`unavailable`). | Use a token (a higher limit) or wait. |
| `GitHub redirected the request (HTTP 301), for example for a repository that was renamed: use its new name` | The repository has moved (`refused`). | Write the new name. |
| `The answer of GitHub is larger than the limit of 1048576 bytes` (the number is the limit of the instance) | The answer is larger than the size limit of the instance (`refused`). | Lower **Limit**. |
| `GitHub does not return files over 1 MB through the contents API` | **Get file** on a file over 1 MB (`refused`). | Read the file another way. |
| `Not found, or the token has no access: acme/tool` after **Get file** | A path that does not exist gives the same message; it names the repository, not the path. | Check the path and **Git reference**. |

## Limits

**Limit** 1 to 100; `data` at most 48 KiB; `body` of an object in a list 8000 characters (of one object 100,000); a patch 4000; the size of one answer is the limit of the instance (1 MiB by default); **Timeout (seconds)** 1 to 120, default 30. The address of the GitHub server is the one of the credential ([The guard of outgoing requests](integration-nodes-outgoing-guard.md)).

Related pages: [GitHub](node-github.md), [GitHub, writing operations](node-github-write.md), [HTTP request](node-http.md), [Lists and loops](lists-and-loops.md).
