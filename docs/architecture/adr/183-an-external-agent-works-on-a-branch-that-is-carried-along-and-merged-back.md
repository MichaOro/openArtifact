# ADR-183: An external coding agent works on a branch that is carried along and is merged back, one step at a time

**Status:** Proposed  
**Date:** 2026-12-13  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** — (while proposed; on acceptance the relations below become Amends lines on both sides: ADR-116 §2 point 8 and §3, last paragraph, "a new branch for each run", and ADR-104 §2 third point, "no branch deleted, no reference touched")  
**Amended by:** —  
**Relates to:** ADR-116 (external coding agents through the runner, addenda 1 to 4), ADR-113 (a container for each job), ADR-104 (the GitHub node writes behind a switch for each group), ADR-102 (secrets only through credentials), ADR-100, ADR-128 and ADR-129 (the limit, the weighted quota and the queue of executions), ADR-094 (one process for each data directory), ADR-136 (one owner for each state of the engine), ADR-064 (the card is a source of the run), ADR-109 and ADR-182 (cards, children, waiting and waking), ADR-111 (the Artifact node changes cards), ADR-143 (notifications), ADR-142 (one standard length for content), ADR-177 (how an earlier concept was written)  
**Implemented in:** documentation only (a concept). Section 12 names the files of each increment.  
**Affected chapters:** when built: the handbook pages `agents-external`, `node-agent`, `node-github`, `node-github-read`, `node-github-write`, the recipes, arc42 chapters 5.3 (backend components) and 8.5 (execution nodes and their safety), the guide [security](../../guides/security.md)

References are to symbols of the branch `integration/pipeline-clarity` at `528c3d92`; line numbers move, the symbols do not. "The sketch" is the first outline of the coordinator that this record weighs against other approaches (section 5).

## 1. Title

How the work of an external coding agent (Claude Code, OpenCode) runs on a git branch that is carried along over any number of steps (code, review, code again, merge), how the result of one branch is brought back into the branch it came from, level after level, with several agents working side by side, and what the application has to know, keep and guard for that. Remote branches first; a local origin is shown and ordered, not built.

**In short (the recommendation).**

