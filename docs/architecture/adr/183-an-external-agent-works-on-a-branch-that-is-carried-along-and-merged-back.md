# ADR-183: An external coding agent works on a branch that is carried along and is merged back, one step at a time

**Status:** Proposed  
**Date:** 2026-12-13  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** — (while proposed; on acceptance the relations below become Amends lines on both sides: ADR-116 §2 point 8 and §3, last paragraph, "a new branch for each run", and ADR-104 §2 third point, "no branch deleted, no reference touched")  
**Amended by:** —  
**Relates to:** ADR-116 (external coding agents through the runner, addenda 1 to 4), ADR-113 (a container for each job), ADR-104 (the GitHub node writes behind a switch for each group), ADR-087 (mock data for the dry run), ADR-102 (secrets only through credentials), ADR-100, ADR-128 and ADR-129 (the limit, the weighted quota and the queue of executions), ADR-094 (one process for each data directory), ADR-136 (one owner for each state of the engine), ADR-064 (the card is a source of the run), ADR-109 and ADR-182 (cards, children, waiting and waking), ADR-111 (the Artifact node changes cards), ADR-143 (notifications), ADR-142 (one standard length for content), ADR-177 (how an earlier concept was written)  
**Implemented in:** documentation only (a concept). Section 12 names the files of each increment.  
**Affected chapters:** when built: the handbook pages `agents-external`, `node-agent`, `node-github`, `node-github-read`, `node-github-write`, the recipes, arc42 chapters 5.3 (backend components) and 8.5 (execution nodes and their safety), the guide [security](../../guides/security.md)

## Changes of 2026-12-13 (second and third reading)

**Second reading.** The owner asked for little automation, each step an action of the user's own, and a working branch that the user could keep locally for as long as he likes. What stays from it: the user's view starts with the manual way (2.5) and the automated ways are second and shorter (2.6); the increments are checked against the manual flow (section 12).

**Third reading.** The owner rejected a separate "Git" node (a second repository node only confuses) and decided that the work between runs lives on the remote. What changed against the second reading:

1. **No Git node.** The branch operations are the resource **Branch of the GitHub node** (Get, List, Compare, Create, Update fast-forward only, Delete) behind one switch, *Allow branches*; the default branch and the operator's protected names are never moved or deleted. **ADR-104 is amended knowingly and its test replaced**, as in the first version. The Git node is a considered option with the owner's reason (section 5, option F). *Publish* and *Take* do not exist.
2. **Local is not built.** "Private for a long time" is the user's own branch names on the remote, a private repository, or a git server of his own over https; section 9.3 says what works today and what does not. The analysis of a local store (three jobs, a checked bundle, costs, what it would take) is kept short in 9.4. Gone: the setting *Where the branch lives*, the store, the two switches, the increments for them and decisions 15 to 21 of the second reading.
3. **The manual example is entirely on the remote** (2.5). The rule is stated plainly (2.1): a run leaves only what it pushes at its end; a later step sees only the pushed state.
4. **Increments:** nine, remote only (section 12). The order was checked against the manual flow: bring-in (3) before the Branch writes (4), the reads (5) last, since no step of the manual flow needs them. Decision 16.
5. **Decisions** (section 13): sixteen. Changed: 1 (scope: remote only) and 11 (no second repository node). Confirmed: 3 (amend ADR-104). New: 15 (private work, documented and not built) and 16 (the order of 3 to 5). Known limits (section 14) lose those of the store and gain the plain ones of a remote-only scope.

References are to symbols of the branch `integration/pipeline-clarity` at `528c3d92`; line numbers move, the symbols do not. "The sketch" is the first outline of the coordinator that this record weighs against other approaches (section 5).

## 1. Title

How the work of an external coding agent (Claude Code, OpenCode) runs on a git branch that is carried along over any number of steps (code, review, code again, merge), how the result of one branch is brought back into the branch it came from, level after level, with several agents working side by side, and what the application has to know, keep and guard for that. Each step is an action the user starts himself; the whole lifecycle in one pipeline is possible and not the aim. The remote is the place where the work lives between runs; a local origin is analysed and not built (section 9.4).

**In short (the recommendation).**

