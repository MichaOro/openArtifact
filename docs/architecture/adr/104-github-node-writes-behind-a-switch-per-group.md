# ADR-104: The GitHub node writes issues, pull requests, reviews, files, releases and invitations, each group behind its own switch, and never merges

**Status:** Accepted  
**Date:** 2026-11-28  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-041](041-github-and-postgres-nodes.md) (the node no longer reads only and comments; *Allow comments* becomes one switch of seven)  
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
