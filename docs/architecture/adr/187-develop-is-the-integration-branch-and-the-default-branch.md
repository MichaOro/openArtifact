# ADR-187: `develop` is the integration branch and the default branch, `main` is what was released

**Status:** Accepted  
**Date:** 2026-12-16  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** —  
**Amended by:** —  
**Implemented in:** `.github/workflows/ci.yml`, `codeql.yml`, `audit.yml`, `pr-build.yml`, `quarantine.yml` (triggers), the ruleset of the repository (it names `main` and the default branch), `.github/CONTRIBUTING.md`, `docs/guides/CI-CD.md`  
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
