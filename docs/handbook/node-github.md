---
id: node-github
title: GitHub
summary: The GitHub node makes one call to the GitHub API, reads or writes issues, pull requests, files, releases and more; the credential it needs, the settings, the shapes of its results and the operations on pull request reviews.
order: 1030
since: 0.1.0
tags: [github, repository, issue, pull request, credential, token, operation, resource, review]
---

# GitHub

The **GitHub** node (group **Apps and data**, kind `github`) makes one call to the API of GitHub and leaves the useful facts of the answer. You choose a **Resource** (Repository, Issue, Pull request, File, Organization, Release, Review, User, Branch) and an **Operation** of it. Reading operations need no switch; every operation that writes is refused until you turn on the switch of its group.

The operations are on [GitHub, reading operations](node-github-read.md) and [GitHub, writing operations](node-github-write.md); those of pull request reviews are at the end of this page.

## Settings for every operation

The editor shows only what the operation uses.

<!-- node-reference: github settings-always -->
**Settings offered for every choice**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Credential | `secret` | credential of the type `github_pat` | empty | Core | A GitHub access token (classic or fine-grained), kept in the credentials. Empty - no token (public data, a low rate limit). |
| Resource | `resource` | choice: `Repository`, `Issue`, `Pull request`, `File`, `Organization`, `Release`, `Review`, `User`, `Branch` | Repository | Core | What the node works on. |
| Operation | `operation` | choice: `Get repository`, `List issues`, `List pull requests`, `Get license`, `Get profile`, `List popular paths`, `List referrers`, `Get issue`, `List comments`, `Create comment`, `Create issue`, `Edit issue`, `Lock issue`, `Get pull request`, Get PR diff (`Get pull request diff`), List PR files (`List pull request files`), `Create pull request`, `Update pull request`, `Get file`, `Create file`, `Edit file`, `Delete file`, `List organization repositories`, `Create release`, `Get release`, `List releases`, `Update release`, `Delete release`, `Create review`, `Get review`, `List reviews`, `Update review`, `List user repositories`, `Invite user`, `Get branch`, `List branches`, `Compare branches`, `Create branch`, `Update branch`, `Delete branch` | Get repository | Core | What the node does with the resource. The choices depend on Resource. |
| Timeout (seconds) | `timeout_seconds` | whole number, 1 to 120 | 30 | Optional | — |
| If the node fails | `on_failure` | choice: Stop the run (`fail`), Continue (`continue`), Error output (`error_output`) | Stop the run | Optional | Stop the run ends the action as failed; Continue goes on through On Pass and keeps the error as data. Error output goes on through On Fail, which shows only then. |
| Retry on fail | `retry` | retry rule | none | Optional | Tries this node again when it fails; the run does not start over. A write that is tried again (HTTP, Postgres, GitHub) can happen twice. |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.
<!-- /node-reference -->

## Settings of some operations

<!-- node-reference: github settings-conditional -->
**Settings offered only for some choices**