1. The product knows no levels. A run has a **working branch** and, optionally, a **target** (the branch it came from and goes back to). A tree of any depth is the same pair repeated; the application keeps no tree.
2. The Agent node (external runtimes) learns three settings: *Branch* (work on this branch: create it from the base branch if it is not there, or continue it), *Target* (fetch it with its history so that the agent can read the difference) and *Bring in the target first* (merge the target into the working branch before the agent starts; the agent resolves conflicts and runs the tests, as the user's prompt says).
3. An agent run changes **only its own working branch**, by a push that cannot overwrite anything (an expected value, and only a descendant of what the run started from). It never pushes to the base branch, to the default branch of the repository or to the target. This keeps the guarantee of ADR-116 in its spirit: today "the base is never changed", afterwards "a run changes nothing but its own branch".
4. **Delivery** is not a mode of the agent run. It is a fast-forward of the target to the tip of the working branch, a small explicit write of the GitHub node (new resource *Branch*: Get, List, Compare, Create, Update fast-forward only, Delete), behind its own switch like every other write group of ADR-104, and never on the default branch. It is the GitHub node the owner already expects for deleting a branch; today it cannot (ADR-104 forbids it and a test enforces it), so this record amends ADR-104.
5. "Update, then fast-forward": the working branch takes in the target (conflicts are resolved on the child's side, by the agent, tests can run), then the target is advanced by a step that cannot conflict. If the target moved in the meantime, the fast-forward is refused and the first step is repeated (a clean repeat costs nothing when the agent is told to run only on conflicts). The tested state is exactly the state that becomes the target.
6. Merge, never rebase, never force: nothing is rewritten, so a branch that others are based on stays valid.
7. "Conflict-free" means: no silent loss, no half-merged target, every conflict met and resolved on the side of the branch that delivers. It does not mean that no two branches change the same lines (section 7 says where that surfaces).
8. Two runs on the same branch never run together: refused at the start (one owner module, memory only), and the expected-value push is the backstop for everything the application does not see.
9. No registry of branches. The values (card fields, `data.git`) are the pointers and the remote is the truth. A read-only list of a card's branches can be derived from its step data later.
10. Order: increments 1 to 6 (remote, GitHub), a local origin as a documented git server of his own once tried, and as a safe application-kept store later (section 9). Fourteen decisions of the owner are in section 13.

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

### 2.2 What the user does, and where

| He wants to | He uses | Why this place |
|---|---|---|
| (i) **Start** work on a branch | An **Agent node** with runtime Claude Code or OpenCode: *Repository*, *Branch* (his own branch or a name he gives), *Base branch*, a prompt (which may hold `${card.body}`) | The place where the coding agent already is. *Repository* and *Base branch* take their value from a card field today; *Branch* is one more. No new node. |
| (ii) **Continue** on it, in a later action or in a later run of another card | An Agent node with the same *Branch* value, *If the branch does not exist: fail* | The branch is a value. Whoever has the value continues. The remote holds the work, so nothing else has to be carried. |
| (iii) **Review** | An Agent node (another runtime and model if he likes) with *Branch*, *Target*, *Push* off. It reads `git diff origin/TARGET...HEAD`; its answer is the output | Review is an agent task with a prompt, not a git operation. The only thing it lacks today is the difference (history and the target), which *Target* gives. |
| (iv) **Merge back** with a prompt | An Agent node with *Bring in the target first* on; then a GitHub node, resource **Branch**, operation **Update branch** | The merge needs the agent (conflicts), so it is the Agent node. The advance of the target needs no agent and must be explicit, so it is a write of the GitHub node, which already has the culture of "a write needs its switch" (ADR-104). |
| (v) **Clean up** | A GitHub node, resource **Branch**, operation **Delete branch** (after the merge) | What the owner expects (he would delete a branch with the GitHub node). The default branch is never deleted. |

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
| Update branch (writes) | Branch (the target), Commit (the new tip) | moves the branch to that commit **only as a fast-forward** | `name`, `sha`, `updated` |
| Delete branch (writes) | Branch | deletes the branch | `name`, `deleted` |

Two refusals that no switch lifts: the node never updates or deletes the **default branch** of the repository (it reads `default_branch` first), and it never sends `force`. *Update branch* answers `refused` with GitHub's reason when the new tip does not contain the old one ("not a fast-forward"): that is the signal "the target moved, bring it in again". The node still never merges or closes a pull request (ADR-104): the last step of a tree is a pull request made by the GitHub node and merged by a person.

### 2.5 Worked example 1: one branch, coding, review, coding, deliver

The names in the examples (`work/41`, `integration/export`, `work/50`) are examples, like the shape of the tree. The card **#41 Export** has three fields he defined himself: `repository` (the https address), `target` (`integration/export`, a branch he made beforehand from `main`) and `branch` (`work/41`, typed by him; the advice in 2.7 is to put the card number into the name).

1. **Code** (action 1). Agent node, runtime Claude Code, provider and model of his choice. *Repository* `${card.repository}`, *Base branch* `${card.target}`, *Branch* `${card.branch}`, *If the branch does not exist: create*, *Push* on. Prompt: `${card.body}` and his instructions. The job finds no `work/41`, clones `integration/export`, makes `work/41`, the agent works, the job commits and pushes. The step says `git.created = true`, `git.head = <sha>`, `git.pushed = true`. The notification box tells him "Execution #812 passed" (ADR-143).
2. **Review** (action 2, a second agent, OpenCode with another model). *Branch* `${card.branch}`, *If the branch does not exist: fail*, *Target* `${card.target}`, *Push* off. Prompt: "Review the difference between `origin/${card.target}` and `HEAD` (`git diff origin/${card.target}...HEAD`). List defects only." The output is the review. An Artifact node *Create Comment* writes `${(Review).output}` on the card, so he can read it where he reads everything else.
3. He is not satisfied. **Fix** (action 3, the same node as step 1 with another prompt): *Branch* `${card.branch}`, fail if missing. Prompt: "Fix the defects of the last review comment." The job clones `work/41` as it is on the remote (`git.created = false`, `git.started_from = <the sha of step 1>`), the agent commits on top, the job pushes (a push that can only add to what it started from). He may repeat review and fix as often as he likes; an *Ask yes or no* node (ADR-105) after the review puts the decision to him.
4. **Merge back** (action 4). Agent node, *Branch* `${card.branch}`, *Target* `${card.target}`, *Bring in the target first* on, *Push* on. Prompt: "If a merge is in progress, resolve every conflict and keep both intentions. Run `make test`. Reply with the last line `TESTS PASSED` or `TESTS FAILED`." If the target had not moved the merge is empty and the agent only runs the tests. An **If** node tests that the output ends with `TESTS PASSED` and that `${(Merge).data.git.target_contained}` is true. Its pass port leads to a GitHub node: resource *Branch*, operation *Update branch*, *Branch* `${card.target}`, *Commit* `${(Merge).data.git.head}`, *Allow branches* on. The fast-forward is made.
5. If the GitHub node answers `refused` (the target moved between the merge and the delivery), its fail port leads back to step 4 (a **Repeat** node of at most three rounds, ADR-122). Afterwards a GitHub node *Delete branch* removes `work/41`, and an Artifact node moves the card to the done lane.

Where "the tests" run, the application does not judge: the agent's own verdict is a line of its text (section 7, second table). The gate is the user's If node, which is the same kind of gate he builds anywhere else.

### 2.6 Worked example 2: two pieces deliver into one parent, the second meets a conflict

**Card #50 Export feature** is a parent. Its branch is `work/50`, made from `integration/export`. Its first action is planning by the internal agent (no repository): it makes two child cards with an Artifact node *Create Card* (fields `repository`, `target` = `${card.branch}`), starts them with *Start Processing* in a **For Each** loop and parks the card with **Wait for children** (ADR-182). Nothing here is new.

**Children #51 and #52** have the same pipeline, which is example 1 without the review: their first Artifact node writes `branch` = `work/${card.number}` into their own card, then **Code** (*Base branch* and *Target* both `${card.target}`, so the branches are created from `work/50`), then **Merge back**, then *Update branch*, then an Artifact node *Update Lane* to the done lane and *Wake Parent*. The runner starts at most four agent jobs at once (`OPENARTIFACT_RUNNER_MAX_PARALLEL`, default 4) and the weighted quota (ADR-128) holds the rest back in the queue (ADR-129); a strong server raises both. Both children work at once, each on its own branch.

Both change `export.py`, #51 in lines 10 to 20, #52 in lines 15 to 25.

- **#51 is done first.** Its *Merge back* finds `work/50` unchanged: the merge is empty, the tests pass, *Update branch* moves `work/50` to the tip of `work/51` (a fast-forward). It wakes the parent: one of two is done.
- **#52 is done second.** Its *Merge back* fetches `work/50`, which now holds #51's change, and merges it into `work/52`: **a conflict in `export.py`**. The agent resolves it (the prompt tells it to keep both behaviours), runs the tests, the job commits the merge and pushes `work/52`. The If node passes, *Update branch* moves `work/50` to the tip of `work/52`: a fast-forward, because `work/52` now contains everything `work/50` had. Nothing of #51 was overwritten; the conflict was met on the side of #52, which delivers.
- **If a third piece delivered between #52's merge and #52's delivery,** *Update branch* answers `refused`, the Repeat goes back to *Merge back*, and the new merge brings that piece in. With *Run the agent only on conflicts* a clean repeat costs no tokens.
- **If the agent cannot resolve the conflict** (or the tests fail and the prompt says to stop), the step ends without a push of an unfinished merge: `work/52` and `work/50` stay as they were, the step shows `git.conflicts = ["export.py"]`, #52 does not wake the parent, and the parent shows "1 of 2 done". He changes the prompt and starts the card again; the run continues from `work/52`.

When both children have woken the parent, it goes on in a new run: a review on `work/50` (an Agent node with *Branch* `${card.branch}`, fail if missing), and the same *Merge back* and *Update branch* into `integration/export`, then *Wake Parent* again. The same pipeline works at every depth, because every card does the same thing: work on its branch, bring in its target, deliver to it. Cards whose work is planning only (no repository) have no branch of their own to push; they hand the branch value on to their children and wait.

### 2.7 How the branch name travels

- **As a value.** A branch is a text. It is a fixed value, a card field (`${card.NAME}`, live at the start of every node, ADR-064 addendum), a value of the action (`${input.NAME}`) or a value mapped from a step. A node result is mapped like this: `${(Code).data.git.branch}` in an Edit Fields node, in the mapping of an input, or in the *Value* of an Artifact node *Update Field* (nested keys work, `${(Fill).data.user.name}` is documented). **What a setting of the Agent node cannot read directly:** `repo`, `base`, `branch` and `target` resolve `${input.NAME}` and `${card.NAME}` only (`agents/render.py`, `fill`); a `${(Node)...}` in them is not resolved. A node result therefore goes through a card field or an input first. The field is the better carrier, because a later action and another card can read it.
- **The pair.** The pair (branch, target) is the only thing a card needs, and it is two card fields: the card's own `branch` and the `target` that its parent wrote when it made the card (the parent knows its own branch). A child can also read both from its parent (Artifact node *Get Parent*, then *Get Field* on that card). The depth of the tree is the depth of the cards (ADR-182); the product has no other tree.
- **Names.** Git refuses a branch whose name is a path in front of another (`work/50` and `work/50/part`: the second cannot be made, tried with git 2.43.0 in 3.8). Names with the card number in a flat form (`work/<number>`, `integration/<name>`) avoid that and tell a person which card a branch belongs to, also after the card is gone. The application does not enforce a scheme; the push says why it fails (section 8).
- **What a run reports** (`data.git`, section 6.8): `branch`, `created`, `started_from`, `head`, `target`, `target_head`, `target_contained`, `merged`, `conflicts`, `pushed`, `changed_files`, `reason`.

### 2.8 How he notices that a step is finished

Nothing new is needed for this. A step ends when its node ends; the next node of the pipeline follows. A run that ends shows a notification (ADR-143), the card's history shows the steps and `git`, a card can be watched, a parent that waits is woken by its children (ADR-182). "Satisfied?" is an *Ask yes or no* node, so the run ends at it and goes on with his answer (ADR-105). A step that did not leave the branch usable says so in its reason and in `git.reason`.

## 3. Context

### 3.1 The owner's wishes (2026-12-13, not reopened here)

An implementation order goes to an external CLI with an external provider and model; the instructions always come from the prompt. The work runs isolated on a branch, one he made himself or one made for it, and **the same branch is carried along** for as many rounds as he likes. The result is brought into a parent branch, again through the CLI with a prompt so that it can resolve conflicts. Branches form a tree of any depth below an integration branch (his example, not a fixed shape); work packages may run side by side, each on its own branch, each merging back into its parent's branch. Upper levels are often planning by the internal agent without a repository. Parallel work must never corrupt or silently overwrite each other's work, and everything leads back to the integration branch. The name travels as a value; branch and worktree are known to and managed by the application. Remote branches at least, a local option possible, the order left to this record. Built in small increments.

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

### 3.7 The security frame in force

ADR-113 and arc42 8.5: no job runs on the host; the application never reaches Docker except through the runner; secrets only on stdin and in the process that needs them, masked in output (ADR-102). ADR-116 §4: of four properties two are **not** reached by default (the Docker host is reachable from a job; the job's outgoing traffic is open), so external agents are for trusted repositories; the egress profile (addendum 4) closes both when the operator switches it on. A compromised CLI can read the model key and the repository and can send them out when the network is open; it cannot push, because the token is never in its environment.

### 3.8 Experiments (git 2.43.0, local bare repository, nothing of the repository touched)

- A branch made in a depth-1 clone and pushed to a new name works; a depth-1 clone can push a fast-forward onto an existing branch.
- The later job that clones the working branch at depth 1 and fetches the target at depth 1 cannot merge or compare: `fatal: refusing to merge unrelated histories` and `fatal: ... no merge base`. Full history on both sides merges and shows the conflict as expected. (A later merge in the same clone as the first work succeeds only because the merge base happens to be the shallow boundary.)
- `git push --force-with-lease=refs/heads/B:<sha>` is a compare-and-swap: with the right `<sha>` it pushes; with another value, or when the branch was deleted, it is rejected ("stale info"). With an empty expected value it creates and is rejected when the branch exists. Because the lease also lets a rewrite through, the job must check before it that the pushed commit descends from the commit the run started from.
- A push of a commit that does not descend from the remote tip is rejected as `non-fast-forward`.
- A push to `work/k2/sub` while `work/k2` exists is rejected by the server: `HEAD -> work/k2/sub (failed to update ref)`.
- Not tried: real GitHub (rights of a fine-grained token, branch protection, the behaviour of refs outside `refs/heads`).

## 4. Decision drivers

- The owner's wishes (3.1) and the principles of the house: generic, modular, minimally invasive; reuse an existing node or setting where it is intuitive; the user handles values, not storage forms; one user; jobs never on the host; no secret in a prompt, a log or a result.
- **Never lose work, never overwrite silently**, whatever the order in which parallel work ends.
- **What is tested is what becomes the target.**
- **An agent run is the least trusted part**: what it may change must be as small as today. A write of the real world is a decision of the pipeline, gated like the other writes.
- Small increments, each useful alone, each testable against a git server of the test (`tests/external_support.py` `GitServer`, a real smart-HTTP server).
- The remote is the truth; nothing the application keeps may disagree with it for long.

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

Everything of option A that is right, with these differences: the agent run changes only its own working branch; delivery, creation, comparison and deletion of branches are operations of the GitHub node (resource *Branch*) behind a switch, fast-forward only, never on the default branch; the application refuses a second run on a branch that is in use and relies on the expected-value push; no registry. The local origin is built as a trusted step that publishes (section 9), after the remote.

*Cost:* the GitHub node must change a decision (ADR-104); a user wires one more node for delivery; delivery is GitHub-only until a provider-neutral place exists (section 9).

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
| Works without a host | with a store | with a store (later) | yes | no | no |
| New persistent state | a lock | a lock (memory) | directories, registry | none | none |
| Effort | M | M, in small steps | L | S | S |

## 6. Decision

### 6.1 The one idea

There are **working branches** and the **target** each came from. A run works on one branch and may see, and bring in, one target. Delivery is a separate, explicit step. Depth, order and fan-out are what the user builds from nodes and cards that exist.

### 6.2 The Agent node (increments 1, 2, 5)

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

### 6.4 Deliver and clean up: the GitHub node, resource Branch (increments 3 and 4)

2.4. *Update branch* sends `PATCH /repos/{o}/{r}/git/refs/heads/{branch}` with `{"sha": ..., "force": false}`; GitHub's documentation says that leaving `force` out or false "will make sure you're not overwriting work", that is, only a fast-forward is accepted. *Create branch* is `POST .../git/refs`, *Delete branch* is `DELETE .../git/refs/heads/{branch}` (GitHub answers 422 for the default branch). *Compare* is `GET .../compare/{base}...{head}`. Every value that becomes part of an address is checked and encoded after the references are resolved, like the other operations (`engine/github_runner.py`). A dry run runs the reads and skips the writes, and says what it would have sent (ADR-104, ADR-087).

The switch is named *Allow branches* (key `allow_branches`) and stands in `WRITE_SWITCHES` with the others. The test of ADR-104 that no request goes to `/git/` is replaced by two tests that say what holds now: every request to `/git/refs` needs the switch, and none carries `force: true`, none touches the default branch.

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

## 9. Remote and local

### 9.1 What is common

The job speaks one language to its origin: *an address, a branch name, a token or none*. Everything of section 6.3 depends on nothing else. What is host specific is only **delivery, comparison, creation and deletion of branches without a clone** (section 6.4), which today is the GitHub API.

### 9.2 Remote (first)

Needs: the repository address (https), a credential of the type GitHub access token with write access to that repository (a fine-grained token on one repository; ADR-116 §3: a token limits repository and rights, not branches, so the protection of branches is the job's constants and the host's rules), the runner and the network rules of ADR-116. Everything of sections 2 and 6 applies to any https git host for the agent run; the *Branch* operations apply to GitHub. Branch protection of the host is respected because every push is an ordinary push of a token.

### 9.3 Local: three ways, compared

"Local" means a user who does not want a remote host. The jobs are containers, so the question is how a job reaches a repository that lives on the same machine.

| | L0: a git server of his own (a remote that he hosts) | L1: the store mounted into the job | L2: the store never in a job; a trusted step publishes |
|---|---|---|---|
| What it is | any git server on the compose network or the host; the address is an http(s) address | a bare repository kept by the application on a volume, mounted read-write into agent jobs, reached as a file path | the application keeps a bare repository; the agent job gets a **private clone** made for it by a trusted constant job and hands back a **bundle or a ref**; a second trusted job fetches only the named branch into the store, fast-forward only |
| Code | small: the job accepts an https address only and sends the token only to the host of the credential's GitHub server (`token_host.py`), so an own server needs the operator's allowance for its address and a credential whose server field names it; the network rule exists (the egress list names `name:port`); not tried | small | large: a job kind with git and the store (like the installer's), the exchange of the working copy, the publish step with checks |
| What a compromised CLI can do to the store | what the server's rights give the job's token: the same as on a remote | **everything**: rewrite every ref, delete branches, plant hooks and objects; the store is the only copy | nothing: it never sees the store |
| Cleanup, speed | the server's | no clone (a local clone is fast); the store needs a backup the job cannot reach | one local clone and one publish for each step; fast; objects are checked when published |
| Verdict | **documented once it has been tried** (with the small allowance above); it is "a remote", which some users mean to avoid | **not built**: a different, weaker trust than the rest of the product, for no more than a faster clone | **the local option to build**, after the remote works |

How L2 fits section 6: the agent job's order is the same (a repository, a branch, a target, a base); only the *origin* is a path inside the job that a trusted step has prepared. The Branch operations get a second implementation, a trusted constant job that runs git against the store, behind the same operation names and results, so the user maps the same values; where it lives (the GitHub node with a *Repository* that is not a GitHub address, or a provider-neutral node) is decision 11, to be taken when L2 is started. The GitHub node covers GitHub in the meantime.

### 9.4 Order

1. Remote, in the increments of section 12 (1 to 7).
2. L0 as a handbook page, after one real try (the allowance for the address and the network rule that make it work); it is the answer to "a repository on my own machine" soon after the remote works.
3. L2 as its own increment (10), preceded by its own short ADR amendment, because it adds a job kind and the exchange of a working copy; do not start before the remote is used for real.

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

What this record adds to the risk: **a card field decides which existing branch gets an agent's commits**. The damage is bounded: the commits are added (G1), a change can be reverted, the branch cannot be the default branch, and whoever can edit a card can already create any branch of that repository with the same token. The operator's list of protected names (`OPENARTIFACT_EXTERNAL_AGENTS_PROTECTED_BRANCHES`, a comma list, default empty; the default branch is always protected) is the layer that a pipeline editor cannot lift. Nothing in this record changes the scope of ADR-116 §5: trusted repositories only, until the egress profile or a model proxy is in place. **Nothing here lets any node change the default branch**: the last step of a tree is a pull request and a person.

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
- **GitHub REST, git references and branches**, https://docs.github.com/en/rest/git/refs, https://docs.github.com/en/rest/branches/branches, https://docs.github.com/en/rest/commits/commits. *Update a reference* with `force` false "will make sure you're not overwriting work" (a fast-forward only); *Delete a reference* answers 422 for the default branch; *Merge a branch* answers 409 on a conflict; *Compare two commits* gives `status`, `ahead_by`, `behind_by`, `merge_base_commit`, at most 300 files. The rights a fine-grained token needs are not stated on those pages.
- **GitHub Copilot coding agent**, https://docs.github.com/en/copilot/concepts/agents/cloud-agent/about-cloud-agent. A new branch from a base branch the user can choose, a pull request as the result, further changes asked for on the pull request. The sources found disagree on whether a further round continues on the same branch or opens a pull request into it, so nothing is taken from it beyond "the pull request is where a person takes over".

Not imported: merge queues and trains as a service, stacked-branch tools, worktrees, a provider-side merge as the main path. The existing design does not need them.

## 12. Increments

Each is useful alone and tested without a model: the job script against the real smart-HTTP `GitServer` of `tests/external_support.py` with a stand-in CLI, the engine against the stand-in runner of `tests/test_external_service.py`, the GitHub node against its fake server. Sizes: S about 150 lines of code with tests, M about 500, L more. No migration is expected for 1 to 8: the settings live in the JSON `config` of an agent and a node.

| # | Increment | Touches | Size | Useful alone because |
|---|---|---|---|---|
| 1 | **Name the working branch.** `branch` (create only: the push has an empty expected value and is rejected when the name exists); the default branch refused; `git.created`, `git.head` | `agents/runtimes.py`, `agents/schemas.py` (`AgentConfig`, `OVERRIDABLE`), `graph/nodes/agent.yaml`, `engine/external_runner.py`, `agents/external/adapter.py` (`GitTarget`), `claude_code.py` and `opencode.py` (`_git_order`), `job_script.py` (`check_order`, `push`), `engine/needed_fields.py`, handbook `agents-external` | S | A name he chooses, carried by a card field into a pull request |
| 2 | **Continue on a branch.** `branch_missing`; clone of an existing branch; expected-value push with the descendant check; the holder; `started_from` | `job_script.py` (`clone`, `push`), `agents/external/branch_holder.py` (new owner), `engine/external_runner.py`, tests with the real server | M | Coding, review, coding again on one branch; the main of the owner's first example |
| 3 | **GitHub node: Branch, the reads.** Get, List, Compare | `engine/github_runner.py`, `graph/nodes/github.yaml`, handbook `node-github-read` | S | Inspect branches and ahead/behind without a clone |
| 4 | **GitHub node: Branch, the writes.** Create, Update (fast-forward only), Delete; `allow_branches`; default branch refused; the ADR-104 test replaced | `engine/github_runner.py` (`WRITE_SWITCHES`), `graph/nodes/github.yaml`, `graph/validators.py`, `engine/dry_run.py`, `i18n/locales/de.json`, `tests/test_github_node_writes.py`, `tests/github_support.py`, handbook `node-github-write`; the ADR-104 amendment on acceptance | M | He deletes `openartifact/run-*` branches today; delivery is possible |
| 5 | **See the target; bring it in.** `target`, `bring_in`; `ls-remote`, full history with a target, fetch of the target, merge before the CLI, the check after, `merged`, `conflicts`, `target_contained`, `behind`, `ahead` | `job_script.py` (new steps, `EXIT_MERGE`), adapters, `external_runner.py`, `needed_fields.py`, handbook; the fake CLI of the tests resolves a conflict | M to L | Review of a difference; merge back with a prompt |
| 6 | **The recipe.** The two worked examples of section 2 as handbook recipes, including the delivery loop with Repeat and If, tested with stand-ins | handbook `recipes-branch-lifecycle`, `tests/test_recipes_*.py` | S | The owner can build it from a page |
| 7 | **Run the agent only on conflicts** (`only_on_conflict`) | `job_script.py`, setting, handbook | S | Repeats of the delivery loop and the merges of unrelated siblings cost nothing |
| 8 | **The branches of a card** (derived, read only, from the steps' `git` data; a *Delete* that uses increment 4) | `tasks/` and the card's rail, one route, one component | M | Leftovers are visible |
| 9 | **Speed of large repositories**, only after a measurement on a real one: blobless clone with the merge in the job, or a read-only object cache with `--dissociate` | `job_script.py`, the runner's volume for the cache, ADR-116 amendment | M to L | Only if cloning is too slow |
| 10 | **A local origin** (L2): a job kind with git and the store, publish step, the Branch operations over it | `runtime/`, `agents/external/`, own ADR amendment | L | Users without a remote |

The first increment is the smallest that gives the owner something he can use at once. The second makes the owner's first example work. The third and fourth are independent of 1 and 2 and can run in parallel with them.

## 13. Decisions that are the owner's

Each with the recommendation and the cost of the alternative.

1. **Order: remote first, local later.** Recommended. *Alternative:* local first costs a new job kind, a store and a publish step (L) before the first useful piece, and everything about branches is designed for the harder origin.
2. **Delivery is an explicit operation of the GitHub node, not a mode of the agent run.** Recommended (6.5). *Alternative (the sketch):* the agent job delivers; every run of the node may then change a second branch, the delivery cannot be gated by the pipeline, and deleting and comparing branches still needs something else.
3. **Reverse ADR-104 for branches:** a *Branch* resource and the switch *Allow branches*; the default branch is never moved or deleted; the ADR-104 test is replaced. Recommended. *Alternative:* keep the node as it is and use the HTTP node on purpose with a secret (`DELETE .../git/refs/heads/x`): it works today, with no refusal of the default branch, no fast-forward rule and the token in a free-form request.
4. **Merge, never rebase; no force.** Recommended (section 5). *Alternative:* rebase and a lease-forced push give a linear history at the price of rewriting branches with children, repeated conflict solving and the loss of the descendant guarantee.
5. **A second run on a busy branch is refused, not queued.** Recommended. *Alternative:* waiting is friendlier to a double click but needs a waiting state (ADR-136) or holds an execution place and a share of the quota meanwhile.
6. **No registry of branches.** Recommended (6.7); a derived list later. *Alternative:* a table is a copy of the remote that drifts at the first manual change, needs a migration and a clean-up of its rows, and decides nothing the remote does not.
7. **Protected names: the remote's default branch always, plus an operator's list.** Recommended. *Alternative:* a setting on the node can be edited away by whoever edits the pipeline; that is the layer to avoid for protection.
8. **The application adds no instruction to the prompt** (not even "a merge is in progress"). Recommended; the recipe gives the prompt. *Alternative:* a preamble is convenient and puts text into the model's input that the user did not write ("instructions always come from the prompt").
9. **An unresolved merge or a failed run pushes nothing of the merge.** Recommended (section 8). *Alternative:* push an unfinished attempt to a rescue ref so that tokens are not wasted: more clutter, and whether a host accepts refs outside `refs/heads` was not tried.
10. **Names: a recommended flat scheme with the card number, no enforcement.** Recommended (2.7). *Alternative:* enforcing a scheme takes the name away from the user, who may have branches of his own.
11. **Where the Branch operations live for a non-GitHub origin:** decide when L2 starts. Recommended: the GitHub node now; a provider-neutral place only with the first other origin. *Alternative:* a node *Git* now duplicates what the GitHub node does for the only host in use.
12. **History: depth 1 without a target, full with one.** Recommended. *Alternative:* always full slows every coding run; a blobless clone needs the token in the agent's tools for old history, which it never has, so it only suits a merge that runs in the job.
13. **Skip the agent when the merge is clean (`only_on_conflict`), as increment 7.** Recommended. *Alternative:* an always-running merge agent costs tokens on every repeat of the delivery loop.
14. **Clean-up of finished branches is explicit.** Recommended: a *Delete branch* node in the pipeline or from the list of increment 8. *Alternative:* delete automatically after a delivery: a user who wants to look at the branch afterwards loses it; reversible only from the host's reflog.

## 14. Consequences and known limits

- **Easier:** one branch carried over any number of rounds; an agent's work reviewed, repeated and merged with the tools the user already has; the delivery of parallel work that cannot overwrite; branches cleaned from a pipeline; a tree of any depth without a tree in the product.
- **Harder:** a user wires a few more nodes (a delivery, an If, a Repeat); the recipe of increment 6 is the answer. Merge commits appear in the branches in between. Full history makes a run with a target slower on a large repository.
- **Not decided, not built:** a local origin (section 9, only the order); a merge queue; a machine-readable verdict of the tests (a convention of a last line in the agent's text is all there is; a later *result marker* of the external runtimes, which today have no answer format, would turn it into data); waiting for a busy branch; a rescue ref; the derived list of branches; speed of very large repositories; GitHub Enterprise paths of the Branch operations beyond what the node's server setting already does.
- **Honest limits:** the holder knows one process only; a delivery that is refused costs a merge run; "conflict-free" excludes logical conflicts that the tests do not see; a model resolves conflicts and can resolve them wrongly; the scope of ADR-116 §5 (trusted repositories) is unchanged, and the open network of a job means a compromised CLI can read the repository and the model key; the rights a fine-grained token needs for the reference endpoints were not read from GitHub's pages and must be tried with a real token before increment 4 is accepted; the behaviour of real GitHub with a push that has an expected value, with branch protection and with refs of other namespaces was not tried (the local server did what is written in 3.8); the ADR is a proposal and no increment is begun.
