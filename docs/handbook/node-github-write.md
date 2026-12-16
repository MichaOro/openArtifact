---
id: node-github-write
title: GitHub, writing operations
summary: Every operation of the GitHub node that changes something on GitHub, the switch each needs, what each sends and leaves, what no operation does, an example and typical messages.
order: 1032
since: 0.1.0
tags: [github, write, comment, issue, pull request, file, commit, release, invitation, branch, switch]
---

# GitHub, writing operations

An operation that writes makes a change on GitHub that stays there: a comment, an issue, a pull request, a commit, a release, an invitation, a branch. The node therefore refuses to write until you switch on the **Allow ...** setting of the group of the operation. With the switch off the node fails **before** it sends anything. The operations that only read are on [GitHub, reading operations](node-github-read.md); the operations of the last resource in the list, which write too, are at the end of [GitHub](node-github.md).

In a dry run a writing operation is skipped, and its step says what it would have done ([Dry run and observe mode](pipelines-dry-run.md)). A token that may write is needed: the credential is chosen as for reading ([GitHub](node-github.md)).

## The switches

| Switch (key) | Operations it allows |
|--------------|----------------------|
| **Allow comments** (`allow_comments`) | Create comment |
| **Allow issues** (`allow_issues`) | Create issue, Edit issue, Lock issue |
| **Allow pull requests** (`allow_pull_requests`) | Create pull request, Update pull request |
| **Allow files** (`allow_files`) | Create file, Edit file, Delete file |
| **Allow releases** (`allow_releases`) | Create release, Update release, Delete release |
| **Allow invitations** (`allow_invitations`) | Invite user |
| **Allow branches** (`allow_branches`) | Create branch, Update branch, Delete branch |

The editor shows a switch only when its operations are chosen, and the caption of the card says `(off)` after the operation while the switch is off. The switch of the last resource in the list is described at the end of [GitHub](node-github.md).

## The operations

Each text setting may hold references; none may hold a secret. The result of a write is the facts of what was made or changed, as for a read, plus `url`, the address of it on GitHub. The output of the node is that address, except where the table says otherwise (a branch has no address of its own: its output says what was done).

| Operation | Needs | What it sends | Leaves |
|-----------|-------|---------------|--------|
| Create comment | **Number**, **Comment** | the text as a new comment on the issue or pull request | the comment (`id`, `author`, `body`, ...) and `url` |
| Create issue | **Title**; **Text**, **Labels** optional | a new issue | the issue and `url` |
| Edit issue | **Number**, and at least one of **Title**, **Text**, **Labels** | only what is not empty; labels replace the labels of the issue | the issue and `url` |
| Lock issue | **Number**, **Reason** (`resolved`, `off-topic`, `too heated`, `spam`) | locks the conversation | output a short confirmation with the number and `locked`; data `number`, `locked`, `lock_reason` |
| Create pull request | **Title**, **Head branch**, **Base branch**; **Text**, **Draft** optional | a new pull request | the pull request and `url` |
| Update pull request | **Number**, and at least one of **Title**, **Text**, **Base branch** | only what is not empty | the pull request and `url` |
| Create file | **File path**, **File content**, **Commit message**; **Git reference** is the branch | a commit that adds the file | `path`, `sha`, `deleted`, `commit_sha`, `commit_url`, `url` |
| Edit file | the same | the node reads the file first and replaces it, in one commit | the same |
| Delete file | **File path**, **Commit message** | the node reads the file first and deletes it, in one commit | the same, `deleted` is `true` |
| Create release | **Tag**; **Release name**, **Text**, **Draft**, **Pre-release**, **Git reference** (where a new tag starts) | a new release; the tag is made when it does not exist | the release and `url` |
| Update release | **Release ID**, and at least one of **Tag**, **Release name**, **Text** | only what is not empty | the release and `url` |
| Delete release | **Release ID** | deletes the release | output `release 5 deleted`; data `id`, `deleted` |
| Invite user | **Organization or user**, **Permission** | an invitation to the repository | `id`, `invitee`, `permission`, `invited`, `url` |
| Create branch | **Branch**, **Commit** | a new branch at that commit | output `branch work/60 created`; data `name`, `sha`, `created` |
| Update branch | **Branch**, **Commit** | moves the branch to that commit, as a fast-forward only | output `branch integration/export updated`; data `name`, `sha`, `updated` |
| Delete branch | **Branch** | deletes the branch | output `branch old deleted`; data `name`, `deleted` |

