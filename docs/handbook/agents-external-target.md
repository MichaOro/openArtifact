---
id: agents-external-target
title: The target of a branch
summary: Give an external coding agent the branch its work goes back to, so that the run reads the difference with the whole history, and let it bring the target into its branch first and resolve the conflicts, with a step that says what became of the merge.
order: 1165
since: 0.7.0
tags: [agent, external, claude code, opencode, branch, target, difference, history, merge, conflict, bring in]
---

# The target of a branch

A run of an [external coding agent](agents-external.md) works on a branch. The **target** is the branch that work goes back to: the branch of the card above, or the integration branch of a larger piece of work. The setting is optional and the run never changes the target; it only reads it.

## Read the difference

Set **Target** on the agent or on the Agent node. It may be fixed, come from a card field (`${card.NAME}`) or from the run (`${input.NAME}`, a value an earlier step computes), like the Branch. With a target the job does two things it does not do otherwise:

- It clones the **whole history** of the working branch. Without a target it clones the last commit only, which is too little to show a difference.
- It fetches the target into the working copy as `origin/TARGET`, with its history, before the program starts.

The program can then read what the working branch holds and the target does not:

```text
git diff origin/integration/export...HEAD
```

A check of the difference is an agent step with a **Branch**, **Missing branch** set to **Fail the step**, a **Target**, and **Push** off. Its prompt says what to do with the difference, for example "Read `git diff origin/${card.target}...HEAD` and list the defects only". The answer of the program is the output of the step; the run pushes and leaves nothing.

The run pushes one branch, its own working branch, and never the target. That holds with the merge too. The git token goes only to the processes that talk to the repository (the look at it, the clone, the fetch and the push), never to the program.

## Bring the target in

Switch on **Bring in the target first** to merge the target into the working branch before the program starts, so that it works on the branch with the target in it and resolves what conflicts. The setting is offered once a **Target** is added, and the Agent node can set it for itself. It needs a **Target**, a **Branch** that you named and **Push the new branch** on: the merge is made into your branch, and it is lost with the job unless it is pushed.

The job merges the commit the target was at when it was fetched. A merge that does not conflict is committed by the job with the message `Merge branch 'TARGET' into BRANCH`, and the program starts on the merged branch. A merge that conflicts is **left in progress**: the files hold the conflict markers of git, and `git status` tells the program where it is. **The application adds nothing to your prompt.** Your prompt says what to do, for example: "If a merge is in progress, resolve every conflict and keep both intentions. Mark each resolved file with `git add`. Run the tests."

After the program the job checks the merge. A file that is still unmerged in the index (a resolved file that was not marked with `git add` is still unmerged), or a file that was in conflict and still holds a line of seven `<` or seven `>`, is a conflict that is left. If none is left, the job concludes the merge itself when the program did not, with the message git prepared, commits the rest and pushes the branch. If one is left, **nothing is committed or pushed**, the remote branch and the target stay as they were, and the step fails with the files in `conflicts`:

```text expected=err-merge-unresolved
The merge of the target integration into the branch export-csv is not resolved (export.py): nothing was pushed, so that no conflict is sent
```

A target that cannot be merged at all, for example one with no history in common with the branch, stops the job before the program starts, and no model is asked:

```text expected=err-merge-unrelated
The target integration could not be merged into the branch export-csv: fatal: refusing to merge unrelated histories
```

The step says in `merged` what became of the merge:

| `merged` | What happened |
|---|---|
| `not_asked` | The setting is off. |
| `up_to_date` | The branch held the target already. Nothing was merged. |
| `merged` | A merge without conflicts. A branch that was only behind the target is moved up to it. |
| `conflicts_resolved` | The merge conflicted and the program resolved it; the merge is in the pushed branch. |
| `conflicts_left` | A conflict was left; nothing was pushed. |
| `aborted` | The program aborted the merge, or took the target out. Its other work is pushed without the target and `target_contained` is `false`. |

`conflicts` lists the files that conflicted, at most 50 (`conflicts_truncated` says when the list is cut), the ones still in conflict when `merged` is `conflicts_left`.

The merge runs with the git identity of the job, without the hooks of the repository, without an editor and without any program that a configuration could name: a merge driver, a filter or a check of signatures. A `.gitattributes` file of the repository may name a driver, but a program only comes from a configuration, which a clone does not bring. If the configuration of the working copy is not the one a clone writes, the job refuses to merge, and nothing is run:

```text expected=err-merge-config
The target integration could not be merged into the branch export-csv: the setting core.editor is not one a clone makes
```

Starting the step again, after a failure, continues from the branch on the remote, as every later step does. Settings that do not fit the merge are refused when you save or publish, and a field of the card that is empty when the step starts stops it before any job:

```text expected=err-bring-in-target
Bring in the target first needs a Target to bring in: set the target, or switch it off
```

```text expected=err-bring-in-branch
Bring in the target first needs a Branch with a name, which the merge is made into and pushed: set the branch, or switch it off
```

```text expected=err-bring-in-push
Bring in the target first needs Push branch on, else the merge is lost: switch pushing on, or switch it off
```

A pipeline that names a Target or a Branch from a card field asks for these fields before it starts, when the step brings the target in (**Needed fields**).

## What the step says

The `git` data of the step has these keys beside those of [External coding agents](agents-external.md):

- `target`: the target the run was given, and `target_head`, the commit it was at when the job fetched it. Somebody may move the target while the program works; the step still says what the run held.
- `target_contained`: `true` when the working branch holds every commit of `target_head`.
- `behind`: the commits the target has that the working branch lacks. `ahead`: the commits the branch has that the target lacks.
- `merged` and `conflicts`, as above.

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

A dry run fetches and merges nothing; the step says which target it would have used, and that it would have been brought in:

```text expected=dry-external-target
Dry run: would have run Claude Code on the repository https://github.com/acme/site and push the branch export-csv (created from the base branch when it is missing), with the target integration fetched with its history
```

```text expected=dry-external-bring-in
Dry run: would have run Claude Code on the repository https://github.com/acme/site and push the branch export-csv (created from the base branch when it is missing), with the target integration fetched with its history and merged into the branch first (a conflict is left for the agent)
```

## Limits

- A target is a branch name of at most 101 characters, and it is only read.
- A repository with a long history takes longer to clone with a target; each git command of the job has 600 seconds.
- A card field that is empty means no target.
- A later step sees only the pushed state of the branch, as [External coding agents](agents-external.md) says.
