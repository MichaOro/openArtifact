---
id: troubleshooting
title: Troubleshooting
summary: The entry point for a user who has a problem and does not know where to look; it starts from what you see and leads to the cause and the page that has the cure.
order: 2400
since: 0.1.0
tags: [troubleshooting, problem, error, symptom, help, where to look]
---

# Troubleshooting

The other chapters end with their own tables of typical mistakes. This chapter does not repeat them. It is for the moment when something does not work and you do not know which chapter to open. You start from what you **see** (a button that does nothing, a run that ends red, a value that is empty), and the chapter leads you to the likely cause and to the page that explains the cure in full.

## The words of this chapter

- **Symptom**: what you see or read. A symptom is not the cause; one symptom can have several.
- **Reason**: the sentence a failed step shows, for people. It names the setting or the reference that went wrong.
- **Error kind** (`error_kind`): one keyword that says what sort of failure it was, for example `invalid_input` or `unavailable`. The reason changes with the wording; the kind does not ([Failures and their kinds](execution-nodes-failures.md)).
- **Step**: what one node left behind when the run went through it. The steps of a run are its trace ([Following a failure](execution-trace-find.md)).
- **Dry run**: a start that runs everything that reads and skips everything that writes ([Dry run and observe mode](pipelines-dry-run.md)).

## The pages of this chapter

- [Diagnosing a problem](troubleshooting-diagnose.md): the order in which to look, how to read a failure, how to repeat it with a dry run, how to narrow it down, and what to collect before you ask for help.
- [The pipeline does not start](troubleshooting-starting.md): a grey button, a refused start, a start that stays queued, a run that began and did nothing.
- [A run fails, stops or hangs](troubleshooting-runs.md): red runs, limits, stopped and interrupted runs, runs that last too long.
- [A value is empty, wrong or missing](troubleshooting-data.md): references, JSON that arrives as text, cut values, missing files.
- [An agent does not do what it should](troubleshooting-agents.md): the agent does nothing, loops, calls no tool, or the model server refuses.
- [The editor will not connect, publish or keep a change](troubleshooting-editor.md): refused connections, publishing, lost changes.
- [A call to the outside fails](troubleshooting-connections.md): HTTP, GitHub, Postgres, the Code node and the guard of outgoing requests.
- [Index of messages](troubleshooting-messages.md): the most common messages of the application, each with its page.

## I want to ...

| I want to ... | Page and section |
|---------------|------------------|
| Find out why a run failed | [Diagnosing a problem](troubleshooting-diagnose.md), "Look in this order" |
| Understand a reason and an error kind | [Diagnosing a problem](troubleshooting-diagnose.md), "Read a failure" |
| Repeat a problem without writing anything | [Diagnosing a problem](troubleshooting-diagnose.md), "Repeat it with a dry run" |
| Know why the start button does nothing | [The pipeline does not start](troubleshooting-starting.md), "The button is grey" |
| Know why a run stays queued | [The pipeline does not start](troubleshooting-starting.md), "The run stays queued" |
| Know why a run takes so long | [A run fails, stops or hangs](troubleshooting-runs.md), "The run lasts too long" |
| Find out why a reference is empty | [A value is empty, wrong or missing](troubleshooting-data.md), "A reference fails" |
| Find out why JSON is a text | [A value is empty, wrong or missing](troubleshooting-data.md), "JSON arrives as text" |
| Find out why an agent did nothing | [An agent does not do what it should](troubleshooting-agents.md), "The agent did nothing" |
| Find out why a connection is refused | [The editor will not connect, publish or keep a change](troubleshooting-editor.md), "A connection is refused" |
| Find out why an address is not allowed | [A call to the outside fails](troubleshooting-connections.md), "The address is not allowed" |
| Look up a message I read | [Index of messages](troubleshooting-messages.md) |
| Know what to write down before I ask someone | [Diagnosing a problem](troubleshooting-diagnose.md), "What to collect" |

## Related pages

- [Getting started](getting-started.md), section "When it does not work": the six first checks.
- [Messages and limits of executions](executions-mistakes.md) and [Pipeline messages and limits](pipelines-mistakes.md): the full tables of the chapters.