1. The product knows no levels. A run has a **working branch** and, optionally, a **target** (the branch it came from and goes back to). A tree of any depth is the same pair repeated; the application keeps no tree.
2. The Agent node (external runtimes) learns three settings: *Branch* (work on this branch: create it from the base branch if it is not there, or continue it), *Target* (fetch it with its history so that the agent can read the difference) and *Bring in the target first* (merge the target into the working branch before the agent starts; the agent resolves conflicts and runs the tests, as the user's prompt says).
3. **A run leaves only what it pushes at its end.** The container and everything in it that was not pushed is gone; a later step sees only the pushed state on the remote (2.1).
4. An agent run changes **only its own working branch**, by a push that cannot overwrite anything (an expected value, and only a descendant of what the run started from). It never pushes to the base branch, to the default branch of the repository or to the target. This keeps the guarantee of ADR-116 in its spirit: today "the base is never changed", afterwards "a run changes nothing but its own branch".
5. **Delivery** is not a mode of the agent run. It is a fast-forward of the target to the tip of the working branch, a small explicit write of the GitHub node (new resource *Branch*: Get, List, Compare, Create, Update fast-forward only, Delete), behind one switch like every other write group of ADR-104, never on the default branch or a protected name. It is the GitHub node the owner expects for deleting a branch; today it cannot (ADR-104 forbids it and a test enforces it), so this record amends ADR-104. A separate Git node was considered and rejected by the owner (section 5, option F).
6. "Update, then fast-forward": the working branch takes in the target (conflicts are resolved on the child's side, by the agent, tests can run), then the target is advanced by a step that cannot conflict. If the target moved in the meantime, the fast-forward is refused and the first step is repeated (a clean repeat costs nothing when the agent is told to run only on conflicts). The tested state is exactly the state that becomes the target.
7. Merge, never rebase, never force: nothing is rewritten, so a branch that others are based on stays valid.
8. "Conflict-free" means: no silent loss, no half-merged target, every conflict met and resolved on the side of the branch that delivers. It does not mean that no two branches change the same lines (section 7 says where that surfaces).
9. Two runs on the same branch never run together: refused at the start (one owner module, memory only), and the expected-value push is the backstop for everything the application does not see.
10. No registry of branches. The values (card fields, `data.git`) are the pointers and the remote is the truth. A read-only list of a card's branches can be derived from its step data later.
11. **Keeping work private for a long time** is done on the remote: his own branch names, a private repository, or a git server of his own over https (9.3 says what works today and what does not). A local store was worked out and is **not built**; section 9.4 keeps the reasoning and what it would take.
12. Order: nine increments, remote only (section 12); the first usable result for the manual flow is a named branch he continues, after increment 2. Sixteen decisions of the owner are in section 13.

## 2. The user's view

### 2.1 The words

No level has a name in the product. The words are these, and the examples that use a tree (an integration branch, a branch for a larger piece of work, a branch for a part of it, branches for work packages) are examples only.

| Word | Meaning |
|---|---|
| **Working branch** | The branch a run works on and pushes to. Created by the run or made by the user beforehand. |
| **Base branch** | The branch the working branch is created from when it is not there yet (the setting that exists today). |
| **Target** | The branch the work goes back to: the working branch of the card above, in a tree. Optional. |
| **Bring in** | Merge the current state of the target into the working branch, in a run of the agent. |
| **Deliver** | Advance the target to the tip of the working branch by a fast-forward. Possible only when the working branch contains the tip of the target. |

**The rule that carries everything else: a run leaves only what it pushes at its end.** A run is a throw-away container (ADR-116, ADR-113). When it ends, the container and everything in it that was not pushed is gone: files not committed, a commit not pushed, the state of the working copy, caches. A later step, in the same pipeline or in an action he starts a week later, sees **only the pushed state** of the branch on the remote. The remote is where the work lives between runs. It keeps the guarantees of section 7 simple, and it costs one thing: work that is not ready must still be pushed to survive, to a branch of its own (section 9.3 says how that stays private enough), and a step that fails before its push loses its work with the job (section 8).

### 2.2 What the user does, and where

| He wants to | He uses | Why this place |
|---|---|---|
| (i) **Make** a branch under his own name | A GitHub node, resource **Branch**, operation *Create branch*; or the first run of an Agent node, which makes the branch (*If the branch does not exist: create*) | The GitHub node is where he already works with repositories. The first run needs no extra step. |
| (ii) **Implement** on it | An **Agent node** with runtime Claude Code or OpenCode: *Repository*, *Branch* (his own branch or a name he gives), *Base branch*, a prompt (which may hold `${card.body}`) | The place where the coding agent already is. *Repository* and *Base branch* take their value from a card field today; *Branch* is one more. No new node. |
| (iii) **Continue** on it, in a later action or in a later run of another card | An Agent node with the same *Branch* value, *If the branch does not exist: fail* | The branch is a value. Whoever has the value continues. The remote holds the work, so nothing else has to be carried. |
| (iv) **Review** | An Agent node (another runtime and model if he likes) with *Branch*, *Target*, *Push* off. It reads `git diff origin/TARGET...HEAD`; its answer is the output | Review is an agent task with a prompt, not a git operation. The only thing it lacks today is the difference (history and the target), which *Target* gives. |
| (v) **Merge back**, when he decides | An Agent node with *Bring in the target first* on, started by him; then, started by him, a GitHub node, resource **Branch**, operation **Update branch** | The merge needs the agent (conflicts), so it is the Agent node. The advance of the target needs no agent and must be explicit, so it is a write of the GitHub node, which already has the culture of "a write needs its switch" (ADR-104). |
| (vi) **Clean up** | A GitHub node, resource **Branch**, operation **Delete branch** | What the owner expects (he would delete a branch with the GitHub node). The default branch is never deleted. |

### 2.3 The new settings of the Agent node

They belong to the group *Runtime* of the external runtimes, are optional, inherit from the agent and can be overridden by the node, exactly like *Repository* and *Base branch* (`graph/nodes/agent.yaml`, `agents/runtimes.py` `EXTERNAL_ONLY`). A setting that does not apply to the runtime is refused when saving, never ignored (ADR-116 addendum 2). None of them is required, and with none set the node behaves as today.

| Setting | Key | What it does |
|---|---|---|
| Branch | `branch` | The working branch. May hold `${card.NAME}` and `${input.NAME}`. Empty: as today, a new branch `openartifact/run-...` for this run. |
| If the branch does not exist | `branch_missing` | *Create it from the base branch* (default) or *Fail the step*. Shown only with *Branch*. The first coding step creates, every later step fails when the branch is gone (section 8). |
| Target | `target` | The branch this work goes back to. May hold `${card.NAME}` and `${input.NAME}`. The run fetches it with enough history for the agent to read the difference. Nothing is ever pushed to it by the run. |
| Bring in the target first | `bring_in` | Before the agent starts, the job merges the target into the working branch. A clean merge is committed by the job; conflicts are left in the working tree for the agent. Shown only with *Target*. |

*Later (increment 7):* *Run the agent only on conflicts* (`only_on_conflict`): a merge that is clean or not needed ends the step without a model call.

The rules that come with them: a *Branch* equal to the base branch or to the default branch of the repository is refused before anything is pushed (the first is today's rule, the second is new); the operator may name more protected names (section 10). The name follows the existing check of the job (a plain git name of at most 101 characters, no `..`, no end in `.lock` or `/`); a branch name is an identifier, not a content string, so the standard length of ADR-142 does not apply to it.

### 2.4 The GitHub node: the resource Branch

Written in the style of ADR-104. The operations of reading need no switch; those that write are behind one new switch *Allow branches*, off by default, and the node fails before it sends anything when it is off.

| Operation | Needs | Does | Result (`data`) |
|---|---|---|---|
| Get branch | Repository, Branch | reads one branch | `name`, `sha`, `protected`, `is_default` |
| List branches | Repository, Limit | the newest page | `items`, `count`, `truncated` |
| Compare branches | Repository, Base, Head | `status`, how far ahead and behind | `status` (`ahead`, `behind`, `diverged`, `identical`), `ahead_by`, `behind_by`, `merge_base`, `files` (up to 300) |
| Create branch (writes) | Branch, Commit (a sha or a branch name) | makes a new branch at a commit | `name`, `sha`, `created` |
| Update branch (writes) | Branch (the target), Commit (the new tip: a sha or a branch name) | moves the branch to that commit **only as a fast-forward** | `name`, `sha`, `updated` |
| Delete branch (writes) | Branch | deletes the branch | `name`, `deleted` |

A *Commit* that is a branch name is resolved to its sha by one read first. Two refusals that no switch lifts: the node never updates or deletes the **default branch** of the repository (it reads `default_branch` first) or a name in the operator's list of protected names (section 10), and it never sends `force`. *Update branch* answers `refused` with GitHub's reason when the new tip does not contain the old one ("not a fast-forward"): that is the signal "the target moved, bring it in again". The node still never merges or closes a pull request (ADR-104): the last step of a tree is a pull request made by the GitHub node and merged by a person.

### 2.5 Worked example 1: the user's own steps, one at a time, nothing automatic

The names in the examples (`export-csv`, `integration/export`, `work/50`) are examples, like the shape of the tree. The card **#41 Export** has three fields that he defined himself: `repository` (the https address), `branch` (`export-csv`, typed by him) and `target` (`integration/export`). The pipeline of the card has one action for each step below, and **he starts each action himself** with *Start processing* on the card, naming the action ([Starting a pipeline](../../handbook/pipelines-starting.md); a start by hand keeps its choice for the next start). Nothing starts the next step but he. There is no loop, no If node and no parent or child card in this example, and everything happens on the remote.

1. **Make the branches** (action 1, once; or skip it and let the first run of step 2 make the working branch). Two GitHub nodes, resource *Branch*, operation *Create branch*, *Allow branches* on: `${card.target}` at `main`, then `${card.branch}` at `${card.target}` (the *Commit* is a branch name, which the node resolves to its tip). Both branches now exist on the remote and nothing else changed.
2. **Implement** (action 2). Agent node, runtime Claude Code, provider and model of his choice. *Repository* `${card.repository}`, *Branch* `${card.branch}`, *If the branch does not exist* fail, *Push* on, prompt `${card.body}` and his instructions. The job clones `export-csv`, the agent works, the job commits and pushes. **What the run leaves is what it pushed** (2.1). The step says `git.created = false`, `git.head = <sha>`, `git.pushed = true`; the notification box tells him "Execution #812 passed" (ADR-143).
3. **Review** (action 3, a second agent, OpenCode with another model). Same *Branch*, fail if missing, *Target* `${card.target}`, *Push* off. Prompt: "Review the difference between `origin/${card.target}` and `HEAD` (`git diff origin/${card.target}...HEAD`). List defects only." The output is the review; an Artifact node *Create Comment* writes `${(Review).output}` on the card, so he reads it where he reads everything else. Nothing of this run is kept: it pushed nothing.
4. **Implement again** (action 4, the node of action 2 with another prompt). He writes what he wants fixed into a card field (`fixes`) and starts the action. The job clones `export-csv` as it is on the remote (`git.started_from` is the `head` of action 2), the agent commits on top, the job pushes a write that can only add to what it started from. He may do 3 and 4 as often as he likes, and leave the card for days; nothing waits for him but the remote.
5. **Decide.** No node does this. He reads the review and the step's `git` data and starts the next action, or does not.
6. **Merge back** (action 5). Agent node, *Branch* `${card.branch}`, *Target* `${card.target}`, *Bring in the target first* on, *Push* on. Prompt: "If a merge is in progress, resolve every conflict and keep both intentions. Run `make test`. Reply with the last line `TESTS PASSED` or `TESTS FAILED`." If the target had not moved, the merge is empty and the agent only runs the tests. The merge result is pushed to `export-csv`. He reads the step: `git.target_contained = true`, the last line of the output.
7. **Move the target forward** (action 6). GitHub node, resource *Branch*, operation *Update branch*, *Branch* `${card.target}`, *Commit* `${card.branch}`, *Allow branches* on. A fast-forward only. If another card delivered into `integration/export` meanwhile, the node answers `refused` with GitHub's reason ("not a fast-forward") and he starts action 5 again. (To move to exactly the commit that was tested, he copies `git.head` of action 5 into a card field and uses it as the *Commit*.)
8. **Clean up, when he wants** (action 7). GitHub node, *Delete branch* `${card.branch}`. A pull request from `integration/export` into `main` can follow with the GitHub node as today, merged by a person: no node ever changes the default branch.

**The same with branches that he keeps for a long time.** Nothing differs: a branch he does not merge or delete stays on the remote as long as he likes. Section 9.3 says what keeps such a branch private enough, and what does not.

### 2.6 The automated ways, shorter

Some users will build the whole lifecycle in one pipeline. It uses the same nodes and settings, nothing else is needed.

**Example 2: one branch, code, review, fix, merge back, deliver, in one pipeline.** *Code* (Agent node, *Branch* `${card.branch}`, create when missing) then *Review* (Agent node with *Target*, *Push* off; an Artifact node *Create Comment* writes the review on the card) then an *Ask yes or no* node (ADR-105: the run ends and his answer starts a new one) then *Fix* (the node of *Code*, another prompt, fail when missing; review and fix repeat as often as he answers no) then *Merge back* (Agent node, *Bring in the target first*, last line `TESTS PASSED`). An **If** node tests that line and `${(Merge).data.git.target_contained}`; its pass port leads to a GitHub node *Update branch* (`${card.target}` to `${(Merge).data.git.head}`). If that answers `refused` (the target moved between the merge and the delivery), a **Repeat** node of at most three rounds (ADR-122) goes back to *Merge back*. Afterwards a GitHub node *Delete branch* and an Artifact node *Update Lane* finish the card. Where "the tests" run, the application does not judge: the verdict is a line of the agent's text (section 7.2), and the gate is the user's If node, the same kind of gate he builds anywhere else.

**Example 3: two pieces deliver into one parent, the second meets a conflict.** The parent card **#50** has its branch `work/50` and the target `integration/export`. Its first action is planning by the internal agent (no repository): it makes two child cards with an Artifact node *Create Card* (fields `repository` and `target` = `${card.branch}`), starts them with *Start Processing* in a **For Each** loop and parks the card with **Wait for children** (ADR-182). Each child writes `branch` = `work/${card.number}` into its own card, then runs *Code* (*Base branch* and *Target* both `${card.target}`), *Merge back*, *Update branch*, an Artifact node *Update Lane* and *Wake Parent*. The runner starts at most four agent jobs at once (`OPENARTIFACT_RUNNER_MAX_PARALLEL`, default 4) and the weighted quota (ADR-128) holds the rest in the queue (ADR-129). Both change `export.py`, #51 in lines 10 to 20, #52 in lines 15 to 25.

- **#51 is done first.** Its *Merge back* finds `work/50` unchanged, the tests pass, *Update branch* moves `work/50` to the tip of `work/51` (a fast-forward). It wakes the parent: one of two.
- **#52 is done second.** Its *Merge back* fetches `work/50`, which now holds #51's change, and merges it into `work/52`: **a conflict in `export.py`**, met on the side of #52. The agent resolves it (the prompt tells it to keep both behaviours), runs the tests, the job commits the merge and pushes `work/52`. *Update branch* moves `work/50` to the tip of `work/52`, a fast-forward because `work/52` now contains everything `work/50` had. Nothing of #51 is overwritten.
- **A third piece delivered between #52's merge and delivery:** *Update branch* answers `refused`, the Repeat goes back to *Merge back*, the new merge brings that piece in; with *Run the agent only on conflicts* a clean repeat costs no tokens.
- **The agent cannot resolve the conflict:** the step ends without a push of an unfinished merge; `work/52` and `work/50` stay as they were, the step shows `git.conflicts = ["export.py"]`, #52 does not wake the parent ("1 of 2 done"). He changes the prompt and starts the card again; the run continues from `work/52`.

When both children have woken the parent, it goes on in a new run: a review on `work/50` (an Agent node with *Branch* `${card.branch}`, fail if missing), the same *Merge back* and *Update branch* into `integration/export`, then *Wake Parent* again. The same pipeline works at every depth, because every card does the same thing: work on its branch, bring in its target, deliver to it. Cards whose work is planning only (no repository) have no branch of their own to push; they hand the branch value on to their children and wait.

### 2.7 How the branch name travels

- **As a value.** A branch is a text. It is a fixed value, a card field (`${card.NAME}`, live at the start of every node, ADR-064 addendum), a value of the action (`${input.NAME}`) or a value mapped from a step. A node result is mapped like this: `${(Code).data.git.branch}` in an Edit Fields node, in the mapping of an input, or in the *Value* of an Artifact node *Update Field* (nested keys work, `${(Fill).data.user.name}` is documented). **What a setting of the Agent node cannot read directly:** `repo`, `base`, `branch` and `target` resolve `${input.NAME}` and `${card.NAME}` only (`agents/render.py`, `fill`); a `${(Node)...}` in them is not resolved. A node result therefore goes through a card field or an input first. The field is the better carrier, because a later action and another card can read it.
- **The pair.** The pair (branch, target) is the only thing a card needs, and it is two card fields: the card's own `branch` and the `target` that its parent wrote when it made the card (the parent knows its own branch). A child can also read both from its parent (Artifact node *Get Parent*, then *Get Field* on that card). The depth of the tree is the depth of the cards (ADR-182); the product has no other tree.
- **Names.** Git refuses a branch whose name is a path in front of another (`work/50` and `work/50/part`: the second cannot be made, tried with git 2.43.0 in 3.8). Names with the card number in a flat form (`work/<number>`, `integration/<name>`) avoid that and tell a person which card a branch belongs to, also after the card is gone. The application does not enforce a scheme; the push says why it fails (section 8).
- **What a run reports** (`data.git`, section 6.8): `branch`, `created`, `started_from`, `head`, `target`, `target_head`, `target_contained`, `merged`, `conflicts`, `pushed`, `changed_files`, `reason`.

### 2.8 How he notices that a step is finished

Nothing new is needed for this. A step ends when its node ends; in the manual way he starts the next action himself, in a pipeline the next node follows. A run that ends shows a notification (ADR-143), the card's history shows the steps and `git`, a card can be watched, a parent that waits is woken by its children (ADR-182). "Satisfied?" is an *Ask yes or no* node, so the run ends at it and goes on with his answer (ADR-105). A step that did not leave the branch usable says so in its reason and in `git.reason`.

## 3. Context

### 3.1 The owner's wishes (2026-12-13, not reopened here)

An implementation order goes to an external CLI with an external provider and model; the instructions always come from the prompt. The work runs isolated on a branch, one he made himself or one made for it, and **the same branch is carried along** for as many rounds as he likes. The result is brought into a parent branch, again through the CLI with a prompt so that it can resolve conflicts. Branches form a tree of any depth below an integration branch (his example, not a fixed shape); work packages may run side by side, each on its own branch, each merging back into its parent's branch. Upper levels are often planning by the internal agent without a repository. Parallel work must never corrupt or silently overwrite each other's work, and everything leads back to the integration branch. The name travels as a value; branch and worktree are known to and managed by the application. Remote branches at least, a local option possible, the order left to this record. Built in small increments.

**The second and third reading (same day):** little automation. Each step is the user's own action, for his control: implement on a branch, review in a separate action, merge in another action of its own when he decides. The owner first asked for a branch that the user makes locally, keeps there for as long as he likes and publishes when he decides. He then decided that the transfer between runs goes through the remote anyway, that the work between runs lives there, and that the GitHub node is extended: a second repository node only confuses. Nothing local is built (section 9.4).

### 3.2 What the job does today (ADR-116 and `agents/external/`)

- Every run is a throw-away container job of the runner (`kind: agent`) with an anonymous volume at `/workspace` that goes with the container. The job's program is a constant (`job_script.py`); the adapter (`claude_code.py`, `opencode.py`) builds its order.
- It clones the base branch **shallow and single-branch** (`--depth 1 --single-branch --branch BASE`), makes a **new branch** named by the engine (`external_runner.py`: `openartifact/run-<first 8 of the execution id>-<first 6 of the node id>`), starts the CLI, commits, and pushes `HEAD:refs/heads/<branch>` with a plain `git push`. `check_order` and the adapter refuse a branch equal to the base. Stated guarantee: "The base branch is never changed" (`docs/handbook/agents-external.md`).
- The git token is in the environment of the clone and push processes only (`GIT_ASKPASS`), never in the CLI's; before the push `.git/config` is checked against a positive list, hooks are off, the push goes to the fixed address (ADR-116 §3). The token goes only to the host of its credential (`token_host.py`).
- The step's data: `git` = `branch`, `base`, `commit`, `pushed`, `changed_files`, `reason` (`external_runner.py` `_data`). The time limit of a run is 900 s by default, 3600 s at most in the node, 1800 s at most in the runner (`OPENARTIFACT_RUNNER_AGENT_TIMEOUT_MAX_SECONDS`); each git command of the job has 600 s (`run_git`).
- The protocol carries a `workspace_key` "for later, per-card volumes" (ADR-116 §2 point 4); the engine does not pass it and the runner does not use it.
- A GitHub MCP node reads code from a throw-away **archive** of the repository inside the application (ADR-166, `github_copy.py`): not a git clone, no history, read only. It is not a base for this concept.

### 3.3 What a value can do today

- `repo`, `base` and the prompts of an external agent resolve `${input.NAME}` and `${card.NAME}`; the card is re-read before every node (ADR-064 addendum). The Artifact node can write a card field of this card or of another (ADR-111), read the parent and the children, start another card and wake the parent (ADR-182).
- A nested reference to a step's data works (`${(Fill).data.user.name}`), so `${(Code).data.git.branch}` is readable by a later node.
- **So the owner's assumption holds in part.** The name of a branch can be carried by values. But the run cannot be told which branch to work on: the name is made by the engine, and `base` is only where it starts from. Every round makes a **new** branch; a second round can be based on the first round's branch (set `base` to it), which gives a chain of run branches, not one branch carried along.

### 3.4 What the GitHub node can do with branches

Nothing. It reads `default_branch` (Get repository), takes a `ref` for *Get file* and the file writes, and takes *Head branch* and *Base branch* for *Create pull request*. It cannot list, create, compare, move or delete a branch. This is a decision, not a gap: ADR-104 §2 says "no merge, no closing, no branch deleted; there is no address of a merge or of the git references in the code", and the test `test_no_operation_merges_closes_or_deletes_a_branch` (`tests/test_github_node_writes.py`) fails when a request goes to `/git/refs`, `/branches` or a merge. **The owner's plan to delete a remote branch with the GitHub node therefore needs a decision that reverses this** (decision 3 in section 13), and a test that is replaced knowingly (arc42 8.9).

### 3.5 What carries parallel work

A card starts its children's processing, waits, and is woken by them, at any depth; a child knows only its parent (ADR-182). The runner runs at most `OPENARTIFACT_RUNNER_MAX_PARALLEL` jobs at once (4 by default; each agent job needs 2048 MiB at least, ADR-138); the engine admits executions by the operator's cap (`OPENARTIFACT_MAX_CONCURRENT_RUNS`, 8), the user's limit (ADR-100), the queue (ADR-129) and the weighted quota (Claude Code 1.0, OpenCode 0.9 session points by default, ADR-128). A start above a limit waits; nothing is refused. The engine is one process for each data directory (ADR-094), and its admission state has one owner each (ADR-136).

### 3.6 Where the sketch and the owner's assumptions differ from the code

| Assumption | What the code says |
|---|---|
| "He can already carry the branch name as a value" | Yes for reading and passing it. The agent cannot be told which branch to use: it always makes a new one (3.3). |
| "He would delete a remote branch with the GitHub node" | The node has no operation on branches and is forbidden to have one (3.4). |
| Sketch 2a: "work on a named branch, continued if it exists" | Does not exist: the job refuses a branch equal to the base and always creates. |
| Sketch 2b: "see the target with history" | The job clones one branch, depth 1. A second branch is not fetched. With both at depth 1 `git merge` fails ("refusing to merge unrelated histories") and `git diff T...W` fails ("no merge base"); tried with git 2.43.0 (3.8). |
| Sketch 2c: "deliver by a merge that cannot conflict, by the CLI job" | Possible, but it gives every agent run the right to change a second branch and puts a write that no node of the pipeline gates inside a model run (section 5, option A). |
| Sketch 3: "the application serialises per repository and branch" | Possible in one process (ADR-094). It is a refusal at the start, not a queue, in this record (6.6); the push with an expected value is what really protects. |
| Sketch 4: "persistent worktrees managed by the application" | The `workspace_key` stub shows the idea was meant. It puts a persistent directory between untrusted jobs (option C). |
| "Notice that a step is finished" | Exists: notifications, history, the next node, wake and wait (2.8). |
| "Each step is the user's own action, started by him" | Exists: *Start processing* on the card with a chosen pipeline, stage and action; the choice is kept for the next start (handbook `pipelines-starting`). |
| "A branch kept by the application and published when he decides" | Does not exist: every job clones from an https remote and pushes to it, and nothing of git is kept between jobs. Analysed and not built (9.4). |

### 3.7 The security frame in force

ADR-113 and arc42 8.5: no job runs on the host; the application never reaches Docker except through the runner; secrets only on stdin and in the process that needs them, masked in output (ADR-102). ADR-116 §4: of four properties two are **not** reached by default (the Docker host is reachable from a job; the job's outgoing traffic is open), so external agents are for trusted repositories; the egress profile (addendum 4) closes both when the operator switches it on. A compromised CLI can read the model key and the repository and can send them out when the network is open; it cannot push, because the token is never in its environment.

### 3.8 Experiments (git 2.43.0, local bare repository, nothing of the repository touched)

- A branch made in a depth-1 clone and pushed to a new name works; a depth-1 clone can push a fast-forward onto an existing branch.
- The later job that clones the working branch at depth 1 and fetches the target at depth 1 cannot merge or compare: `fatal: refusing to merge unrelated histories` and `fatal: ... no merge base`. Full history on both sides merges and shows the conflict as expected. (A later merge in the same clone as the first work succeeds only because the merge base happens to be the shallow boundary.)
- `git push --force-with-lease=refs/heads/B:<sha>` is a compare-and-swap: with the right `<sha>` it pushes; with another value, or when the branch was deleted, it is rejected ("stale info"). With an empty expected value it creates and is rejected when the branch exists. Because the lease also lets a rewrite through, the job must check before it that the pushed commit descends from the commit the run started from.
- A push of a commit that does not descend from the remote tip is rejected as `non-fast-forward`.
- A push to `work/k2/sub` while `work/k2` exists is rejected by the server: `HEAD -> work/k2/sub (failed to update ref)`.
- **A local branch through a bundle (tried for 9.4, not built):** a bare store cloned from a source; a branch made in it with `git update-ref refs/heads/B <sha> ""` (an empty old value: create only); a working copy made from it with `git clone --no-hardlinks --branch B` and its remote removed; a commit made there while the working copy's own configuration held a hooks path and an alias; `git bundle create out.bundle refs/heads/B ^<start>` (369 bytes for one commit). In the store: `git bundle verify`, `git -c transfer.fsckObjects=true fetch --no-tags out.bundle refs/heads/B:refs/quarantine/x`, `git merge-base --is-ancestor <start> refs/quarantine/x`, `git update-ref refs/heads/B <new> <start>`. It worked, and the configuration written into the working copy was never read, because these commands run in the store.
- `git update-ref` with an old value is a compare-and-swap in the store: a stale old value is refused ("is at X but expected Y"), an empty old value is refused when the branch exists ("reference already exists"), and the reflog of the branch shows both moves. A bundle of a rewritten history arrives in the quarantine reference without complaint from git; **only the descendant check refuses it**. A bundle that holds several references delivers only the one named in the refspec. Corrupted bytes in a bundle are refused by the fetch (an inflate error or a SHA mismatch, nothing created); a bundle whose prerequisite commit the store lacks is refused by `git bundle verify`. A fetch of a bundle whose objects the store already has succeeds without reading the pack, so a test of corruption needs a fresh store.
- Not tried: real GitHub (rights of a fine-grained token, branch protection, the behaviour of refs outside `refs/heads`); an own git server; the runner running a store job.

## 4. Decision drivers

- The owner's wishes (3.1) and the principles of the house: generic, modular, minimally invasive; reuse an existing node or setting where it is intuitive; the user handles values, not storage forms; one user; jobs never on the host; no secret in a prompt, a log or a result.
- **Never lose work, never overwrite silently**, whatever the order in which parallel work ends.
- **What is tested is what becomes the target.**
- **An agent run is the least trusted part**: what it may change must be as small as today. A write of the real world is a decision of the pipeline, gated like the other writes.
- Small increments, each useful alone, each testable against a git server of the test (`tests/external_support.py` `GitServer`, a real smart-HTTP server).
- The remote is the truth; nothing the application keeps may disagree with it for long.
- **Each step is an action the user can start himself.** What one step leaves for the next is exactly what a run pushed; no state is kept between runs.

## 5. Considered options

### Option A: the sketch (the job learns three things; delivery is a push in the job)

The run gets a named working branch, sees its target with history, and *brings branches together through the CLI*: first the target into the working branch (conflicts resolved there), then "deliver" as a push of the target in the same job; the application serialises per repository and branch; a local origin as a bare repository on a volume that jobs mount, or persistent worktrees.

*Where it is right:* no levels, conflicts only on the child's side, the target never half-merged, refused non-fast-forward as a backstop. The core of the recommendation is this.
*Where it is weak:*
1. Delivery inside the agent run makes **every agent run able to change a second branch** and widens the guarantee of ADR-116 for all users of the node, also those who never merge. A write of the real world inside a model run is not gated by anything the user's pipeline can see. Whether the tests passed is a sentence in the agent's text; the job cannot decide it, so the job would deliver on the CLI's exit status (`is_error` is the CLI's own verdict, not the truth of the tests).
2. It cannot delete branches, compare them or create one without a model run, so the owner's clean-up still needs another way.
3. "Serialise per branch" is stronger than it can be: it holds inside one process, not across a restart or a human push. The expected-value push has to carry the weight anyway.
4. A local origin as a **mounted directory** gives a compromised CLI write access to every ref and every object of the store (section 9); "persistent worktrees" give it a directory that outlives the job and is entered by the next one (option C).

### Option B (recommended): the sketch with delivery moved out of the agent run

Everything of option A that is right, with these differences: the agent run changes only its own working branch; delivery, creation, comparison and deletion of branches are operations of the GitHub node (resource *Branch*) behind a switch, fast-forward only, never on the default branch or a protected name; the application refuses a second run on a branch that is in use and relies on the expected-value push; no registry. A local origin is not built (option G, section 9.4).

*Cost:* the GitHub node must change a decision (ADR-104); a user wires one more node, or starts one more action, for delivery; delivery is GitHub only (and GitHub Enterprise by the node's server setting).

### Option C: persistent working copies managed by the application

One directory or volume for each branch (or card), kept between steps, shared by git worktrees of one store (`git worktree add`); the CLI continues in the same working copy, with its dependencies, caches and uncommitted state. This is what Claude Code does on one machine for one person (section 11).

- *For it:* fast (no clone; builds and caches stay), natural for a local origin, the working copy can hold uncommitted files between rounds.
- *Against it:* a **persistent directory shared between untrusted jobs**. What one job writes into it (`.git/config`, hooks, a filter or merge driver, a symlink, a changed `.gitattributes`) is read by the next job and by whatever git the application runs there: a job that the CLI controls would plant what runs later with more rights (the checks of ADR-116 §3 are made for a clone that is new every time). Cleanup needs an owner, a lock and a sweep (Claude Code needs all three on one machine); the working copy is state that differs from the remote and makes a run depend on what earlier runs left; a crash leaves `index.lock`; disk is unbounded; a registry becomes necessary. Git itself refuses one branch in two worktrees, so the concurrency rule has to be built anyway.
- *Verdict:* not now. If speed ever needs a cache, a read-only cache of objects is safer than a working copy (section 9, increment 9).

### Option D: a chain of run branches joined by pull requests (what the product can almost do today)

Every round makes a new branch whose base is the previous round's branch (`base` from a card field); the user joins branches with pull requests (GitHub node) and a person merges them on GitHub.

- *For it:* needs no code beyond a convention, already safe, perfectly visible on GitHub.
- *Against it:* it is not "the same branch carried along"; the number of branches grows with every round; no merge through the CLI, so conflicts are solved by the person on GitHub; parallel packages cannot be joined without a person; no local option (pull requests need a host). It remains the way to hand the **last** step to a person.

### Option E: the provider merges (GitHub's merge API)

*Merge a branch* (`POST /repos/{owner}/{repo}/merges`) merges `head` into `base` on the server, answers 201, 204 (nothing to merge) or **409 on a conflict**, and never leaves a half merge.

- *For it:* no clone, no job, atomic.
- *Against it:* a conflict ends in a 409 and a person; the CLI cannot resolve it, which is the owner's reason for the CLI merge. The target receives a merge commit that nobody tested. It is GitHub only. It stays a possible later operation (*Merge branch*), not the way.

### Option F: a separate node *Git* for the branch operations (the second reading's recommendation, rejected by the owner)

A new provider-neutral node with the resource Branch (Get, List, Compare, Create, Move forward, Delete) and a setting *Where* (local or on the remote), so that a local branch and a remote branch are handled by one node.

- *For it:* the GitHub node and ADR-104 stay as they are; one place for a local and a remote branch; another host than GitHub would fit in without a rename.
- *Against it, and the owner's reason:* **a second node that talks about repositories, next to the GitHub node, only confuses the user** about which node does what. Without a local branch (option G) its only backend is GitHub's own interface, so it would repeat the credential, the address handling and the switch of the GitHub node for the one host in use.
- *Verdict:* rejected by the owner in the third reading. Its operations and results are those of 2.4, so a later move of them into such a node would not change what a pipeline maps.

### Option G: a local store kept by the application (the second reading's other proposal, not built)

A bare repository for each repository address that no agent job sees, a run in three jobs (prepare, agent, collect of one checked bundle), and two explicit steps *Publish* and *Take*. *For it:* work that never reaches a remote, and the user decides when it does. *Against it:* about 3,000 lines with tests, more than the whole remote path; a new job kind and volume; an unpublished branch that exists once; and the owner's decision that the transfer between runs goes through the remote. Section 9.4 keeps the design and what it would take.

### Merge or rebase (sub-decision of B)

- **Merge** (chosen). Nothing is rewritten; a branch that other branches are based on stays valid; the conflict is resolved once; no force.
- **Rebase** replays every commit of the working branch onto the target, so the same conflict can come back for each commit and the agent solves it several times; "ours" and "theirs" are swapped, which confuses an agent that was told what to keep; and the result has to be pushed **forced**. The git documentation says it plainly: rewriting a branch that others have based work on forces everyone downstream to fix their history, "a ripple effect". In a tree every branch has children that are based on it. Rejected.
- *Cost of the choice:* merge commits in the branches in between. The last pull request may be squashed by the person who merges it.

### Summary

| | A sketch | **B recommended** | C worktrees | D chain | E provider merge |
|---|---|---|---|---|---|
| Same branch carried | yes | yes | yes | no | n/a |
| Merge through the CLI | yes | yes | yes | no | no |
| The agent run changes only its own branch | no | **yes** | no | yes | yes |
| Delivery gated by the pipeline | no | **yes** | no | by a person | yes |
| Works without a host | with a store | no (9.3, 9.4) | yes | no | no |
| New persistent state | a lock | a lock (memory) | directories, registry | none | none |
| Effort | M | M, in small steps | L | S | S |

## 6. Decision

### 6.1 The one idea

There are **working branches** and the **target** each came from. A run works on one branch and may see, and bring in, one target. Delivery is a separate, explicit step. Depth, order and fan-out are what the user builds from nodes and cards that exist.

### 6.2 The Agent node (increments 1, 2, 3)

The settings of 2.3. The engine (`engine/external_runner.py`) resolves them like `repo` and `base`, validates the names (the existing check of the job), and puts them into the `GitTarget` of the task (`agents/external/adapter.py`) and into the order of the job. `engine/needed_fields.py` gets a row for `branch` and `target` (optional: an empty field means "no value", so the first action of a card with no branch yet makes the legacy name and says so). A reference that resolves to an empty text counts as not set for `branch` and `target` and is refused with the name of the field when *If the branch does not exist* is *Fail*.

### 6.3 The flow of the job (the constant program, `job_script.py`)

Each step prints its `OA-STEP` line as today. New steps and rules are marked.

1. `check_order`: names valid; **the branch is not the base branch**; the order's own list of protected names.
2. **New:** `git ls-remote --symref URL HEAD refs/heads/BRANCH refs/heads/TARGET` (token in this process only, like the clone): the default branch of the remote, the tips of the working branch and the target. The branch equal to the default branch is refused here. This step is where "the branch is there" and "the target is there" are decided; a missing target is a failure before anything is cloned.
3. **Clone.** If the working branch exists: clone it single-branch (`started_from` is its tip). If it does not and the setting says *create*: clone the base branch and make the branch as today (`created`, `started_from` is the base's tip). If it does not and the setting says *fail*: stop with `EXIT_CLONE` and say so. **History:** depth 1 as today; with a *Target* the clone and the fetch of the target are **full history** (3.8: without it neither the difference nor the merge can be made). The 600 s of each git command remain the limit; a very large repository is the case of increment 9.
4. **New:** with a target, `git fetch -- URL refs/heads/TARGET:refs/remotes/origin/TARGET` by the explicit address (as the push does), with the token in this process only. The agent can then read `origin/TARGET` offline.
5. **New:** with *Bring in the target first*: `git merge --no-edit origin/TARGET` in the job, before the CLI, in a clean configuration (no config of the repository is read yet beyond the clone's own). Outcome `up_to_date`, `merged` (clean, committed by git) or `conflicts` (the working tree is left in the merge state, the files are listed).
6. The CLI runs (unless the later setting `only_on_conflict` skips it when the outcome is not `conflicts`). **No instruction is added to the prompt by the application** (decision 8): the user's prompt says what to do with a merge in progress; `git status` tells the agent where it is.
7. **After the CLI no git command runs before the configuration check** (`config_problem`, as today before the push). New rule, because there are now more git commands after the CLI.
8. **New:** if a merge is still in progress: no unmerged paths (`git diff --name-only --diff-filter=U` empty) and no conflict marker left in a file that was in conflict; otherwise nothing is committed or pushed and the job ends with its own status (`EXIT_MERGE`) and `git.conflicts`. If the agent aborted the merge, the working branch does not contain the target; the result says `target_contained = false`.
9. Commit what is left (as today, `--no-verify`, hooks off), then **push**: `git push --force-with-lease=refs/heads/BRANCH:<started_from> -- URL HEAD:refs/heads/BRANCH` (an empty expected value when the run created the branch). **Before it, `git merge-base --is-ancestor <started_from> HEAD` must hold**: if the agent rewrote the branch (reset, rebase, amend of earlier commits), nothing is pushed and the result says why. With that check the lease is a pure compare-and-swap of a fast-forward; the script never passes `--force` or a `+`.
10. `OA-GIT` carries the result of 6.8; `OA-LAST` is unchanged.

### 6.4 Deliver and clean up: the GitHub node, resource Branch (increments 4 and 5)

2.4. *Update branch* sends `PATCH /repos/{o}/{r}/git/refs/heads/{branch}` with `{"sha": ..., "force": false}`; GitHub's documentation says that leaving `force` out or false "will make sure you're not overwriting work", that is, only a fast-forward is accepted. *Create branch* is `POST .../git/refs`, *Delete branch* is `DELETE .../git/refs/heads/{branch}` (GitHub answers 422 for the default branch). *Compare* is `GET .../compare/{base}...{head}`. Every value that becomes part of an address is checked and encoded after the references are resolved, like the other operations (`engine/github_runner.py`). A dry run runs the reads and skips the writes, and says what it would have sent (ADR-104, ADR-087).

The switch is named *Allow branches* (key `allow_branches`) and stands in `WRITE_SWITCHES` with the others. The test of ADR-104 that no request goes to `/git/` is replaced by two tests that say what holds now: every request to `/git/refs` needs the switch, and none carries `force: true`, none touches the default branch or a name of the operator's list of protected names. A *Commit* that is a branch name is resolved to its sha by one read first.

**The rule "update, then fast-forward"** is a convention of the pipeline, not a mechanism: the Agent node brings the target in and tests; the GitHub node delivers the `git.head` that was tested; if the target moved the delivery is refused and the loop goes back. A recipe in the handbook builds it (increment 6).

### 6.5 Why delivery is not in the agent run

The agent run and the delivery have different trust: the first is a model with a shell, the second moves a branch other work depends on. Keeping them in two nodes keeps the sentence "an agent run changes only its own working branch" true for every user of the node, lets a pipeline put any gate before the delivery (an If on tests, an *Ask yes or no*, a person), and lets the owner delete and compare branches without a model call.

### 6.6 Concurrency inside the application

- **A holder of a branch.** One small owner module (`agents/external/branch_holder.py`, in the manner of ADR-136), in memory only: a map from (repository address, branch) to the execution that holds it. A run that **pushes** takes the branch before it starts the job and gives it back in a `finally`; a run that does not push (a review) takes nothing. A second run that wants the branch is **refused at once** (error kind `refused`, "the branch `work/41` is being worked on by execution #812 since 4 min"), it does not wait.
- **Why refuse and not wait.** A waiting run would hold an execution place and a weighted share (ADR-128) while it waits, or a new waiting state would be needed. Two runs on one branch are, in the flows of this record, a mistake of the pipeline or a double click, and the message tells which. Waiting can be added later without changing anything else (decision 5).
- **The memory is enough.** The engine is one process (ADR-094), a restart ends every run ("Interrupted by restart") and the runner removes the containers, so nothing of the map has to survive. Whatever the map does not see (a person pushing, another instance, a lost map) meets the expected-value push.
- **The target needs no holder.** Delivery changes the target by a compare-and-swap at the remote; two deliveries at once are decided there, one wins and the other is refused and repeats its merge.

### 6.7 What the application knows and keeps

Nothing new in the database. Names are validated and protected names refused (6.3); the holder is in memory; every run's git result is in its step (kept under the retention rules of history); the values live in card fields and in `data`. What "branch and worktree managed by the application" needs at the least is: **valid names, refused protected names, no two runs on one branch, a report of what each run did**. A table of branches would copy what the remote says and would be wrong after the first branch deleted by hand or pushed from a laptop, so it is not built (decision 6). A read-only list **derived** from the steps of a card (which branches its runs made, continued or merged, and whether the last known tip is still on the remote) is increment 8; it can offer *Delete branch* from the list.

### 6.8 The git part of a step's data

`data.git` gets these keys beside today's `branch`, `base`, `commit`, `pushed`, `changed_files`, `reason`: `created` (the run made the branch), `started_from` (the sha it started from), `head` (the tip of the working branch when the run ended, also when nothing was pushed), `target`, `target_head` (the sha of the target when it was fetched), `target_contained` (the working branch contains `target_head`: delivery would be a fast-forward at that moment), `merged` (`not_asked`, `up_to_date`, `merged`, `conflicts_resolved`, `conflicts_left`, `aborted`), `conflicts` (paths, at most 50, cut like `changed_files`), `behind` and `ahead` (counts against the target). All are short values; none is a secret. No new error kind: a refusal of the holder or of a protected name is `refused`, an unresolved merge is `script_failed` with `git.reason`.

### 6.9 Tree and parallelism with the cards that exist

The tree is the card hierarchy (ADR-182). The parent writes `target` into the card of each child when it makes it (the parent knows its own `branch`); each card works on its `branch`, brings in and delivers to its `target`, wakes its parent. The runner limit, the executions limit and the weighted quota decide how many agents run at once; the waiting is the queue of ADR-129. Planning cards with the internal agent need no repository.

### 6.10 What does not change

The runner, the job kinds, the image, the volumes, the network rules, the installer, the adapters' command lines, the answer of the CLI as the step's output, `bare` mode, the token rules (`token_host.py`), the masking, the quota, the queue, the card and the board. A run without *Branch* is today's run to the letter.

## 7. What holds, by which mechanism, and what does not

### 7.1 Guarantees

| # | Guarantee | Mechanism | Holds against |
|---|---|---|---|
| G1 | No push of an agent run overwrites anything | expected-value push plus a descendant check in the job; no `--force`, no `+` in the constant program; the CLI has no token | another run, a person, a lost application state, a CLI that rewrites history |
| G2 | An agent run changes only its own working branch | the job pushes one ref, `HEAD:refs/heads/<branch>`; the default branch, the base branch and the operator's protected names are refused | a card field that names the wrong branch (it can name only an unprotected one, and only add to it) |
| G3 | Two runs of this application never write the same branch at once | the holder (6.6) | double starts, a card started twice, two cards with one value |
| G4 | The target is never left half-merged | delivery is one fast-forward of one ref at the remote; merging happens only in the working branch | every failure of a run, of the CLI, of the job, of the network |
| G5 | Delivery never drops the work of a sibling | a fast-forward needs the working branch to contain the target's current tip, and that tip contains what earlier deliveries put there | siblings that finish in any order |
| G6 | The tested state is the delivered state | the tests run after the merge on the working branch; if the target moved, the fast-forward is refused | the window between test and delivery |
| G7 | Everything leads back | each card delivers to its target; the integration branch is only moved by deliveries | a plan that delivers every card; a card that does not deliver leaves its branch behind, visibly (its step says so, the parent waits) |
| G8 | A branch deleted or created behind the run's back is noticed | the expected value is empty or the start sha; a missing or different ref rejects the push | a person with a laptop |

### 7.2 What is not guaranteed, and where it surfaces

| What | Why | Where it shows |
|---|---|---|
| Two branches change the same lines without a conflict being avoided | git conflicts by nature | at the **second** delivery, in its *Merge back* step, as `conflicts`; resolved there by the agent or the step fails with the file names |
| A conflict resolved wrongly | the agent is a model | in the tests that the prompt asks for; and in the review of the last pull request, which stays a person's step |
| Tests that pass on each piece and fail together | a logical conflict is no textual conflict | in the *Merge back* tests of the second and later deliveries and in the parent's own review after all children are in |
| "Tests passed" as a fact | the CLI's verdict is a line of its text; `is_error` is not the tests | the gate is the user's If node on a line he asked for; the step cannot prove it. A later result convention is possible (section 14) |
| Two instances on one repository, a person pushing at the same moment | not seen by the holder | the expected-value push refuses; no loss, one step fails with `git.reason` |
| Livelock of many siblings finishing together | optimistic delivery: each loser repeats its merge | clean repeats are free with *only on conflicts*; for many packages a merge queue would be needed (section 11), not built |

## 8. Failure and leftovers

| Case | What happens | What is left behind and what the user sees |
|---|---|---|
| The agent cannot resolve a conflict, or ends without a verdict, or the time limit hits | nothing is committed or pushed in the merge state (6.3, step 8); the working branch and the target are as they were | no remote change; the step fails (`script_failed`, `timeout`), `git.conflicts` lists the files, `git.merged = conflicts_left`; the tokens spent are lost. Starting the action again continues from the remote state. |
| Tests fail after the merge | the job cannot know (7.2); the working branch **is pushed** with the merge (it is the user's work branch), the target is not touched because the delivery is gated by the user's If | the step passes with the agent's text saying so; the If sends the run elsewhere; `git.head` is the state that failed |
| The agent rewrote the branch (rebase, reset, amend of older commits) | the push is refused by the descendant check | `git.reason`: "the history of the branch was rewritten; nothing was pushed"; the work is lost with the job (the user's prompt should forbid it) |
| The run is interrupted during the push (restart, kill, network) | a push updates a ref after the whole pack arrived, so the branch is the old state or the new one, never in between | the step ends "Interrupted by restart" or `script_failed`. If the push had been completed the branch is ahead and the next run continues from it; if not, the work of that run is gone and the run is repeated. The remote is the truth. |
| The target moved before delivery | *Update branch* answers `refused` ("not a fast-forward") | nothing changed; the loop merges again (G6). |
| The working branch was deleted by hand | a run with *create* makes it again from the base branch (the work of the earlier rounds is gone and `created = true` says so); a run with *fail* stops with "the branch does not exist"; a push to a branch deleted during the run is refused (G8) | later rounds should use *fail*; the first round *create* |
| The branch exists with other work (another person's branch) | *create* applies only when the branch is missing, so the run **continues** that branch; a name collision is therefore continuing someone's work, which G2 limits to adding commits | the step says `created = false`; a later round with *fail* at least cannot make a branch by a typing mistake |
| A name in front of another (`work/50`, `work/50/part`) | the remote refuses to make the ref | the step fails with git's reason in `git.reason`; the advice in 2.7 avoids it |
| A card is deleted or archived while its branch lives | nothing: the application does not own the remote | the branch stays; the number in its name tells whose it was; *List branches* and *Delete branch* clean it. The derived list of increment 8 disappears with the card's history. |
| A child finishes after its parent card was deleted | the wake finds nothing, which is no error (ADR-182); the delivery still reaches the branch value it was given | the target branch has the work; nobody continues; *Delete branch* by hand |
| Abandoned working branches pile up | no automatic clean-up: a branch is the user's work | a prefix and the card number make them findable; *List branches* and a loop can delete the merged ones (decision 14) |
| Protected branch on the remote | the push or the delivery is refused by the host | `git.reason` or the node's reason carries the host's text, masked for secrets |

## 9. The remote, and what "local" is

### 9.1 What is common

The job speaks one language to its origin: *an address, a branch name, a token or none*. Everything of section 6.3 depends on nothing else. What is host specific is only **delivery, comparison, creation and deletion of branches without a clone** (section 6.4), which is the GitHub API.

### 9.2 The remote is where the work lives between runs

The rule of 2.1 holds: a run leaves only what it pushes. The remote needs: the repository address (https), a credential of the type GitHub access token with write access to that repository (a fine-grained token on one repository; ADR-116 §3: a token limits repository and rights, not branches, so the protection of branches is the job's constants and the host's rules), the runner and the network rules of ADR-116. Everything of sections 2 and 6 applies to any https git host for the agent run; the *Branch* operations apply to GitHub, and to a GitHub Enterprise server through the server setting that the node already has. Branch protection of the host is respected because every push is an ordinary push of a token.

### 9.3 Keeping work private for a long time, with what exists today

The owner asked for work that stays away from the shared state for as long as he likes. This record builds nothing for it; the table says what already works and what does not. **Not tried against a real host in this record.**

| Way | What it is | What works today | What does not work |
|---|---|---|---|
| **His own branch names on the remote** | A branch such as `wip/export-csv` that he never merges, never opens a pull request for and never delivers to; the default branch is untouched | Increments 1 and 2: he names it, continues it, leaves it for as long as he likes | It is private only in the sense "not in the default branch and in no pull request". Everyone with read access to the repository sees the branch. |
| **A private repository on the host** | A repository that only he can read; a fine-grained token on that repository only | Everything of this record, with no new setting: the repository is a value of the node, the credential is the one of the node | The cost of one more repository on the host; the token must be made for it |
| **A git server of his own over https** (Gitea, GitLab, a plain git http server on his machine or network) | The address is an https address of his server | The job clones and pushes to any https address of the form `https://HOST[:PORT]/PATH` (no user name in it, `job_script.py` `GIT_URL`). The token goes only to the host that the credential's server field names (`token_host.py`), so he needs a credential of the type GitHub access token whose server address names his server's host, and the server must accept that token as an https password. The operator lets the agent network reach `HOST:PORT` (the egress profile of ADR-116 addendum 4). The Agent node then works on it as on GitHub, including *Branch*, *Target* and *Bring in*. | An address that starts with `http://`, `ssh://` or `git://`, or a path on the disk, is refused. **The Branch resource and the pull requests of the GitHub node speak GitHub's interface and do not work against such a server:** delivery, comparison and deletion of branches there are the server's own page or a git push from his own machine. |
| **A branch that never leaves this machine** | A local branch kept by the application | **Not possible.** Every job clones from an https remote and pushes to it, and nothing of git is kept between jobs. | See 9.4 for what it would take. |

### 9.4 A local store: considered, not built, what it would take later

The second reading of this record worked out a local branch kept by the application. The owner decided that the work between runs lives on the remote, so it is **not built**. The reasoning is kept here so that it is not lost.

- **The form that holds to the security reasoning ("nothing persistent shared between untrusted jobs, no credential in a job that does not need it") is a store that no agent job ever sees.** One bare repository for each repository address, in a named volume that only trusted, constant `store` jobs mount (a new runner job kind patterned on the installer: a constant program, an order of fixed operations that the runner validates, the volume read-only wherever the operation does not write, no network and no token except for the two steps that talk to the remote). A local agent step is three jobs: *prepare* (a private working copy for the run in an exchange volume, no network, no token), the *agent job* (the constant program in a mode with no clone, no token, no push; it writes one bundle) and *collect* (the bundle is read as hostile input: regular file, size, `git bundle verify`, `fsckObjects`, only the named reference, descendant check, then `git update-ref` with the old value). Two explicit steps would cross between the places: *Publish* (store to remote, create-only or fast-forward) and *Take* (remote to store, forward only). These are the only steps with a token.
- **What was tried (3.8):** the bundle path works with git 2.43.0; a corrupt bundle, a rewritten history, a stale expected value and a bundle with several references are all refused or limited as the design needs; the configuration that the CLI writes into a working copy is never read, because the commands run in the store.
- **What it needs at the least:** one bare repository per address (a key from the normalised address, a full-history clone made by the first *Take*); one owner module in the engine with a lock for each repository (ADR-136, ADR-094); an operator limit for the size of the volume and of one bundle; clean-up (the reflog and `gc.pruneExpire` of 30 days, a refusal to delete an unpublished and unmerged branch); a back-up (`openartifact backup` is the database only, so the volume or a bundle written by a store operation would have to be taken by the operator); a stale-lock rule after a killed job. A restart ends a run in progress ("Interrupted by restart") and leaves the store consistent, because a reference moves atomically; a rebuild of the images keeps the named volume; `docker compose down -v` deletes every unpublished branch.
- **What it costs:** a job kind, a volume, an exchange between three jobs, a mode of the job script, a place for the branch operations: about **3,000 lines with tests, more than the whole remote path** of section 12 (about 2,000), three container starts for each agent step, and **an unpublished local branch that exists once, on this machine**.
- **The open question that the owner's third reading leaves:** where the branch operations of a local branch would live. The GitHub node cannot reach a store, and the owner rejected a second repository node (option F). A store would therefore need a local backend inside the GitHub node, which makes a node called GitHub reach a local repository, or the owner would have to take the second node back.
- **Forms weighed and rejected:** the store mounted read-write into the agent job (a compromised CLI rewrites or deletes every branch of every repository, and the store may be the only copy); the store mounted read-only (it can read every stored repository and the result still needs a way out); a persistent working volume for each branch (option C); the working copy in and the bundle out through the job protocol (a request is at most 32 MiB and an output at most 64 MiB by default, `MAX_REQUEST_BYTES` and `output_max_bytes`, which do not hold the history of a real repository); a git server of the application next to the runner (a new service, a network between it and the jobs, the token in the service).

### 9.5 Order

The remote increments of section 12, in the order given there. The use of a private repository or a server of his own (9.3) is written as a handbook page once it has been tried with a real server; nothing is built for it.

The speed of cloning (section 11 and increment 9) is orthogonal: a cache of objects, kept by the application and used read-only by jobs (`git clone --reference` with `--dissociate`, or a blobless clone whose merge runs in the job where the token is), is measured first and built only when a real repository is too slow.

## 10. The security frame

### 10.1 What a job needs that it lacks today

| Need | Why | What it changes |
|---|---|---|
| **A second branch** (the target) | difference and merge | the job fetches one more ref from the same address with the same token rules; the token goes to the same host only (`token_host.py`) |
| **History** (full, with a target) | `merge-base`, `diff T...W` (3.8) | a larger clone, a longer step; the 600 s of a git command and the run's time limit apply; depth 1 stays for a run without a target |
| **A push to an existing ref** | continuing | by expected value and descendant check; one ref, never a pattern, never force |
| **`git merge` in the job** | bring in | runs before the CLI, with the clone's own configuration, no token (the fetch before it has it); the agent reads only the result |
| **Time and turns** for a merge | a merge with conflicts takes more than a small task | the node's own `max_turns` and *Time limit* (they exist); OpenCode has no turn limit, the time limit ends it; the runner's ceiling (1800 s) stays the hard limit |
| **Credentials** | read and write of the working branch | the credential of the node (`git_secret`), unchanged. The GitHub node's *Branch* writes need a token with contents write; no new credential type |

### 10.2 Which guarantees of ADR-116 change, and how they stay safe by default

| Guarantee of ADR-116 | After this record |
|---|---|
| "The base branch is never changed" | **Restated, not lifted:** an agent run changes only its own working branch; it never pushes to the base branch, to the default branch of the remote or to a name the operator protects. The target is read only for the run. With no *Branch* set, nothing differs from today. |
| "A new branch for each run, no merge" | Replaced for runs that set *Branch*: they may continue a branch. A merge happens **inside the working branch** only. The advance of any other branch is the GitHub node's, behind its switch. |
| The token only in the processes of clone, fetch and push | The same, plus the fetch of the target and `ls-remote`. A merge and every command after the CLI run without it. |
| `.git/config` positive list and no hooks before a push | Moved to "before any git command after the CLI" (6.3 step 7). `git merge` runs before the CLI, so a merge driver or a filter from a configuration the agent wrote is never run. |
| The job is a throw-away container with a volume of its own | Unchanged. No volume is shared. |
| Model key only in the CLI process; no secret in prompt, log or result | Unchanged. Branch names, commit ids and paths are values, not secrets. |

What this record adds to the risk: **a card field decides which existing branch gets an agent's commits**. The damage is bounded: the commits are added (G1), a change can be reverted, the branch cannot be the default branch, and whoever can edit a card can already create any branch of that repository with the same token. The operator's list of protected names (`OPENARTIFACT_EXTERNAL_AGENTS_PROTECTED_BRANCHES`, a comma list, default empty; the default branch is always protected) is the layer that a pipeline editor cannot lift. The *Branch* operations of the GitHub node read the same list and never move or delete a name on it. Nothing in this record changes the scope of ADR-116 §5: trusted repositories only, until the egress profile or a model proxy is in place. **Nothing here lets any node change the default branch**: the last step of a tree is a pull request and a person.

## 11. Best practice and sources

Searched on 2026-12-13; what each source says, and what this record takes from it or leaves.

- **Claude Code, "Run parallel sessions with worktrees"**, https://code.claude.com/docs/en/worktrees. One git worktree for each session, a new branch for each, a shared `.git` directory, cleanup after a session, a lock on each worktree so that a sweep does not remove one in use, and a note that worktrees isolate file edits. *Taken:* one branch has one place at a time; cleanup needs an owner. *Left:* the worktree itself; it is a design for one person on one machine, and the jobs here are containers with a volume that goes away (option C).
- **git-worktree**, https://git-scm.com/docs/git-worktree. Refuses to check out one branch in two worktrees; refs are shared by all worktrees. *Taken:* "one branch, one place" as the rule of the holder.
- **GitHub, "Managing a merge queue"**, https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue. Each pull request is tested together with the latest base and the pull requests ahead of it; a failing one is removed and the queue rebuilt. *Taken:* the tested state must be the delivered state (G6). *Left:* the queue and its temporary branches; four to a few packages do not need a serialising service, and the cost is a repeat of a merge, which is free when clean.
- **GitLab, "Merge trains"**, https://docs.gitlab.com/ci/pipelines/merge_trains/. Fast-forward trains rebase the branch first and move the target by a fast-forward only. *Taken:* "update, then fast-forward". *Left:* the rebase (section 5).
- **git-push**, https://git-scm.com/docs/git-push. A push refuses what is not a fast-forward; `--force-with-lease=<ref>:<expect>` takes a lease on the expected value. *Taken:* the push with an expected value, with the descendant check that makes it a compare-and-swap (3.8).
- **git-rebase**, https://git-scm.com/docs/git-rebase. Rewriting a branch that others have based work on forces them to repair their history, "a ripple effect"; `--update-refs` exists to patch stacked branches afterwards. *Taken:* merge, not rebase; no tool to repair what is never broken.
- **GitHub blog, "Get up to speed with partial clone and shallow clone"**, https://github.blog/open-source/git/get-up-to-speed-with-partial-clone-and-shallow-clone/. A shallow clone suits a job that clones once and throws the clone away; it is discouraged for work that needs history; merging below the shallow boundary costs nearly the whole history; a blobless clone is the usual choice for large repositories. *Taken:* depth 1 for a run without a target, full history with one (3.8 confirms the failure), blobless as a later measured option.
- **git-clone**, https://git-scm.com/docs/git-clone. `--reference` borrows objects through alternates and is "possibly dangerous" when the borrowed repository drops objects; `--dissociate` copies them. *Taken:* a cache of objects, if ever, is read by jobs with `--dissociate` and is kept by the application, not by a job.
- **git-bundle** and **git-update-ref**, https://git-scm.com/docs/git-bundle, https://git-scm.com/docs/git-update-ref (second reading, for 9.4). Named for the commands that carry a branch out of an exchange and move one reference by an old value. **No new search was made, and these two pages were not re-read;** what 9.4 relies on is what was tried with git 2.43.0 (3.8).
- **GitHub REST, git references and branches**, https://docs.github.com/en/rest/git/refs, https://docs.github.com/en/rest/branches/branches, https://docs.github.com/en/rest/commits/commits. *Update a reference* with `force` false "will make sure you're not overwriting work" (a fast-forward only); *Delete a reference* answers 422 for the default branch; *Merge a branch* answers 409 on a conflict; *Compare two commits* gives `status`, `ahead_by`, `behind_by`, `merge_base_commit`, at most 300 files. The rights a fine-grained token needs are not stated on those pages.
- **GitHub Copilot coding agent**, https://docs.github.com/en/copilot/concepts/agents/cloud-agent/about-cloud-agent. A new branch from a base branch the user can choose, a pull request as the result, further changes asked for on the pull request. The sources found disagree on whether a further round continues on the same branch or opens a pull request into it, so nothing is taken from it beyond "the pull request is where a person takes over".

Not imported: merge queues and trains as a service, stacked-branch tools, worktrees, a provider-side merge as the main path. The existing design does not need them.

## 12. Increments

Remote only. Each is useful alone and tested without a model: the job script against the real smart-HTTP `GitServer` of `tests/external_support.py` with a stand-in CLI, the engine against the stand-in runner of `tests/test_external_service.py`, the GitHub node against its fake server. Sizes are estimates, not measurements: S about 150 lines of code with tests, M about 500, L more. No migration is expected: the settings live in the JSON `config` of an agent and a node.

| # | Increment | Touches | Size | Useful alone because |
|---|---|---|---|---|
| 1 | **Name the working branch.** `branch` (create only: the push has an empty expected value and is rejected when the name exists); the default branch refused; `git.created`, `git.head` | `agents/runtimes.py`, `agents/schemas.py` (`AgentConfig`, `OVERRIDABLE`), `graph/nodes/agent.yaml`, `engine/external_runner.py`, `agents/external/adapter.py` (`GitTarget`), `claude_code.py` and `opencode.py` (`_git_order`), `job_script.py` (`check_order`, `push`), `engine/needed_fields.py`, handbook `agents-external` | S | A name he chooses, carried by a card field into a pull request |
| 2 | **Continue on a branch.** `branch_missing`; clone of an existing branch; expected-value push with the descendant check; the holder; `started_from` | `job_script.py` (`clone`, `push`), `agents/external/branch_holder.py` (new owner), `engine/external_runner.py`, tests with the real server | M | **The first usable result for the manual flow:** a named branch that he makes (by the first run), implements on and continues in actions he starts himself. About 650 lines with tests. |
| 3 | **See the target; bring it in.** `target`, `bring_in`; `ls-remote`, full history with a target, fetch of the target, merge before the CLI, the check after, `merged`, `conflicts`, `target_contained`, `behind`, `ahead` | `job_script.py` (new steps, `EXIT_MERGE`), adapters, `external_runner.py`, `needed_fields.py`, handbook; the fake CLI of the tests resolves a conflict | M to L | Review of a difference; merge back with a prompt. Delivery by a pull request (GitHub node, exists) until 4. |
| 4 | **GitHub node: Branch, the writes.** Create, Update (fast-forward only), Delete; `allow_branches`; the default branch and the operator's protected names refused; **ADR-104 amended and its test replaced** | `engine/github_runner.py` (`WRITE_SWITCHES`), `graph/nodes/github.yaml`, `graph/validators.py`, `engine/dry_run.py`, `i18n/locales/de.json`, `tests/test_github_node_writes.py`, `tests/github_support.py`, handbook `node-github-write`; the ADR-104 amendment on acceptance | M | **The manual flow is complete:** he moves the target forward and deletes branches with the node he knows |
| 5 | **GitHub node: Branch, the reads.** Get, List, Compare | `engine/github_runner.py`, `graph/nodes/github.yaml`, handbook `node-github-read` | S | Ahead and behind without a clone |
| 6 | **The recipes.** The manual example and the two automated examples of section 2 as handbook recipes, including the delivery loop with Repeat and If, tested with stand-ins | handbook `recipes-branch-lifecycle`, `tests/test_recipes_*.py` | S | The owner can build it from a page |
| 7 | **Run the agent only on conflicts** (`only_on_conflict`) | `job_script.py`, setting, handbook | S | Repeats of the delivery loop and the merges of unrelated siblings cost nothing |
| 8 | **The branches of a card** (derived, read only, from the steps' `git` data; a *Delete* that uses increment 4) | `tasks/` and the card's rail, one route, one component | M | Leftovers are visible |
| 9 | **Speed of large repositories**, only after a measurement on a real one: blobless clone with the merge in the job, or a read-only object cache with `--dissociate` | `job_script.py`, the runner's volume for the cache, ADR-116 amendment | M to L | Only if cloning is too slow |

The total of 1 to 5 is about 2,000 lines with tests.

**The order, checked against the manual flow (decision 16).** The steps of 2.5 and what each needs:

- *Make the branch, implement, continue* need increments 1 and 2 only: the first run makes the branch. **He does not need *Create branch* before *bring in*.** A target branch that he wants to make by hand (the `integration/export` of the example) he makes on the host's own page until 4.
- *Review of a difference* and *merge back with the CLI* need 3 (the target with its history, the merge before the agent).
- *Move the target forward* and *delete a branch* need 4. Until then delivery is a pull request (existing) merged by a person, and clean-up is the host's page.
- *Get, List, Compare* (5) are not needed by any step of the manual flow: the review and the step's `git` data tell him what he decides on. They come last of the five, not third as in the first version.

So the useful results are: after 2, work on a named branch; after 3, review and merge back; after 4, the whole manual flow. In the first version the reads and the writes (3 and 4) came before bring-in (5). Now bring-in comes first, because the review of a difference and the merge back with the CLI are the core of the flow and need neither reads nor writes; the writes follow, the reads come last. Increments 4 and 5 are independent of 1 to 3 as far as code goes and can run in parallel with them.
## 13. Decisions that are the owner's

Each with the recommendation and the cost of the alternative. **Changed** against the second reading: 1, 11. **Confirmed** by the owner's third reading: 3. **New:** 15, 16. The others are as in the first version.

1. **Scope: remote only; the work between runs lives on the remote; no local store is built.** Settled by the owner (changed; the first version put local later, the second reading first). *Alternative, build the local store later (9.4):* about 3,000 lines with tests, more than the whole remote path, three container starts for each agent step, an unpublished branch that exists once on this machine, a back-up duty, and the open question where its branch operations would live now that a second repository node is rejected.
2. **Delivery is an explicit operation of the GitHub node, not a mode of the agent run.** Recommended (6.5). *Alternative (the sketch):* the agent job delivers; every run of the node may then change a second branch, the delivery cannot be gated by the pipeline or by his own start, and deleting and comparing branches still needs something else.
3. **Reverse ADR-104 for branches:** a *Branch* resource and the switch *Allow branches*; the default branch and the operator's protected names are never moved or deleted; the ADR-104 test is replaced. Recommended, and confirmed by the owner. *Alternative A:* a separate Git node (option F; rejected by the owner: a second repository node only confuses). *Alternative B:* keep the node as it is and use the HTTP node on purpose with a secret (`DELETE .../git/refs/heads/x`): it works today, with no refusal of the default branch, no fast-forward rule and the token in a free-form request.
4. **Merge, never rebase; no force.** Recommended (section 5). *Alternative:* rebase and a lease-forced push give a linear history at the price of rewriting branches with children, repeated conflict solving and the loss of the descendant guarantee.
5. **A second run on a busy branch is refused, not queued.** Recommended. *Alternative:* waiting is friendlier to a double click but needs a waiting state (ADR-136) or holds an execution place and a share of the quota meanwhile.
6. **No registry of branches.** Recommended (6.7); a derived list later. *Alternative:* a table is a copy of the remote that drifts at the first manual change, needs a migration and a clean-up of its rows, and decides nothing the remote does not.
7. **Protected names: the remote's default branch always, plus an operator's list, for agent runs and for the Branch operations alike.** Recommended. *Alternative:* a setting on the node can be edited away by whoever edits the pipeline; that is the layer to avoid for protection.
8. **The application adds no instruction to the prompt** (not even "a merge is in progress"). Recommended; the recipe gives the prompt. *Alternative:* a preamble is convenient and puts text into the model's input that the user did not write ("instructions always come from the prompt").
9. **An unresolved merge or a failed run pushes nothing of the merge.** Recommended (section 8). *Alternative:* push an unfinished attempt to a rescue ref so that tokens are not wasted: more clutter, and whether a host accepts refs outside `refs/heads` was not tried.
10. **Names: a recommended flat scheme with the card number, no enforcement.** Recommended (2.7). *Alternative:* enforcing a scheme takes the name away from the user, who may have branches of his own.
11. **Another host than GitHub: the Branch operations stay GitHub only (and GitHub Enterprise by the node's server setting); there is no second repository node.** Settled by the owner (changed; the first version said "decide when a local origin starts", the second reading made a Git node). *Alternative:* a Git node (option F) or a second backend: one place for more hosts, at the price of the confusion the owner named and of duplicating the GitHub node's credential and switch handling for the one host in use.
12. **History: depth 1 without a target, full with one.** Recommended. *Alternative:* always full slows every coding run; a blobless clone needs the token in the agent's tools for old history, which it never has, so it only suits a merge that runs in the job.
13. **Skip the agent when the merge is clean (`only_on_conflict`), as increment 7.** Recommended. *Alternative:* an always-running merge agent costs tokens on every repeat of the delivery loop.
14. **Clean-up of finished branches is explicit.** Recommended: a *Delete branch* node in the pipeline or from the list of increment 8. *Alternative:* delete automatically after a delivery: a user who wants to look at the branch afterwards loses it; reversible only from the host's reflog.
15. **Keeping work private for a long time: on the remote, by his own branch names, a private repository or a git server of his own over https; written as a handbook page once tried with a real server; nothing is built.** Recommended (9.3). *Alternative:* build a local branch (9.4), which is the only way to keep work that never reaches a remote, at the cost named in decision 1. *Cost of this choice:* a branch on the remote is visible to everyone who can read the repository, and a git server of his own gives up the Branch operations and pull requests of the GitHub node.
16. **The order of 3 to 5: bring-in (3), the Branch writes (4), the Branch reads (5).** Recommended (section 12): the manual flow needs bring-in and the writes, and no step of it needs the reads. *Alternative, the first version's order (reads 3, writes 4, bring-in 5):* the reads are small (S) and can go first for no loss of total effort, but the review of a difference and the merge back with the CLI, which are the core of the flow, then wait two increments longer.

## 14. Consequences and known limits

- **Easier:** one branch carried over any number of rounds, each round an action he starts himself; an agent's work reviewed, repeated and merged with the tools the user already has; the delivery of parallel work that cannot overwrite; branches cleaned from a pipeline; a tree of any depth without a tree in the product.
- **Harder:** a user who builds the whole lifecycle in one pipeline wires a few more nodes (a delivery, an If, a Repeat); the recipe of increment 6 is the answer. Merge commits appear in the branches in between. Full history makes a run with a target slower on a large repository. **Work that is not pushed is lost with the run;** a step that fails before its push loses its work with the job, and work that is not ready must be pushed to a branch of its own to survive.
- **Not decided, not built:** a local store (9.4, with what it would take); a merge queue; a machine-readable verdict of the tests (a convention of a last line in the agent's text is all there is; a later *result marker* of the external runtimes, which today have no answer format, would turn it into data); waiting for a busy branch; a rescue ref; the derived list of branches; speed of very large repositories; Branch operations on another host than GitHub; GitHub Enterprise paths of the Branch operations beyond what the node's server setting already does.
- **Honest limits:** the holder knows one process only; a delivery that is refused costs a merge run; "conflict-free" excludes logical conflicts that the tests do not see; a model resolves conflicts and can resolve them wrongly; a branch on the remote is visible to everyone with read access to the repository, so "private" there means a private repository or a server of his own (9.3); a git server of his own over https was not tried and loses the Branch operations and the pull requests; the scope of ADR-116 §5 (trusted repositories) is unchanged, and the open network of a job means a compromised CLI can read the repository and the model key.
- **Not verified:** the rights a fine-grained token needs for the reference endpoints were not read from GitHub's pages and must be tried with a real token before increment 4 is accepted; the behaviour of real GitHub with a push that has an expected value, with branch protection and with refs of other namespaces was not tried (the local server did what is written in 3.8); an own git server with the token as an https password was not tried; the local store of 9.4 was reasoned and its git steps tried with git 2.43.0, no runner job was run; the sizes of 12 and 9.4 are estimates; the ADR is a proposal and no increment is begun.