**Permission** offers read (`pull`), `triage`, write (`push`) and `maintain`. Admin is not offered. When the person already has access, GitHub answers without an invitation; the output is `NAME already has access`, `invited` is `false`, `id` and `url` are null. You cannot invite the owner of the repository.

## Branches

The resource **Branch** creates, moves forward and deletes a branch of the repository, behind **Allow branches**. With the switch off the node fails before it sends anything, and before it reads the repository.

- **Commit** is a full sha (40 characters) or the name of a branch; for a name the node reads the tip of that branch first and uses its commit.
- **Update branch never forces.** The node moves a branch only when the new commit contains its current tip (a fast-forward) and always sends `force: false`; no setting says otherwise. A commit that does not contain the tip, or lies behind it, is refused by GitHub, nothing moves, and the node fails with the kind `refused`. Bring the branch in first, then try again. To see beforehand whether a move would be a fast-forward, compare the two with **Compare branches** ([GitHub, reading operations](node-github-read.md)).
- **The default branch is never moved or deleted.** The node reads `default_branch` of the repository first and refuses it for Update and Delete; Create says that it exists. The same holds for each name on the operator's list `OPENARTIFACT_EXTERNAL_AGENTS_PROTECTED_BRANCHES` ([the settings of the operator](operation-config-code.md)), which nothing in a pipeline lifts.
- **Nothing is merged.** A branch is not merged into another, and a pull request is merged by a person. A protected branch of GitHub keeps its own rules: the node passes on the reason GitHub gives.
- A name is checked as git writes it: no space, no `..`, no `//`, no `:`, not ending in `.lock`, `/` or `.`, and no `refs/heads/` in front.

A fine-grained token needs the repository permission **Contents** with write access for these operations.

### Example: move a branch forward

The node **Deliver** moves `integration/export` to the tip of `work/41`, which contains it. The switch **Allow branches** is on.

```text example=github-branch-update
Trigger.out -> Deliver.in
Deliver.pass -> Output.pass
```

```text setting=github-branch-update.Deliver.secret
GITHUB_TOKEN
```

```text setting=github-branch-update.Deliver.resource
Branch
```

```text setting=github-branch-update.Deliver.operation
Update branch
```

```text setting=github-branch-update.Deliver.repository
acme/tool
```

```text setting=github-branch-update.Deliver.branch
integration/export
```

```text setting=github-branch-update.Deliver.commit
work/41
```

```text expected=github-branch-update step=Deliver
branch integration/export updated
```

`${(Deliver).data.sha}` is the commit the branch is at now. When the commit is `work/52`, which has gone its own way from `integration/export`, GitHub refuses, nothing moves, and the step fails:

```text example=github-branch-refused
Trigger.out -> Deliver.in
Deliver.pass -> Output.pass
```

```text setting=github-branch-refused.Deliver.secret
GITHUB_TOKEN
```

```text setting=github-branch-refused.Deliver.resource
Branch
```

```text setting=github-branch-refused.Deliver.operation
Update branch
```

```text setting=github-branch-refused.Deliver.repository
acme/tool
```

```text setting=github-branch-refused.Deliver.branch
integration/export
```

```text setting=github-branch-refused.Deliver.commit
work/52
```

```text expected-error=github-branch-refused step=Deliver
The branch 'integration/export' was not moved: it is not a fast-forward (GitHub: Update is not a fast forward)
```

The default branch is refused before anything is changed, whatever the switches say:

```text example=github-branch-default
Trigger.out -> Clean.in
Clean.pass -> Output.pass
```

```text setting=github-branch-default.Clean.secret
GITHUB_TOKEN
```

```text setting=github-branch-default.Clean.resource
Branch
```

```text setting=github-branch-default.Clean.operation
Delete branch
```

```text setting=github-branch-default.Clean.repository
acme/tool
```

```text setting=github-branch-default.Clean.branch
main
```

```text expected-error=github-branch-default step=Clean
The branch 'main' is the default branch of acme/tool and is never moved or deleted
```

## What no operation does

