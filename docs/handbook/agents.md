---
id: agents
title: Agents and artificial intelligence
summary: What an agent is (a saved prompt for a language model, run by an Agent node), the words of the chapter, which pages explain the definition, the node, the inputs, the answer, the loop, the run and external agents, and where to look first.
order: 1100
since: 0.1.0
tags: [agent, agent node, prompt, model, tools, chapter]
---

# Agents and artificial intelligence

An **agent** is a prompt for a language model that you write once, name and publish. An **Agent node** in an action runs it: the model is asked, it may call **tools** to look something up or to do something, and its answer becomes the output of the node. That is all an agent is in OpenArtifact. It has no memory between runs, it does not work by itself, and it does nothing a run did not start.

An agent is one of the execution nodes of an action ([The action editor](actions-editor.md)), and the node is the only way to run it. Two things look alike and are not the same: the agents of this chapter run inside a pipeline on a card, while the **assistant** of the application is a chat panel that helps you work with the application itself and has its own chapter.

## The words of this chapter

| Word | What it is |
|------|-----------|
| Agent | The reusable definition: a user prompt, an optional system prompt, the inputs it declares, the model and limits, an answer format. It has versions. Managed under **Pipeline > Agents**. |
| Agent node | One use of an agent in one action. It says which agent, gives the inputs their values, and may override settings. |
| Prompt | The text the model receives. The **user prompt** is the task; the **system prompt** is the standing instruction (role, rules). |
| Input | A named value the agent declares and its prompt uses as `${input.NAME}`. |
| Provider and model | Where the request goes and which model answers ([LLM providers and models](llm-providers.md)). |
| Tool | A node attached to the **Tools** port of the Agent node that the model may call. The kinds of tools are the subject of a later chapter. |
| Answer | The final text of the model, or, with an **answer format**, a checked document with fields. |
| Draft and version | You edit the draft; **Publish** freezes it as a numbered version. A node always runs the newest published version. |
| Runtime | Where the agent runs: **OpenArtifact** itself (the internal runtime) or a coding-agent CLI (Claude Code, OpenCode) in a runner job. |

## The pages of this chapter

- [The agents page and the agent editor](agents-definitions.md): the list, creating an agent, the editor, draft, publish, versions, active, where it is used, deleting.
- [The Agent node](node-agent.md): the settings of the node, its ports, what it overrides, what it leaves for later nodes.
- [Inputs of an agent](agents-inputs.md): declaring inputs, where a value comes from, the mapping in the node, the messages when it does not fit.
- [The answer of an agent](agents-answer.md): output and data, the answer format, long answers as files, and what an agent cannot do (ask a person).
- [The loop of an agent](agents-loop.md): rounds and tool calls, what ends the loop, the limits and their error kinds.
- [What the execution shows of an agent](agents-run.md): the step, the prompts as sent, the rounds, the tokens, the tool nodes in the flow.
- [External coding agents](agents-external.md): Claude Code and OpenCode in a runner job, and how far this goes.
- [The target of a branch](agents-external-target.md): the branch the work goes back to, the difference the agent can read, and how far apart the two are.
- [External agents through your own gateway](agents-external-gateway.md): run Claude Code or OpenCode through a gateway such as LiteLLM, with your own keys or through a provider that OpenArtifact keeps, and what a step shows of the relay.
- [Agent messages and limits](agents-mistakes.md): the messages with their cures, the limits.

Older pages go deeper into two things: [Agents and prompts](agents-and-prompts.md) (the card in the prompt, the tools by number, reading a run) and [Catching a lazy agent](lazy-agent.md) (checking that an agent really worked). The short rule behind both is [Explicit instead of implicit](explicit-instead-of-implicit.md): an agent sees only what its prompt holds.

## I want to ...

| I want to ... | Page and section |
|---------------|------------------|
| Make an agent and let a pipeline run it | [The agents page and the agent editor](agents-definitions.md), then [The Agent node](node-agent.md) |
| Give the agent the text of the card | [Inputs of an agent](agents-inputs.md), and [Agents and prompts](agents-and-prompts.md), section "Bring the card into the prompt" |
| Change the prompt without changing the pipeline | [The agents page and the agent editor](agents-definitions.md), section "Draft, publish and versions" |
| Use another model for one node | [The Agent node](node-agent.md), section "Overrides", and [Models and how one is chosen](llm-providers-models.md) |
| Get a yes or no, a verdict or a list from the agent instead of text | [The answer of an agent](agents-answer.md), section "An answer format" |
| Use a long answer in a later node | [The answer of an agent](agents-answer.md), section "A long answer is a file" |
| Stop an agent that runs too long or too far | [The loop of an agent](agents-loop.md), section "What ends the loop" |
| See what the agent was really sent and did | [What the execution shows of an agent](agents-run.md) |
| Let an agent change the files of a repository | [External coding agents](agents-external.md) |
| Understand a message of a failed Agent node | [Agent messages and limits](agents-mistakes.md) |

## What this chapter does not cover

- The tools an agent can use, their settings and what they can reach: a later chapter. Here a tool is only "a node on the Tools port".
- Provider keys and credentials: [LLM providers and models](llm-providers.md) says what a provider needs; the credentials have their own chapter.
- Guards that judge the health of a long run: their own chapter.
- The trace of an execution as a whole: a later chapter. This chapter shows only what the step of an Agent node holds.
