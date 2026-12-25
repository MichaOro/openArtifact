# ADR-187: `develop` is the integration branch and the default branch, `main` is what was released

**Status:** Accepted  
**Date:** 2026-12-16  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** —  
**Amended by:** —  
**Implemented in:** `.github/workflows/ci.yml`, `codeql.yml`, `audit.yml`, `pr-build.yml`, `quarantine.yml` (triggers), `.github/workflows/prune-branches.yml` and `tools/prune_merged_branches.py` (update of 2026-12-20), the ruleset of the repository (it names `main` and the default branch), `.github/CONTRIBUTING.md`, `docs/guides/CI-CD.md`  
**Affected chapters:** guide [CI/CD](../../guides/CI-CD.md), [contributing](../../../.github/CONTRIBUTING.md)

### 1. Title

Which branch is the integration branch, and how does a working branch find it?

### 2. Context

Until now every wave of work had its own integration branch (`integration/pipeline-clarity`, `integration/external-cli-lifecycle`). That left a question that neither Git nor GitHub can answer: which one is *the* integration branch now? Git has no flag for it and no rule that allows only one. A pipeline action that merges a finished work package into the integration branch (card without a parent) would have had to guess a name or read it from a setting that someone keeps up to date.

### 3. Decision

1. **`develop` is the one integration branch.** Feature branches (`<type>/<short-name>`) start from it and come back into it. Work is pushed to `develop`, by pull request or, for the owner, directly.
2. **`main` is what was released.** It changes only by a pull request from `develop` (and a hotfix, which is merged back into `develop`). `main` is never ahead of `develop` in content; after a merge commit on `main`, `main` is merged back into `develop`.
3. **`develop` is the default branch of the repository.** `main` keeps its protection: the ruleset names `refs/heads/main` as well as the default branch, so that moving the default does not take it away.
4. **CI runs where work is merged:** pull requests into `main` and into `develop`, and pushes to those two. A push to any other branch starts nothing (card #473 stays). The release and Release Please stay on `main`: the action is told `target-branch: main`, because without it it takes the default branch and would open the release pull request against `develop`.
5. The name is fixed. A name is the only marking Git offers for "the integration branch", and it cannot be wrong or out of date. `integration/**` is no trigger any more.

### 4. Consequences

- A pipeline action finds its target by name (`develop`), with no setting to look up.
- The nightly full run takes `main` and every branch with a new commit; `develop` is such a branch most nights.
- The GitHub node never moves the default branch (ADR-104). A delivery into `develop` therefore cannot be a *Update branch* of that node; it needs the pull request or a deliberate change of that rule, which is not decided here.
- Old `integration/*` branches stay readable and are deleted when their pull request is merged.

## Update (2026-12-19): the pull request into `main` is merged after a green full run of its head commit

Decision 2 says how `main` changes: by a pull request from `develop`. Since the owner's rule of 2026-12-18, that pull request is merged only when a full run (tier `full`: core and extended) of its head commit is green, started by hand with `gh workflow run full.yml -f ref=<head branch>`, and its description names that run. A pull request runs the tier `core` only: pull request #38 was merged on 2026-12-16 nine minutes after its last full run had ended with 16 red tests, all of the tier `extended`, and the nightly run of the next day found 14 of them red on `main` and 15 on `develop`. The rule is kept with the other rules for a pull request in the [CI/CD guide](../../guides/CI-CD.md#rules-for-a-pull-request).

## Update (2026-12-19): the nightly run tests `main` with the `ci.yml` of `develop`

A scheduled run starts from the file on the default branch (decision 3), and `full.yml` calls `ci.yml` by its path (`uses: ./.github/workflows/ci.yml`), which GitHub reads from the same commit. So every branch of the nightly run, `main` included, is tested by the jobs of the `ci.yml` of `develop`, each job on the files of the branch's own commit. Before this record the same held for every other branch, tested by the `ci.yml` of `main` (the job `trigger` runs a tool of the calling commit for that reason, `tests/test_workflows_tiers.py`); now it holds for `main`, which is behind `develop` between two releases. A change of `ci.yml` that needs a file `main` does not have yet (a new tool, a new list) turns `main` red in the nightly run until the next release, so such a change has to work with the files of `main` too. The [CI/CD guide](../../guides/CI-CD.md#nightly-full-run) says it at the nightly run. Found by the review of the pull request from `develop` into `main` (`/code-review`).

## Update (2026-12-20): a branch is deleted automatically only once its content is in `main`

Decision 1 sends pull requests into `develop`, so a branch is merged long before its content reaches `main`. The setting of the repository *Automatically delete head branches* would delete it at that first merge, with the content in `develop` only: should `develop` be reset or a merge be reverted before the release, the content would have no branch left. Because an automatism must exclude a loss of data, the setting **stays off** and must not be switched on. Instead `.github/workflows/prune-branches.yml` runs after every push to `main` (and by hand, with `dry_run` true by default) and `tools/prune_merged_branches.py` deletes a branch only when all of these hold, each checked on the head SHA that GitHub reports for the branch:

1. it is not `main`, not `develop`, not a `release-please--*` branch and not protected;
2. no open pull request has it as head or as base;
3. a merged pull request of this repository (not of a fork) had it as head and its head SHA is that SHA: a branch with new commits after its merge, or a new branch with an old name, is kept;
4. that SHA is an ancestor of the head of `origin/main` fetched in the run (`git merge-base --is-ancestor`; exit 1 keeps the branch, any other exit keeps it and is an error of that branch);
5. the deletion is conditional on that SHA (`git push --force-with-lease=refs/heads/<branch>:<SHA>`), so a branch that moved after the check stays.

If the branches, the open pull requests or the head of `main` cannot be read completely, the run deletes nothing and fails. The job summary lists every branch with the pull request it matched and what happened; a deleted branch is named with its full SHA, and the *Restore branch* button of the merged pull request brings it back. Every deletion is also written the moment it happens, as one line on standard output and one line in the job summary with the branch name and the full SHA, so a run that is cancelled or times out after some deletions still leaves them; names are written as escaped HTML code elements, so a branch name cannot change the markdown of the summary.

A live run happens only from `main`: the workflow's `DRY_RUN` is `false` only on `refs/heads/main`, and the script itself treats a run on any other ref (`GITHUB_REF`) as a dry run whatever its input says and says so in the summary. A run of the workflow on another branch therefore cannot delete, and only the reviewed copy of the script on `main` can.

What is known and what is not: the first run after the release that brings the workflow into `main` is *expected* to delete the branches of merged pull requests that are in `main` by then; this is an expectation until that run has happened. A branch merged by squash or rebase is never deleted by these rules, because its head is not in `main` (rule 4); it stays for manual cleanup.
