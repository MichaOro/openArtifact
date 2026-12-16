---
id: actions-mistakes
title: Typical mistakes and limits of actions
summary: The exact messages that actions, their editor and the check before publishing give, what causes each and how to cure it, and the sizes, counts and times that the application sets for action definitions.
order: 770
since: 0.1.0
tags: [errors, messages, limits, troubleshooting, dead end, inputs, outputs, publish]
---

# Typical mistakes and limits of actions

A run that fails shows the reason in two places: the step of the node that failed (open the execution in **Executions**) and the note of the run, which for a failed action reads `"Name" failed: reason`. `Name` is the name of the definition, as the stage shows it. The messages below are copied from the application.

## When a run fails

| Message | Cause | Cure |
|---------|-------|------|
| `"Greet" failed: {"msg":"x"}` (the text after the colon is what the last node said) | A path ended at a node whose port has no connection, a **dead end**. | Connect the port, or connect the node to the **Output**. See [The action editor](actions-editor.md). |
| `Greet: input 'who' is required and has no value` | The input is required, has no default and the row of the action is empty. | Fill the row under **Inputs** of the action, or give the input a default. |
| `Greet: input 'n': 'n' must be a number, not 'abc'` | The value of a row does not fit the type of the input. | Fix the value or the type. The messages for the other types are `'x' must be true or false, not 'yes'` and `'x' must be one of: a, b`. |
| `output 'count': 'count' must be a number, not 'abc'` | A value of **Outputs** cannot be read as its type. The step **Output** shows it and the action fails. | Fix the value of the output or the node that makes it. |
| `Field 'a': ${var.nope}: variable 'nope' is not set` | A node reads something that was not set. This is the message of a reference; the whole list is in [Variables and references](variables-and-references.md). | Set the variable earlier on the path. |
| `The pipeline does not come to an end: more than 1000 steps (Settings > Personal > Execution)` | A path goes in a circle, or the definition is very long. | Break the circle, or raise **Max steps** in **Settings > Personal > Execution**. |
| `"Greet" has no On Pass connection` | The action passed, but nothing in the pipeline follows its **On Pass**. | Connect it to the end of the stage. See [Pipelines and the pipeline editor](pipelines.md). |

## In the editor

| Message | Cause | Cure |
|---------|-------|------|
| `A SQLite can only be used in a guard action` | You added a SQLite node to a pipeline action. | Use a guard action ([Guard actions](actions-guard-actions.md)). |
| `A action cannot contain a stage` | The pipeline nodes (stage, action, called pipeline, Complete) are not allowed in a definition. | Put the work into a node. A definition is the inside of one action. |
| `The trigger of a action stays` | You tried to delete a fixed node. | Leave it; use it as the start. |
| `A set cannot feed itself` | A connection from a node to its own input. | Connect through a second node, or use a loop node. |
| `The field 'a' is there twice` | Two inputs or outputs have the same name. | Rename one. |
| `Field 1: The name 'Bad name' is not valid: letters (a to z, either case), digits and _, starting with a letter or _, at most 32 characters` | The name of an input or output has a blank, a sign such as `-`, `%` or `.`, starts with a digit or is longer than 32 characters. | Use a name such as `who` or `release_notes`. |
| `At most 30 fields` | More than 30 inputs or outputs. | Group values into one text or list. |
| `Field 'c': a choice needs 2 to 20 values` | A **Choice** input with too few or too many values. | Give two to twenty values. |

## When you publish or change the type

| Message | Cause | Cure |
|---------|-------|------|
| `${input.who}: this action declares no input 'who' (its inputs: none); declare it on the Trigger` | A node reads an input that the Trigger does not declare. | Declare it in the **Trigger**, tab **Inputs**. |
| `'Greet' needs the input 'who' (required) and it has no value here; give it one on this node` | The check of a pipeline: a stage gives no value to a required input. | Fill the row of the action. |
| `'Greet' gives a value to 'mood', which the action does not declare` | A row of an action names an input that the version in use no longer has. | Remove the row or declare the input and publish. |
| `${node:Greet.data.nothing}: 'Greet' has no output 'nothing' (its outputs: count, greeting)` | A row reads an output that the definition does not declare. | Declare the output in the **Output** and publish, or read another one. |
| `Nothing changed since version 2: there is nothing new to publish` | The draft equals the published version. | Change something, or leave it. |
| `'Headers' looks like a GitHub token written in plain text: keep it in the credential store (Settings, Credentials) and refer to it with ${secret:NAME} or a credential field` | A key or a password is typed into a setting. The application refuses it when you save (the name of the setting and the kind of secret change). | Keep it in **Settings > Credentials** and refer to it with `${secret:NAME}`. |
| `'Greet' is used by the stages of 'Flow': take it out there before it becomes a guard action` | A definition that a stage uses cannot become a guard action. | Use another definition in that stage first. |

More messages about versions are in [Draft and published versions](actions-versions.md), those about the purpose in [Guard actions](actions-guard-actions.md).

## Limits

| What | Limit |
|------|-------|
| Name of a definition | 1 to 255 characters. |
| Description | At most 1000 characters. |
| Tags | At most 20 tags, each at most 32 characters. |
| Inputs and outputs | At most 30 of each; a name has at most 32 characters. |
| A text input or output | At most the content length, 100,000 characters by default ([Numeric limits](references-limits.md)). |
| A list input or output | At most 50 entries. |
| All inputs of one call | At most 8 MiB (twenty texts of 100,000 characters of the widest UTF-8). |
| All outputs of one call | 16 KiB are kept as they are; more of a text or a list is left in a file `output_NAME.md` or `output_NAME.json` (since 0.6.0). |
| Steps of one execution | 1000 steps by default (10 to 100000 in **Settings > Personal > Execution**); actions and nodes count. |
| Retry on fail | 2 to 10 tries, a wait of 0 to 10 minutes, at most 30 minutes of waiting for one node. |

Related pages: [Actions and action definitions](actions.md), [When a node or an action fails](actions-failures.md).
