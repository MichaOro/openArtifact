---
id: agents-external-target
title: The target of a branch
summary: Give an external coding agent the branch its work goes back to, so that the run reads the difference between the two with the whole history, and the step says how far apart they are.
order: 1165
since: 0.7.0
tags: [agent, external, claude code, opencode, branch, target, difference, history]
---

# The target of a branch

A run of an [external coding agent](agents-external.md) works on a branch. The **target** is the branch that work goes back to: the branch of the card above, or the integration branch of a larger piece of work. The setting is optional and the run never changes the target; it only reads it.

## Read the difference

Set **Target** on the agent or on the Agent node. It may be fixed, or come from a card field (`${card.NAME}`) or an input (`${input.NAME}`), like the Branch. With a target the job does two things it does not do otherwise:

- It clones the **whole history** of the working branch. Without a target it clones the last commit only, which is too little to show a difference.
- It fetches the target into the working copy as `origin/TARGET`, with its history, before the program starts.

The program can then read what the working branch holds and the target does not:

```text
git diff origin/integration/export...HEAD
```

A check of the difference is an agent step with a **Branch**, **If the branch does not exist** set to **Fail the step**, a **Target**, and **Push** off. Its prompt says what to do with the difference, for example "Read `git diff origin/${card.target}...HEAD` and list the defects only". The answer of the program is the output of the step; the run pushes and leaves nothing.

The run pushes one branch, its own working branch, and never the target. The git token goes only to the processes that talk to the repository (the look at it, the clone, the fetch and the push), never to the program.

## What the step says

The `git` data of the step has these keys beside those of [External coding agents](agents-external.md):

- `target`: the target the run was given, and `target_head`, the commit it was at when the job fetched it. Somebody may move the target while the program works; the step still says what the run held.
- `target_contained`: `true` when the working branch holds every commit of `target_head`.
- `behind`: the commits the target has that the working branch lacks. `ahead`: the commits the branch has that the target lacks.

The three last values describe the branch as it stands on the remote after the run: the pushed state when the run pushed (or does not push at all), else the state the run started from. A program that failed gives `target` and `target_head` only.

## What stops a run

A fixed name that is not a branch name is refused when you save the draft and when you publish, a name from a card field when the step starts:

```text expected=err-target-name
The target is a branch name such as export-csv: it starts with a letter or digit, has only letters, digits, dots, underscores, slashes and dashes (at most 101 characters), has no .. and does not end in .lock or /
```

```text expected=err-target-name-run
The target a b is not a branch name such as export-csv: it starts with a letter or digit, has only letters, digits, dots, underscores, slashes and dashes (at most 101 characters), has no .. and does not end in .lock or /
```

A branch is not compared with itself. The base branch may be the target, which is the usual case for a branch made from the branch it goes back to:

```text expected=err-target-self
The target export-csv is the branch of the run itself: choose another branch to compare with
```

A target needs a repository (checked when you publish, and when the step starts):

```text expected=err-target-repo
A target needs a repository: set the repository, or remove the target
```

A target that is not in the repository stops the job before anything is cloned, so that no tokens are spent:

```text expected=err-target-missing
The target integration does not exist in the repository: the run has nothing to compare with or to bring in
```

If the target disappears between the clone and the fetch, the step fails with `The fetch step failed:` and the reason of git. Nothing is pushed.

## Names a run never works on

The default branch of the repository is never the working branch of a run. The same holds for each name on the operator's list `OPENARTIFACT_EXTERNAL_AGENTS_PROTECTED_BRANCHES` ([the settings of the operator](operation-config-code.md)), which no pipeline lifts. The target may be such a name, because it is only read:

```text expected=err-branch-protected
The branch release is protected by the operator (OPENARTIFACT_EXTERNAL_AGENTS_PROTECTED_BRANCHES): a run never pushes to it
```

## The dry run

A dry run fetches nothing; the step says which target it would have used:

```text expected=dry-external-target
Dry run: would have run Claude Code on the repository https://github.com/acme/site and push the branch export-csv (created from the base branch when it is missing), with the target integration fetched with its history
```

## Limits

- A target is a branch name of at most 101 characters, and it is only read.
- A repository with a long history takes longer to clone with a target; each git command of the job has 600 seconds.
- A card field that is empty means no target.
- A later step sees only the pushed state of the branch, as [External coding agents](agents-external.md) says.