| Setting | Key | Type | Default | Level | What it does |
|---|---|---|---|---|---|
| Repository | `repository` | text, up to 200 characters | empty | Core | owner/name, for every operation on a repository. May hold ${node...} or ${var...}. Shown unless Operation is `List organization repositories`, `List user repositories`. May hold references. |
| Organization or user | `account` | text, up to 100 characters | empty | Core | The GitHub name: whose repositories are listed, or who is invited. May hold ${node...} or ${var...}. Shown only when Operation is `List organization repositories`, `List user repositories`, `Invite user`. May hold references. |
| Permission | `permission` | choice: read (`pull`), `triage`, write (`push`), `maintain` | read | Core | What the invited person may do in the repository. Admin is not offered. Shown only when Operation is `Invite user`. |
| Number | `number` | text, up to 40 characters | empty | Core | The number of the issue or pull request. Shown only for some choices of Operation (the editor shows it when it applies). May hold references. |
| Review ID | `review_id` | text, up to 40 characters | empty | Core | The ID of the review (List reviews shows it). Shown only when Operation is `Get review`, `Update review`. May hold references. |
| Release ID | `release_id` | text, up to 40 characters | empty | Core | The ID of the release (List releases shows it). Get release also takes latest. Shown only when Operation is `Get release`, `Update release`, `Delete release`. May hold references. |
| File path | `path` | text, up to 500 characters | empty | Core | The path in the repository. Get file on a folder lists its files. Shown only when Operation is `Get file`, `Create file`, `Edit file`, `Delete file`. May hold references. |
| Git reference | `ref` | text, up to 200 characters | empty | Optional | Get file: what is read; a file write: the branch; Create release: where the tag starts. Empty: the default branch. Shown only when Operation is `Get file`, `Create file`, `Edit file`, `Delete file`, `Create release`. May hold references. |
| Branch | `branch` | text, up to 255 characters | empty | Core | The branch to read, create, move forward or delete (the default branch only to read). Shown only when Operation is `Get branch`, `Create branch`, `Update branch`, `Delete branch`. May hold references. |
| Commit | `commit` | text, up to 255 characters | empty | Core | A full sha or a branch name: where the branch starts, or moves to (a fast-forward only). Shown only when Operation is `Create branch`, `Update branch`. May hold references. |
| State | `state` | choice: `open`, `closed`, `all` | open | Core | List issues and List pull requests. Shown only when Operation is `List issues`, `List pull requests`. |
| Limit | `limit` | whole number, 1 to 100 | 30 | Core | The most items a list returns (one page, the newest first). Shown only for some choices of Operation (the editor shows it when it applies). |
| Title | `title` | text, up to 256 characters | empty | Core | The title, may hold ${node...} or ${var...}; no secrets. Empty when editing leaves it as it is. Shown only when Operation is `Create issue`, `Edit issue`, `Create pull request`, `Update pull request`. May hold references. |
| Head branch | `head` | text, up to 255 characters | empty | Core | The branch with the changes. Shown only when Operation is `Create pull request`, `Compare branches`. May hold references. |
| Base branch | `base` | text, up to 255 characters | empty | Core | The branch the changes are meant for. Update pull request leaves it as it is when empty. Shown only when Operation is `Create pull request`, `Update pull request`, `Compare branches`. May hold references. |
| Tag | `tag` | text, up to 255 characters | empty | Core | The tag of the release; Create release makes it when it does not exist. Shown only when Operation is `Create release`, `Update release`. May hold references. |
| Release name | `release_name` | text, up to 255 characters | empty | Core | The name shown on GitHub. Empty when creating is the tag. Shown only when Operation is `Create release`, `Update release`. May hold references. |
| Review | `review_event` | choice: `Comment`, `Approve`, `Request changes` | Comment | Core | What the review says about the pull request. It never merges. Shown only when Operation is `Create review`. |
| Reason | `lock_reason` | choice: `resolved`, `off-topic`, `too heated`, `spam` | resolved | Core | Why the conversation is locked. Shown only when Operation is `Lock issue`. |
| Comment | `comment` | text, several lines, up to the [content length](references-limits.md) | empty | Core | Create comment: the text, may hold ${node...} or ${var...}; no secrets. Shown only when Operation is `Create comment`. May hold references. |
| Text | `body` | text, several lines, up to the [content length](references-limits.md) | empty | Core | The text, may hold ${node...} or ${var...}; no secrets. Empty when editing leaves it as it is. Shown only for some choices of Operation (the editor shows it when it applies). May hold references. |
| Labels | `labels` | text, several lines, up to 2000 characters | empty | Optional | One label per line; they replace the labels of the issue. Empty leaves them as they are. Shown only when Operation is `Create issue`, `Edit issue`. May hold references. |
| File content | `file_content` | text, several lines, up to the [content length](references-limits.md) | empty | Core | The whole new text of the file, may hold ${node...} or ${var...}; no secrets. Shown only when Operation is `Create file`, `Edit file`. May hold references. |
| Commit message | `commit_message` | text, up to the [content length](references-limits.md) | empty | Core | The message of the commit the change makes. Shown only when Operation is `Create file`, `Edit file`, `Delete file`. May hold references. |
| Draft | `draft` | on or off | off | Core | Create it as a draft. Shown only when Operation is `Create pull request`, `Create release`. |
| Pre-release | `prerelease` | on or off | off | Core | Mark the release as a pre-release. Shown only when Operation is `Create release`. |
| Allow comments | `allow_comments` | on or off | off | Core | Create comment writes to GitHub; it only runs when this is on. Shown only when Operation is `Create comment`. |
| Allow issues | `allow_issues` | on or off | off | Core | Creating, editing and locking issues writes to GitHub; it only runs when this is on. Shown only when Operation is `Create issue`, `Edit issue`, `Lock issue`. |
| Allow pull requests | `allow_pull_requests` | on or off | off | Core | Creating and updating pull requests writes to GitHub; it only runs when this is on. Nothing here merges or closes. Shown only when Operation is `Create pull request`, `Update pull request`. |
| Allow reviews | `allow_reviews` | on or off | off | Core | Creating and updating reviews writes to GitHub; it only runs when this is on. Shown only when Operation is `Create review`, `Update review`. |
| Allow files | `allow_files` | on or off | off | Core | Creating, editing and deleting files makes commits on GitHub; it only runs when this is on. Shown only when Operation is `Create file`, `Edit file`, `Delete file`. |
| Allow releases | `allow_releases` | on or off | off | Core | Creating, updating and deleting releases writes to GitHub; it only runs when this is on. Shown only when Operation is `Create release`, `Update release`, `Delete release`. |
| Allow invitations | `allow_invitations` | on or off | off | Core | Invite user gives a person access to the repository; it only runs when this is on. Shown only when Operation is `Invite user`. |
| Allow branches | `allow_branches` | on or off | off | Core | Creating, moving and deleting branches writes to GitHub; it only runs when this is on. Never forces. Shown only when Operation is `Create branch`, `Update branch`, `Delete branch`. |

Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under *Advanced*.
<!-- /node-reference -->

