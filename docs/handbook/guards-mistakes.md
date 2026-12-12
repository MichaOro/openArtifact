---
id: guards-mistakes
title: Guard messages and limits
summary: Why a guard does nothing, the exact messages the application gives when a guard cannot be saved, attached, published or deleted, with the cure for each, and the limits of guards.
order: 1690
since: 0.1.0
tags: [guard, messages, errors, limits, not published, attach, publish, heartbeat]
---

# Guard messages and limits

## My guard does nothing

A guard that does not fire is almost always one of these. Check them in this order.

| Cause | How to see it | Cure |
|-------|---------------|------|
| The guard was never published | The chip says **Draft**; the window says "Not published yet: it watches nothing until it is published."; the tab **Usage** says **Not published** | **Publish** it. |
| The draft was changed but not published | The chip says **Draft has changes** | **Publish** again. Runs use the published version. |
| The run started before the guard was published or attached | The guard is not in that run | Start the card again. A run keeps the guards it started with. |
| The attachment is switched off | The tab **Usage** says **Off**; the name is struck through in the shield | Switch it on. |
| The condition is empty | The card says "No condition (never fires)" | Add a test. |
| The test is on a fact that does not exist | An agent fact in a run without an agent; a **Cost** test | Test a fact the run has: [Conditions and facts](guards-conditions.md). |
| No event is chosen, or the wrong one | The Overview shows "On entered" where you meant "An action passed" | Choose the event you mean. |
| It is attached to a different place than you meant | The shield is on another stage | Detach it and attach it to the right place. |
| The escalation is slower than you think | Steps such as "every 5 rounds" | Look at the steps. |
| An interval guard holds back | **Held for** or **Quiet after firing** is large | Look at both. |
| The guard reached its cap | The history says "reached its cap of firings at SCOPE and stays quiet in this run" | The cap is 20 firings per scope and run. Use **First time only** or a pause. |

## Messages when you save a guard

| Message | Cause | Cure |
|---------|-------|------|
| `Give the guard a name.` | The name is empty (the editor). | Type a name. |
| `a guard needs a name` | The same, through the interface. | Give a name. |
| `A guard cannot watch a guard (no guards on guards)` | A guard was named as a scope of a guard (the interface). | Choose pipeline, stage, action, definition or node. |
| `Choose at least one event.` | An event trigger with no event. | Tick an event. |
| `Fix the marked fields.` | A field is wrong. | Look at the marks. |
| `Complete every condition (a result field needs a name).` | A test has no value, or a result field has no name. | Fill it. |
| `An interval guard checks at most every 30 s (the minimum interval)` | **Check every** is shorter than the operator's minimum (here 30 seconds). | Use at least that many seconds. |
| `unknown consequence 'stop': use pause, abort, continue, run_action, notify, handover` | A consequence that does not exist (the interface). | Use one of the six. |
| `runs: the operator 'is' does not fit; use at_least, below, equals` | The operator does not fit the field. | Use one of the operators named. |
| `runs: give a value from 0 to 1e+06` | The value is out of range. | Use a value in the range of the field. |
| `last_status: 'fine' is not one of pass, error, none` | A word that the field does not have. | Use one of them. |
| `'var.Gain': name a result field as var.NAME (lower case letters, digits and _, starting with a letter)` | A result field name with a capital letter or another sign. | Write `var.gain`. |
| `Unknown lane 'Nope'. Lanes: Backlog, In Progress, Done` | The lane of **Artifacts in lane** does not exist. | Choose a lane. |
| `groups are nested too deep (at most 4 levels)` | Too many groups inside groups. | Flatten the condition. |
| `at most 50 conditions in a rule` | Too many tests. | Use fewer, or make two guards. |
| `an escalation step says every N runs or every N seconds (one of them)` | A step has both or neither. | Fill one of the two. |
| `escalation steps go up by their first firing, each once` | The steps are out of order or repeat a number. | Order them. |
| `The library holds at most 1000 guards` | The library is full. | Delete a guard you do not use. |
| `The guard's action must be an action definition` | The chosen action does not exist. | Choose another. |
| `'Check' is an action for pipelines: a guard runs a guard action (make one in the actions, or change its type there)` | The chosen action is of the type **For pipelines**. | Make a guard action or change the type: [Guard actions](actions-guard-actions.md). |
| `The guard is attached to a stage: detach it there first` | You narrowed the scopes of a definition that is attached to one of the removed kinds. | Detach it first. |

## Messages when you publish or discard

