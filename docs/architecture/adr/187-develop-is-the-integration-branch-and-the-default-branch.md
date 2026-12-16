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