## Ports and result

<!-- node-reference: github ports -->
**Ports**

| Direction | Port | Name | Shown |
|---|---|---|---|
| Input | Input | `in` | always |
| Output | On Pass | `pass` | always |
| Output | On Fail | `fail` | only when If the node fails is Error output (`error_output`) |
<!-- /node-reference -->

<!-- node-reference: github result -->
**Result**

- The node leaves an output and data that later nodes can refer to.
- If the node fails, its result carries a `reason` (text) and an `error_kind` (a short keyword from one list that all nodes share); the setting If the node fails decides whether the run stops or goes on.
<!-- /node-reference -->

## When to use it

- Use **GitHub** for what its operations do; `${var.NAME}` and `${(Node).output}` work in its settings. It checks every value before anything is sent, keeps the useful facts of large answers and never merges or closes a pull request.
- Use [HTTP request](node-http.md) for a call the node does not offer, with the token as `${secret:NAME}`.
- Give an **agent** the GitHub MCP tool when it should decide what to read.

## Before you start

- A **Credential** of the type GitHub access token (`github_pat`) holds a classic or fine-grained token. Without one only public data is readable, at GitHub's low rate limit.
- The credential has an optional field **GitHub server**: empty means github.com, for GitHub Enterprise it is `https://HOST/api/v3` ([The guard of outgoing requests](integration-nodes-outgoing-guard.md)). The token goes only to that server, as a bearer token; a result that would contain it shows `***`.

## What the node leaves

| Shape | Operations | `data` | Output |
|-------|-----------|--------|--------|
| Object | Get repository, Get issue, Get pull request, Get profile, Get release, Get branch, Compare branches, a review | The facts named on the page of the operation. | The same facts as JSON text. |
| List | every `List ...` operation, Get file on a folder | `items`, `count`, `truncated` | The list as JSON text. |
| Text | Get file, Get license, Get PR diff | Its facts and the whole text. | The whole text. |
| Written | every operation that writes | What was made or changed, and `url` | The address `url`. |

A later node reads `${(Name).data.title}`, or hands `${(Name).data.items}` to a [For Each](node-for-each.md).

## Pull request reviews

The resource **Review** is a verdict on a pull request; its operations need the pull request's **Number** and never merge anything.

| Operation | Also needs | Leaves |
|-----------|------------|--------|
| Get review | **Review ID** | `id`, `author`, `state`, `body`, `commit_id`, `submitted_at`, `html_url` |
| List reviews | **Limit** | a list of those |
| Create review | **Review** (`Comment`, `Approve`, `Request changes`), **Text**, the switch **Allow reviews** | the same facts, `number` and `url` |
| Update review | **Review ID**, **Text**, **Allow reviews** | the same |

**Text** may be empty only for `Approve`; for the others the node fails with `The text is empty`. Messages and limits: [GitHub, writing operations](node-github-write.md).

## Typical mistakes

`Secret NAME does not exist` (or `is switched off`) means the credential is gone or off (`credentials_missing`). `Create review is off: turn on 'Allow reviews' on the node` means the switch is off. The others are on the other two pages.

Related pages: [HTTP request](node-http.md), [The guard of outgoing requests](integration-nodes-outgoing-guard.md), [Failures and their kinds](execution-nodes-failures.md).