| Message | Cause | Cure |
|---------|-------|------|
| `Nothing changed since version 1: there is nothing new to publish` | The draft equals the published version. | Nothing to do. |
| `Version 7 does not exist` | An unknown version. | Choose one from the list. |
| `Version 1 is the published one already` | **Publish again** of the version in use. | Nothing to do. |
| `Nothing is published yet: there is no version to go back to` | **Discard draft** of a guard never published. | Publish it, or delete it. |
| `The draft equals version 1: there is nothing to discard` | No changes. | Nothing to do. |

## Messages when you attach, switch or delete

| Message | Cause | Cure |
|---------|-------|------|
| `The guard 'Round limit' is attached there already` | The same guard on the same place twice. | Use the one that is there. |
| `The guard 'Round limit' watches a stage, not a action` | The definition may watch only the kinds it names. | Attach it to the right kind of place. |
| `The scope is not a stage of this pipeline` | The stage belongs to another pipeline. | Attach it in the pipeline that holds the stage. |
| `A guard cannot watch a trigger node (it does not run as a step)` | The trigger, the output and the tool nodes cannot be watched. | Watch the action instead. |
| `A graph has at most 100 guards` | One pipeline or action definition has 100 attachments. | Remove one. |
| `The guard 'Round limit' is attached in 1 place: detach it first` | You delete a guard that is attached. | Detach it everywhere first (the tab **Usage** lists the places). |
| `Guard not found` | The guard was deleted. | Reload the page. |
| `Guard attachment not found` | The attachment was detached. | Reload the page. |

## Messages when you fill the inputs of a guard's action

The window **Guard inputs**, the attach dialog and the Mapping tab show these under the rows; the interface answers them with 422 ([The inputs of a guard's action](guards-inputs.md)).

| Message | Cause | Cure |
|---------|-------|------|
| `The guard 'Pause only' runs no action that takes inputs` | Values for a guard without **Run the guard's action**, or whose action declares no inputs. | Clear the values, or give the action inputs and publish it. |
| `The action 'Judge' declares no input 'nope' (its inputs: history, rounds)` | A name the action does not declare. | Use one of the names it lists. |
| `The input 'history' cannot name a secret (${secret:NAME}): a guard's action reads its own credentials, and a mapping is shown and logged` | A secret in a value. | Let the guard's action read the credential itself. |
| `The input 'history' cannot read ${input.x} on a stage: only a guard on a node of an action knows the inputs and the loop of the action that runs` | `${input.*}` or `${loop.*}` on a pipeline, a stage, an action card or a whole action. | Attach the guard to a node of the action, or map a node's output. |
| `'input_values': the value of 'history' is a text of at most 100000 characters (the content length, Settings > Personal > Execution, Content length)` | A value longer than the content length (100,000 characters). | Write a shorter value, or map a reference to where the value is. |
| `'input_values' maps at most 30 inputs` | More than 30 values. | An action declares at most 30 inputs. |

When the guard fires, a value that cannot be given fails its action, and the History says why: see [Consequences](guards-consequences.md#run-the-guards-action).

## Heartbeat

`At most one heartbeat per 1 s` (429), `Execution not found` (404), `The execution is not running` (409): see [How a guard works in a run](guards-runs.md).

## Limits

| Limit | Value | Set by |
|-------|-------|--------|
| Shortest interval | 30 seconds | the operator (`OPENARTIFACT_GUARD_MIN_INTERVAL_SECONDS`) |
| Firings of one guard on one scope in one run | 20 | the operator (`OPENARTIFACT_GUARD_MAX_FIRINGS`) |
| Time a guard may take (condition and own action) | 600 seconds, then the run goes on | the operator (`OPENARTIFACT_GUARD_TIMEOUT_SECONDS`) |
| Spacing of heartbeats | 1 second | the operator (`OPENARTIFACT_HEARTBEAT_MIN_SPACING_SECONDS`) |
| Guards in the library | 1,000 | fixed |
| Guards attached to one pipeline or action definition | 100 | fixed |
| Escalation steps | 10 | fixed |
| Tests in a condition | 50, four levels of groups | fixed |
| Name of a guard / description | 120 / 500 characters | fixed |
| Check, held for, quiet after firing | at most 7 days each | fixed |
| Answer of a guard's action kept with the firing | 2,000 characters | fixed |
| Firings kept in the state of a run | 100 | fixed |

A guard's own action cannot be watched by a guard, and a guard cannot watch a guard.

Related: [The guard editor](guards-editor.md), [Consequences](guards-consequences.md).
