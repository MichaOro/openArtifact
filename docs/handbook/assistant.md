---
id: assistant
title: The application assistant
summary: What the assistant of the application is, where you open it, what it can read and change, and the pages of this chapter on settings, tools, writing, starting, the handbook and typical messages.
order: 1900
since: 0.1.0
tags: [assistant, chat, panel, ai helper, tools, settings, conversation]
---

# The application assistant

The **assistant** is a chat window inside OpenArtifact. You write a request in plain words ("which pipelines exist?", "add a comment to card 12", "build an action that sorts incoming mail"), and the assistant answers. To look at your installation or to change it, it uses **tools**: small functions of the application that you switched on beforehand. A tool that is off does not exist for the assistant.

The assistant is **not a pipeline agent**. An [agent](agents.md) is a part of a pipeline: a node of an action sends one request to a model during a run, with the prompts you wrote, and its answer goes to the next node. The assistant belongs to **you**, not to a pipeline. It starts when you write to it, it needs no card and no execution, it works with the tools of the settings page and it stops when it has answered. Both use the same **providers and models** ([LLM providers and models](llm-providers.md)), but the assistant has its own settings and its own fixed instructions that nobody can change in the application.

## Words of this chapter

| Word | Meaning |
|------|---------|
| Conversation, session | One chat with the assistant: your first message, its answers and everything that follows. Both words mean the same here. |
| Tool | A function the assistant may call. A tool either **reads** or **changes** something. |
| Allow writes | The switch that decides whether the tools that change something are offered at all. |
| Draft | The version of a pipeline, action definition, agent or guard that you edit. The assistant edits drafts only; **you** publish. |
| Handbook | These pages. The assistant can search and read them when you switch on two tools. |

## What the assistant does and does not do

- It **reads**: cards, comments, lanes, pipelines, action definitions, agents, guards, executions, the change history, and (when you allow it) the handbook and public GitHub repositories.
- It **changes**, only with **Allow writes** and only the tools you switched on: cards and comments, and the **drafts** of pipelines, action definitions, agents and guards.
- It **never publishes**. Whatever you write, publishing is a step you take with the normal controls.
- It **never touches credentials**: it cannot create, change, read out or delete a stored credential or token, and it refuses to write a secret in plain text into a definition.
- It **starts a pipeline** only after you confirmed it in the window, once per confirmation, and only a published version.
- **One conversation runs at a time.** While one runs, the assistant takes no other.

## The pages of this chapter

| Page | What it explains |
|------|------------------|
| [Using the assistant](assistant-use.md) | Opening the window, writing, stopping, the history of conversations and its limits. |
| [Settings of the assistant](assistant-settings.md) | Provider and model, the limits of a session, the GitHub token and saving. |
| [The tools of the assistant](assistant-tools.md) | Every tool that reads, in groups, and which are on by default (none). |
| [What the assistant may change](assistant-writes.md) | Allow writes, the draft tools, the write limit, refused secrets, how changes are recorded. |
| [Starting a pipeline from the assistant](assistant-start.md) | The confirmation, the published version and the dry-run rule. |
| [The handbook as the assistant's knowledge](assistant-handbook.md) | Search, reading a page, updating the handbook. |
| [Typical messages of the assistant](assistant-mistakes.md) | The messages you can meet, what they mean and what to do. |

## I want to ...

| I want to ... | Page and section |
|---------------|------------------|
| open the assistant and ask something | [Using the assistant](assistant-use.md), "Open and write" |
| make the assistant usable the first time | [Settings of the assistant](assistant-settings.md), "Set it up" |
| let it read my pipelines and cards | [The tools of the assistant](assistant-tools.md), "Switch tools on" |
| let it change a draft or a card | [What the assistant may change](assistant-writes.md), "Allow writes" |
| let it start a pipeline | [Starting a pipeline from the assistant](assistant-start.md), "The confirmation" |
| make it answer from the handbook | [The handbook as the assistant's knowledge](assistant-handbook.md), "Switch the handbook on" |
| see what it changed | [What the assistant may change](assistant-writes.md), "What is recorded" |
| understand a message it shows | [Typical messages of the assistant](assistant-mistakes.md) |
| stop a conversation or delete the history | [Using the assistant](assistant-use.md), "Stop" and "History" |

## Related pages

[Starting a pipeline](pipelines-starting.md) lists every way to start; [Draft, versions and publishing](pipelines-versions.md) explains what the assistant leaves to you; [REST API and MCP](api.md) is the interface for programs. The assistant itself cannot be reached from programs: it works in the application window only.
