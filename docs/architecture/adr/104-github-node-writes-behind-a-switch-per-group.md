# ADR-104: The GitHub node writes issues, pull requests, reviews, files, releases and invitations, each group behind its own switch, and never merges

**Status:** Accepted  
**Date:** 2026-11-28  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-041](041-github-and-postgres-nodes.md) (the node no longer reads only and comments; *Allow comments* becomes one switch of seven)  
**Amended by:** — (the Update of 2026-12-13 below changes the line "no branch deleted"; ADR-183 becomes an "Amended by" line on both sides when it is accepted)  
**Relates to:** [ADR-183](183-an-external-agent-works-on-a-branch-that-is-carried-along-and-merged-back.md) (the branch lifecycle of external agents, proposed: sections 2.4, 6.4, decisions 3 and 7, increment 4)  
**Implemented in:** `engine/github_runner.py` (`WRITE_SWITCHES`, `check_switch`, the `_*_request` functions, `_sha_request`), `graph/nodes/github.yaml`, `graph/validators.py` (`github_account`, `github_release`), `engine/dry_run.py` (`would_have`), `i18n/locales/de.json`, tests `test_github_node_writes.py`, `test_github_postgres_graph.py`, `github_support.py`  
**Affected chapters:** guides [execution nodes](../../guides/execution-nodes.md#github-node), [security](../../guides/security.md)

## 1. Context

ADR-041 built the GitHub node read-only with one write, *Create comment*, behind *Allow comments*; 24 operations were greyed as reminders.
Card #159 (from the archived card #24, "submit the result for adoption, never adopt it yourself") asks for the rest: the missing reads, and
writing issues, pull requests, reviews, files and releases, with no merge. The owner chose a switch per group (variant A of the card) over one
switch *Allow writes*.

## 2. Decision

- **Every operation is built, nothing is greyed.** The card first left *Invite user* out (it invites people into a single-user
  application); the owner then asked for a complete node without WIP (2026-11-28), so it is built behind its own switch. The lists of
  Organization and User work on an *account* (a new setting shown instead of *Repository*); *Invite user* takes both.
- **One switch per group, off by default:** *Allow comments* (Create comment), *Allow issues* (Create, Edit, Lock issue), *Allow pull
  requests* (Create, Update pull request), *Allow reviews* (Create, Update review), *Allow files* (Create, Edit, Delete file), *Allow
  releases* (Create, Update, Delete release), *Allow invitations* (Invite user). With the switch off the node fails with "<Operation> is off: turn on '<Switch>' on the node"
  before it sends anything (also before the read that a file edit needs), and the card shows "(off)". The table is `WRITE_SWITCHES`.
- **No merge, no closing, no branch deleted.** There is no address of a merge or of the git references in the code. *Update pull request*
  sends only the title, the text and the base; *Edit issue* sends the title, the text and the labels but **never a state**, because GitHub's
  issue numbers are pull requests too and a state there would close one. A test runs every operation with every switch on and every
  setting filled (also a closed state) and checks that no request goes to a merge or to `/git/` and none sends a state.
- **An invitation gives at most *maintain*.** *Invite user* offers read, triage, write and maintain; *admin* is not offered (it could
  delete the repository). Someone who already has access is not invited again (GitHub answers 204: `invited: false`).
- **A review may approve.** *Create review* offers Comment, Approve and Request changes; approving is not merging, and it is behind *Allow
  reviews*.
- **Files:** *Create file* commits a new file; *Edit file* and *Delete file* read the file's blob on the target branch first and name it, so
  they fail rather than overwrite a newer version; a folder is refused. At most 1 MB is written.
- **What a write returns:** the object's facts with `url` (also the output), so `${node.X.data.url}` and `${node.X.data.number}` work in a
  later node; Lock issue, Delete release and an Invite user that was not needed (GitHub answers 204) return `number`/`id` with `locked`/`deleted`.
- **Values:** texts may hold `${node...}` and `${var...}` and never `${secret...}` (check `not_secret`); titles at most 256 characters,
  texts 65536; a branch, a tag or a target is a git name without spaces or `..`; the number, the review and the release ID are whole
  numbers (Get release also takes `latest`); an account is a GitHub name. GitHub's reason for a refusal (also the first entry of
  `errors`, such as "No commits between main and x") is in the node's reason.
- **Dry run:** the reads are declared in `effect.reading` and run; every write is skipped (and can be mocked, ADR-087), and the step says
  what it would have sent (the comment, else the title, the text or the commit message).

