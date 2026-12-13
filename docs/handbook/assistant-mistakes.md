---
id: assistant-mistakes
title: Typical messages of the assistant
summary: The messages you meet in the assistant window and in the answers of its tools, what each means and what to do - setup, a busy or stopped conversation, limits, refused tools, refused secrets, starts and GitHub.
order: 1970
since: 0.1.0
tags: [assistant, messages, errors, busy, limit, emergency stop, there is no tool named, write limit, confirmation, rate limit]
---

# Typical messages of the assistant

Two kinds of text appear: the **window** (the panel shows a message about the conversation) and the **answer of a tool** (the assistant reads it and usually passes it on to you). A tool refuses with a text that starts with `Error:`; the assistant sees it and may try another way, or tell you.

## In the window

| Message | Meaning and cure |
|---------|------------------|
| "The assistant has no provider and model yet." | No provider is set and there is no default. Open **Settings > Personal**, tab **Assistant** ([Settings of the assistant](assistant-settings.md)). |
| "The message was not accepted: {detail}" | The application refused the message. The detail is one of the lines below, for example a provider that cannot be used. |
| "Message too long: shorten it to send. Nothing was cut." | The message is longer than the content length, 100,000 characters by default. |
| "The assistant is busy with another conversation. Try again in a moment." | One conversation runs at a time. Wait or press **Stop** in the other one. |
| "The emergency stop is on. The assistant cannot work now." | Switch the emergency stop off first. A running conversation ends with "The emergency stop ended the conversation." |
| "The assistant reached its limit and stopped." | Requests, tokens or time of the settings are used up. Ask in smaller steps or raise the limit ([Settings of the assistant](assistant-settings.md)). |
| "The assistant was stopped." | You pressed **Stop**. |
| "The assistant could not finish: {error}" | The conversation failed. See "Provider and model errors" below. |
| "The answer was cut at the model's token limit and may be incomplete." | The model stopped writing at its own limit. Ask it to continue. |
| "This conversation no longer exists." | It was deleted (also in another tab). Start a new one. |
| "The conversation could not be loaded." / "The history could not be loaded." / "The message could not be sent." | The application did not answer. Try again; if it persists the application is not reachable. |
| "A running conversation cannot be deleted. Stop it first." | Press **Stop**, then delete. |

## Provider and model errors

The conversation uses the same providers and models as an agent. Messages such as "Provider: Model \"NAME\" is not enabled for provider \"PROVIDER\"" or "Provider: No provider is set and there is no default provider" mean the setting names something that is missing. A key that is missing is "Secret NAME does not exist" or "Secret NAME is switched off". A provider address that begins with `http` needs the box **Allow unencrypted connection (HTTP)** ("The address uses http, so the API key and every prompt travel unencrypted: ..."). Errors of the model itself (rate limits, an unknown model, a timeout) are explained on [When a request fails](llm-providers-errors.md). When the cause is unknown the panel shows "The session failed (ErrorType)" without any text that could carry a key.

## Answers of the tools

| Answer | Meaning and cure |
|--------|------------------|
| `there is no tool named NAME` | The tool is off, or it changes something and **Allow writes** is off, or the name is not a tool of the assistant. Switch it on ([The tools of the assistant](assistant-tools.md)). |
| `not_found: ...` | The card, pipeline, node, agent or guard named does not exist. Ask the assistant to list them first. |
| `no_screen_context: no page of the application answered, so there is no screen context. Ask the user what they mean instead of guessing` | No page answered `get_ui_context` (no open page of the application). Tell the assistant which card or pipeline you mean. |
| `A start needs the user's confirmation: ask the user to confirm in the window` | Press **Confirm** in the block ([Starting a pipeline from the assistant](assistant-start.md)). |
| `"NAME" has never been published: only a published version is started. ...` | Publish the pipeline yourself, then ask again. |
| `A draft is not run by the assistant: use check_graph to verify it; the user tries a draft in the editor.` | By design; try the draft in the editor. |
| `write limit: a session may make at most 30 write calls ...` | Start a new conversation ([What the assistant may change](assistant-writes.md)). |
| `at most 10 cards in one call (got N); split the call into calls of 10 cards or fewer` | The assistant splits the call. |
| `'KEY' looks like a GitHub token written in plain text and is not saved: ...` | A secret in plain text was refused. Store it in the credential store and use `${secret:NAME}`. |
| `invalid: ...; Nothing was changed` | A change to an agent or a guard is invalid; nothing was saved, the text says which field. |
| `runtime cannot be set by the assistant: ...` | These fields are yours to set in the agent's form. |
| `rate_limited` (GitHub tools) | GitHub's limit is reached. The panel says "GitHub cannot be read right now. Possible again from {time}." Assign a **GitHub token** in the settings for a higher limit. |

## HTTP statuses of the window's interface

The application window talks to the assistant with these routes; you see the statuses only in a browser's developer tools. They are not part of the interface for programs.

| Status | Text | Cause |
|--------|------|-------|
| 403 | "The assistant is only available from the application window." | The request carried a bearer token. |
| 404 | "No such session" | An unknown conversation. |
| 409 | "A session of the assistant is running already" | Another conversation runs. |
| 409 | "The session is not running" | **Stop** or **Confirm** for a conversation that has ended. |
| 409 | "The session is running: stop it first" | A delete of a running conversation. |
| 422 | "The message is empty" | A blank message. |

## Related pages

[The application assistant](assistant.md); [Using the assistant](assistant-use.md).
