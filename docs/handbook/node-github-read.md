---
id: node-github-read
title: GitHub, reading operations
summary: Every operation of the GitHub node that only reads (repositories, issues, pull requests, files, releases, traffic, branches), what each needs and leaves, examples, limits and typical messages.
order: 1031
since: 0.1.0
tags: [github, read, issue, pull request, file, release, branch, compare, diff, list, limit, rate limit]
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
| Branch | Get branch | **Branch** | object: `name`, `sha`, `protected`, `is_default` |
| Branch | List branches | **Limit** | list: `name`, `sha`, `protected`, `is_default` |
| Branch | Compare branches | **Base branch**, **Head branch** (each a branch or a commit) | object: `status`, `ahead_by`, `behind_by`, `merge_base`, `files`, `truncated` |

**State** is `open`, `closed` or `all` (default `open`). **Limit** is 1 to 100, 30 by default: one page, not more.

## What a list leaves

A list operation leaves a **list** in `data.items`, the number of items kept in `data.count` and `data.truncated`. The output is the same list as JSON text. The node keeps what a run keeps whole (the size of a value kept whole, 960 KiB by default: [Numeric limits](references-limits.md)): when the next item would not fit, it and the rest are dropped, `truncated` is `true`, and the note of the step says how many items were left out; set **Limit** lower to read fewer items. Take the list into a [For Each](node-for-each.md) node with `${(Issues).data.items}` to handle each item.

GitHub's objects are large and full of addresses. The node keeps the useful facts only (the table above). Every text is whole, in a list as in one object (*Get issue*, *Get pull request*, *Get release*, the other *Get* operations, and what a write gives back): GitHub holds 65,536 characters at most in a body, a patch is as long as GitHub gives it, and the node keeps up to 100,000. The text of a file, a license or a diff is the output in full and `data.content` (or `data.diff`) holds all of it; `data.truncated` is `true` only when the answer was longer than the size limit of the instance (1 MiB by default).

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

## Branches: look before you move

The three reads of the resource **Branch** need no switch: **Allow branches** is for the writes of the resource ([GitHub, writing operations](node-github-write.md)), and a read runs with it off.

- **Get branch** and **List branches** leave `name`, `sha` (the commit the branch is at), `is_default` and `protected`. The node reads the repository first: `is_default` is `true` for the default branch GitHub names. `protected` is `true` when the name is on the operator's list `OPENARTIFACT_EXTERNAL_AGENTS_PROTECTED_BRANCHES` ([the settings of the operator](operation-config-code.md)); it is not GitHub's own mark of a protected branch. The node never moves or deletes a branch for which one of the two is `true`.
- **List branches** is one page of **Limit** branches, in the order GitHub gives them. A repository with more branches has more than the list shows; **Get branch** asks for one by name.
- **Compare branches** measures **Head branch** against **Base branch**. Each is a branch or a full sha of this repository (a branch of a fork is not offered). `ahead_by` counts the commits only the head has, `behind_by` those only the base has, and `merge_base` is the commit where the two meet.

`status` says in one word what a move would be. To see whether *Update branch* can move a branch, compare it as the base with the commit you want it at as the head:

| `status` | The head against the base | *Update branch* of the base to the head |
|----------|---------------------------|------------------------------------------|
| `ahead` | has commits the base lacks, and lacks none | moves it, a fast-forward |
| `identical` | is the same commit | changes nothing |
| `behind` | lacks commits the base has | refused, not a fast-forward |
| `diverged` | each has commits the other lacks | refused, not a fast-forward: bring the base in first |

`files` lists what changed between `merge_base` and the head: `filename`, `status`, `additions`, `deletions`, `changes` for each, without the text of the change. GitHub lists at most 300 files for one comparison. The node keeps them as far as a run keeps a value whole; when it leaves some out, `truncated` is `true` and the note of the step says how many.

### Example: compare two branches

The node **Compare** measures `work/41` against `integration/export`.

```text example=github-branch-compare
Trigger.out -> Compare.in
Compare.pass -> Output.pass
```

```text setting=github-branch-compare.Compare.secret
GITHUB_TOKEN
```

```text setting=github-branch-compare.Compare.resource
Branch
```

```text setting=github-branch-compare.Compare.operation
Compare branches
```

```text setting=github-branch-compare.Compare.repository
acme/tool
```

```text setting=github-branch-compare.Compare.base
integration/export
```

```text setting=github-branch-compare.Compare.head
work/41
```

`work/41` is one commit ahead and none behind, so `integration/export` can be moved to it:

```json expected-data=github-branch-compare step=Compare
{"status": "ahead", "ahead_by": 1, "behind_by": 0, "merge_base": "0000000000000000000000000000000000000003", "files": [{"filename": "docs/guide.md", "status": "modified", "additions": 3, "deletions": 1, "changes": 4}, {"filename": "src/new.py", "status": "added", "additions": 10, "deletions": 0, "changes": 10}], "truncated": false}
```

A later node reads `${(Compare).data.status}` or `${(Compare).data.ahead_by}`, for example in an [If](node-if.md).

### Example: read one branch

The node **Branch** reads `work/41`.

```text example=github-branch-get
Trigger.out -> Branch.in
Branch.pass -> Output.pass
```

```text setting=github-branch-get.Branch.secret
GITHUB_TOKEN
```

```text setting=github-branch-get.Branch.resource
Branch
```

```text setting=github-branch-get.Branch.operation
Get branch
```

```text setting=github-branch-get.Branch.repository
acme/tool
```

```text setting=github-branch-get.Branch.branch
work/41
```

```text expected=github-branch-get step=Branch
{"name": "work/41", "sha": "0000000000000000000000000000000000000004", "protected": false, "is_default": false}
```

A branch that is not there fails the step: `The branch 'nope' does not exist in acme/tool`.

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
| `The branch 'nope' does not exist in acme/tool` | **Get branch** on a name that is not there (`not_found`). | **List branches** shows the names. |
| `Not found, or the token has no access: 'work/41' or 'nope' in acme/tool` | **Compare branches**: one of the two is not in the repository, or the token cannot see it (`not_found`). | Check both names. |
| `The head 'octo:feature' is neither a full sha nor a usable branch name` | A value of **Compare branches** that is neither a full sha nor a branch name of this repository (`invalid_input`). Also `The base is not set` and `The head is not set`. | Write a branch or a full sha. |

## Limits

**Limit** 1 to 100; `data` at most 960 KiB (what a run keeps whole), no text of it is cut; the size of one answer is the limit of the instance (1 MiB by default); **Timeout (seconds)** 1 to 120, default 30. The address of the GitHub server is the one of the credential ([The guard of outgoing requests](integration-nodes-outgoing-guard.md)).

Related pages: [GitHub](node-github.md), [GitHub, writing operations](node-github-write.md), [HTTP request](node-http.md), [Lists and loops](lists-and-loops.md).
