---
id: agents-inputs
title: Inputs of an agent
summary: Declare the inputs an agent needs (a value the node gives, or a part of the card), map them in the Agent node, use them in the prompt as input references, and read the messages when a value is missing or does not fit.
order: 1120
since: 0.1.0
tags: [agent, inputs, mapping, prompt, card, required, default, type]
---

# Inputs of an agent

An agent is written once and run in many places, so its prompt cannot name the nodes of one pipeline. It names **inputs** instead. An input is a named value the agent declares; the prompt uses it as `${input.NAME}`; the Agent node gives it its value in the run. The same agent can then summarise a card in one action and a ticket from a database in another.

## Declare an input

Switch on **Inputs** under **Options** of the editor ([The agents page and the agent editor](agents-definitions.md)), open the tab **Inputs** and choose **Add input**. A row has:

| Column | What it is |
|---|---|
| **Name** | Letters of either case, digits and `_`, starting with a letter or `_`, at most 32 characters. The prompt writes `${input.NAME}`. |
| **Comes from** | **Value** (the node gives it) or **Artifact** (a part of the card the run belongs to). |
| **Type** | For a value: `string`, `number` or `boolean`. |
| **Required** | For a value: required, or optional with an optional **default**. A required input has no default. |
| Description | Optional, up to 200 characters, added from the menu of the row. |

An agent has at most 30 inputs. The order of the rows is the order in the node.

## A value: the node maps it

In the Agent node the setting **Inputs** holds one line `name = value` for every input that comes from a value. The value is text and may hold references: `${card.NAME}` (a field of the card, such as `${card.title}` or `${card.text}`), `${(Node name).output}`, `${(Node name).data.key}`, `${var.name}` and `${now}`. A reference is replaced when the node runs. Secrets cannot be used. Lines are checked when you save the node:

| Problem | Message |
|---|---|
| A line without `=` or a bad name | `Line 2 is not 'name = value'` |
| The same input twice | `Input 'ticket' is mapped twice` |
| A secret in a value | `${secret:NAME} cannot be an input of an agent: the value would be sent to the provider` |
| More than 30 lines | `At most 30 inputs` |

What the node does with an input when the run reaches it:

| Input | The node maps it | Result |
|---|---|---|
| required | no | the node fails: `required input 'ticket' is not mapped` |
| required | yes, and the value is empty | the node fails: `required input 'ticket' is empty` |
| optional, with a default | no | the default |
| optional, no default | no | empty text |
| optional | yes, and the reference reads a node that has not run yet (a loop, in its first round) | the default, or empty text when there is none |
| required, or any other reference that does not resolve | yes | the node fails and names the reference |
| `number` or `boolean` | yes, and the value does not fit | the node fails: `input 'n' is not a number` or `input 'n' is neither true nor false` |
| not declared | yes | the node fails: `input 'zz' is not declared by the agent` |

All of these fail with the error kind `invalid_input`, and no request goes to the model.

## An artifact input: the card

An input that comes from the **Artifact** is fixed by the agent. It has a **part**: **Title**, **Body**, **Title and body**, **Number** or **Comments** (all comments, oldest first, each with its author and time). The node shows it as a fixed line and cannot change it. A mapping line the node still has for it is ignored (it is shown with a **Remove** button). A run that has no card fails the node: `this agent needs an artifact, but the run has none`.

## The prompt decides

An input reaches the model only where a prompt contains `${input.NAME}`. An input that no prompt uses is not sent, and the editor warns: `Input card is mapped but no prompt uses it: the agent does not receive it`. This holds for inputs from the artifact too. How to bring the card into a prompt, and why the model does not otherwise know it, is in [Agents and prompts](agents-and-prompts.md).

The prompt of a node may use, besides the inputs of its agent, an input the Trigger of the same action declares.

## Example: a ticket and a card

The agent **Classify** declares the input `ticket` (a required value), `tone` (an optional value with the default `plain`) and `card` (from the artifact, part **Title**):

```text setting=agents-inputs.agent.user_prompt
Classify the ticket in one word, in a ${input.tone} tone.
Ticket: ${input.ticket}
Card: ${input.card}
```

The action has an Edit Fields node **Fetch** that sets a variable, then the Agent node **Ask**:

```text example=agents-inputs
Trigger.out -> Fetch.in
Fetch.pass -> Ask.in
Ask.pass -> Output.pass
```

```text setting=agents-inputs.Fetch.fields
ticket_text = Login fails after the update
```

```text setting=agents-inputs.Ask.inputs
ticket = ${var.ticket_text}
```

The model receives the prompt with every input filled in (`tone` is its default, `card` is the title of the card **Release plan**):

```text expected=agents-inputs-prompt
Classify the ticket in one word, in a plain tone.
Ticket: Login fails after the update
Card: Release plan
```

The step lists every input with where its value came from (`mapped`, `default`, `artifact`):

```json expected-data=agents-inputs-states step=Ask
[["ticket", "mapped", "Login fails after the update"], ["tone", "default", "plain"], ["card", "artifact", "Release plan"]]
```

Remove the line `ticket = ...` from the node and run again: the node fails with

```text expected=err-not-mapped
required input 'ticket' is not mapped
```

## Typical mistakes

| What you see | Cause and cure |
|---|---|
| `User prompt: ${input.zzz} is not a declared input (...)` when publishing | The prompt uses a name the agent does not declare. Declare the input, or fix the name. |
| The node fails `required input '...' is not mapped` | The node has no line for it. Map it, or make the input optional with a default. |
| The answer is about nothing in particular | The input is mapped but no prompt uses it. Use `${input.NAME}` in the prompt. |
| `input '...' is not declared by the agent` | The node maps a name the agent no longer declares (an input was renamed or removed). Clear the line. |
| The prompt refuses `${node.Fetch.output}` | A prompt cannot name nodes. Map the result to an input and use `${input.NAME}`. |

## Related pages

- [The Agent node](node-agent.md) and [Agents and prompts](agents-and-prompts.md).
- [Variables and references](variables-and-references.md) for what a reference may name.