The node never merges or closes a pull request, never changes the state of an issue (a number may belong to a pull request, and a state there would close it), never forces a branch or moves or deletes the default branch or a protected one ([Branches](#branches)), and never gives the right `admin`. To do one of these, use the [HTTP request](node-http.md) node on purpose, or leave it to a person.

## Example: comment on an issue

The node **Say** writes a comment on issue 7. The switch **Allow comments** is on.

```text example=github-comment
Trigger.out -> Say.in
Say.pass -> Output.pass
```

```text setting=github-comment.Say.secret
GITHUB_TOKEN
```

```text setting=github-comment.Say.resource
Issue
```

```text setting=github-comment.Say.operation
Create comment
```

```text setting=github-comment.Say.repository
acme/tool
```

```text setting=github-comment.Say.number
7
```

```text setting=github-comment.Say.comment
Checked by the pipeline: card ${card.number}
```

The output is the address of the new comment, and `${(Say).data.id}` is its number:

```text expected=github-comment step=Say
https://github.example/acme/tool/issues/7#issuecomment-101
```

With **Allow comments** off, the same node fails and nothing reaches GitHub:

```text example=github-comment-off
Trigger.out -> Say.in
Say.pass -> Output.pass
```

```text setting=github-comment-off.Say.secret
GITHUB_TOKEN
```

```text setting=github-comment-off.Say.resource
Issue
```

```text setting=github-comment-off.Say.operation
Create comment
```

```text setting=github-comment-off.Say.repository
acme/tool
```

```text setting=github-comment-off.Say.number
7
```

```text setting=github-comment-off.Say.comment
Hello
```

```text expected-error=github-comment-off step=Say
Create comment is off: turn on 'Allow comments' on the node
```

The failure kind is `permission_denied`.

## Typical mistakes

| What you see | Why | Cure |
|--------------|-----|------|
| `Create comment is off: turn on 'Allow comments' on the node` | The switch of the group is off. The label in the message is the label of the switch of that operation. | Turn the switch on. |
| `The comment is empty` / `The title is empty` / `The commit message is empty` | A text the operation needs is empty after the references are filled in. | Write it, or check the reference. |
| `The title is too long (at most 256 characters)` | Also `The comment is too long (at most 65536 characters)` for the other texts. | Shorten it. |
| `Edit issue changes nothing: set a title, a text or labels` | All three are empty. The same for `Update pull request changes nothing: set a title, a text or a base` and `Update release changes nothing: set a tag, a name or a text`. | Set what should change. |
| `A pull request needs a head branch and a base branch` | One of them is empty. | Write both. |
| `The head branch 'a b' is not a usable git name` | A name with a space or a character git does not allow. | Write the branch as it is on GitHub. |
| `The file path is not set` | **File path** is empty. | Write the path. |
| `The branch 'my branch' is not a usable git name` | A branch name with a space or another character git does not allow (`invalid_input`). Also `The branch is not set` and `The commit is not set`. | Write the name as it is on GitHub. |
| `The branch 'work/41' already exists in acme/tool` | Create branch on a name that is taken (`refused`). | Use another name, or Update branch. |
| `The branch 'nope' does not exist in acme/tool` | Update or Delete branch on a name that is not there (`not_found`). | Check the name and the repository. |
| `The branch 'integration/export' was not moved: it is not a fast-forward (GitHub: Update is not a fast forward)` | Update branch to a commit that does not contain the tip of the branch (`refused`). Nothing moved. | Bring the branch in first, then try again. |
| `The branch 'main' is the default branch of acme/tool and is never moved or deleted` | Update or Delete branch on the default branch (`refused`). | Use another branch. |
| `The branch 'release' is protected by the operator (OPENARTIFACT_EXTERNAL_AGENTS_PROTECTED_BRANCHES) and is never moved or deleted` | The name is on the operator's list (`refused`). | Use another branch, or ask the operator. |
| `The file is too large (at most 1000000 bytes)` | **File content** is over 1,000,000 bytes. | Split it, or use another way. |
| `The tag is not set` | **Create release** without a tag. | Write the tag. |
| `acme owns the repository and cannot be invited to it` | Invite user with the owner's name (`refused`). | Invite somebody else. |
| `GitHub answered HTTP 422: Validation Failed (No commits between main and nothing-new)` | GitHub refused the change and says why (`refused`). | Read the part in brackets. |
| `GitHub refused the token (HTTP 401)`, `GitHub refused the request (HTTP 403): ...` and `Not found, or the token has no access: ...` | The token is wrong or has no right to write there. | See [GitHub, reading operations](node-github-read.md), "Typical mistakes". |

A write that fails after GitHub did it, for example a timeout, may have happened. **Retry on fail** can therefore make a comment or an issue twice.

## Limits

A comment, a text of an issue, a pull request or a release is at most 65536 characters, a title 256, a release name and a branch or tag name 255, a commit message 500, labels at most 100 with 50 characters each, a file at most 1,000,000 bytes. **Timeout (seconds)** is 1 to 120, 30 by default; Edit file and Delete file make two calls inside that time.

Related pages: [GitHub](node-github.md), [GitHub, reading operations](node-github-read.md), [HTTP request](node-http.md), [When a node or an action fails](actions-failures.md).