## 3. Consequences

- A node can now change a repository: give its token only the scopes the flow needs (a fine-grained token on one repository).
- Everything is tested against the stand-in server only; field names, token rights and limits of real GitHub show on the first real run.
- Not built: *Update release* does not change draft or pre-release (publishing a draft release), *Create issue* sets no assignees,
  *Create review* has no line comments, the traffic lists (popular paths, referrers) need push access and have no limit setting (GitHub
  returns the top ten).

## Update (2026-12-13): the resource Branch, with Create, Update (fast-forward only) and Delete

**What changes, and why.** The owner decided on 2026-12-13 that the branch operations belong in the GitHub node and that there is no second
repository node (a second node that talks about repositories only confuses). [ADR-183](183-an-external-agent-works-on-a-branch-that-is-carried-along-and-merged-back.md)
works the design out (sections 2.4 and 6.4, decisions 3 and 7, increment 4 of section 12) and is still *proposed*; this Update records the
one line of this record that the owner reversed knowingly, so that the code and its tests can follow the documentation (arc42
[8.9](../arc42/08-cross-cutting-concepts/08.09-handling-red-tests.md)). It changes the third point of section 2 ("No merge, no closing, no
branch deleted. There is no address of a merge or of the git references in the code") **for branches only**, and nothing else of this record.
If ADR-183 is not accepted as it stands, this Update is revisited with it.

**What holds now.**

- **A resource Branch with three writes, behind one new switch.** *Create branch* (a new branch at a commit), *Update branch* (moves a branch to
  a commit, **fast-forward only**) and *Delete branch*, all behind **Allow branches** (`allow_branches`, off by default, one more row of
  `WRITE_SWITCHES`). With the switch off the node fails before it sends anything, as for every group. The reads of the resource (Get, List,
  Compare) need no switch and follow with ADR-183, increment 5.
- **Never force.** *Update branch* always sends `"force": false`; there is no setting that sends anything else. A commit that does not contain
  the current tip of the branch is refused by GitHub ("not a fast forward") and the node fails with the error kind `refused` and GitHub's reason.
- **The default branch and the operator's protected names are never moved or deleted.** The node reads `default_branch` of the repository first.
  A branch that is the default branch, or a name of the operator's list `OPENARTIFACT_EXTERNAL_AGENTS_PROTECTED_BRANCHES` (names, comma
  separated, empty by default; a setting of the instance, not of a node, so that whoever edits a pipeline cannot lift it), is refused before any
  write, with the switch on or off. *Create branch* never replaces anything: a name that exists is refused.
- **Still no merge and no closing.** The node never merges a pull request or a branch and never closes one; the last step of a tree of branches
  is a pull request that a person merges. *Update pull request* and *Edit issue* are unchanged. The only git addresses the node calls are
  `/git/refs` (create), `/git/refs/heads/NAME` (update, delete) and `/git/ref/heads/NAME` (a read that turns a branch name into the commit it
  points at).
- **The test that pinned the old line is replaced, not weakened.** `test_no_operation_merges_closes_or_deletes_a_branch` failed on any request to
  `/git/`, to a branch address or to a merge. Tests that say what holds now take its place: nothing merges, nothing closes, nothing forces, the
  default branch and a protected name are untouchable, and a branch write needs the switch.

**Consequences.** A token that may write a repository's contents can now also create, move forward and delete branches through this node, when
the switch is on: give it only the repository the flow needs (GitHub's reference of the REST API, read on 2026-12-13, names the permission *Contents* with write
access for the three reference endpoints). A protected branch of the host is respected, since the call is an ordinary
call of the token. *Not verified:* the behaviour of real GitHub (its wording of a refusal, the rights of a token, branch protection) was not tried;
the stand-in server of the tests follows GitHub's documentation, and the node falls back to GitHub's own reason when a wording differs.
Everything else of this record stands as written.

**Implemented in (this Update):** `engine/github_runner.py` (`WRITE_SWITCHES`, the branch functions), `engine/executors.py` and `config.py` (the
operator's list), `graph/nodes/github.yaml`, `graph/validators.py` (`github_branch`), `engine/dry_run.py`, `i18n/locales/de.json`, tests
`test_github_node_writes.py`, `github_support.py`; handbook pages `node-github-write` and `node-github`, guides [execution nodes](../../guides/execution-nodes.md#github-node)
and [security](../../guides/security.md).
