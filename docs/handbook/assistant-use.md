---
id: assistant-use
title: Using the assistant
summary: How to open the assistant window, write a request, follow its work, stop it, continue a conversation, move or dock the window and use the history of conversations with its limits.
order: 1910
since: 0.1.0
tags: [assistant, chat, panel, history, stop, conversation, dock, new conversation, tokens]
---

# Using the assistant

This page shows the window of the assistant: how to open it, what you can write, what you see while it works and how the history of conversations behaves. The settings that make it usable are on [Settings of the assistant](assistant-settings.md).

## Open and write

The main navigation of every page has an entry **Assistant** (its tooltip is "Open or close the assistant"). It opens a panel at the right edge of the page; the same entry or the button **Close assistant** closes it, and so does the key Escape. The panel does not block the page: you can keep working beside it. The sign-in page has no assistant.

- **Not set up yet.** While the assistant has no provider and model, the panel shows "The assistant has no provider and model yet." with the link "Set them in Personal settings." (see [Settings of the assistant](assistant-settings.md)).
- **Write** in the field "Ask the assistant" and press **Send**. A message may be as long as a card body or a comment: the content length, **100,000 characters** by default ([Numeric limits](references-limits.md)). A longer text is never cut: the panel says "Message too long: shorten it to send. Nothing was cut."
- **Say what you mean.** When you write "this card" or "here", the assistant may ask the page what is on your screen (the tool `get_ui_context`, see [The tools of the assistant](assistant-tools.md)). When it cannot tell, it asks you instead of guessing.
- **Working.** While it works the panel shows "Working", the tools it calls as lines (**Done** or **Failed**; open a line to see its **Arguments** and **Result**) and the tokens used by the question, "{count} tokens", with the split "in: ... out: ..." under the last answer.
- **Copy answer** copies the text of an answer.

The answer is not streamed word by word: the panel reads the stored conversation while the panel is open and shows each round of the assistant when it is written. Closing the panel does not stop the conversation; it goes on in the application.

## Stop

**Stop** (in place of **Send** while a conversation runs) ends the conversation cleanly: what was done stays, the transcript so far is stored and the panel says "The assistant was stopped." What it already changed stays as it is, so look at what it changed.

The **emergency stop** of the application (see [Starting a pipeline](pipelines-starting.md)) stops the assistant too: a running conversation ends with "The emergency stop ended the conversation.", and while it is on a new conversation is refused with "The emergency stop is on. The assistant cannot work now."

## One conversation at a time

Only one conversation runs at a time. When you send a message while another one runs, the panel shows "The assistant is busy with another conversation. Try again in a moment." (HTTP status 409). Wait for the end or press **Stop**.

## Continue, new conversation, undock

- After an answer you can write again: the message **continues the same conversation**. The assistant reads again only what **you and it said** (your messages and its answers), not the tool calls and their results. When it needs a fact again, it asks the tools again.
- **New conversation** (the plus button, shown once there is a conversation) starts a fresh one.
- The conversation you have open belongs to the **browser tab**: another tab starts empty, and the history (below) brings an older conversation back.
- **Undock** turns the panel into a floating window that you move by its title bar (**Move window**); **Dock** puts it back. On a phone the panel is the whole screen and has no undock button.

## How a conversation ends

| Mark in the history | Meaning |
|---------------------|---------|
| Running | It is working now. |
| Done | The assistant gave its answer. |
| Stopped | You pressed **Stop**, or the emergency stop ended it. |
| Failed | It could not finish: the panel says "The assistant could not finish: {error}". A conversation that was still running when the application restarted ends as Failed with "Interrupted by restart". |
| Limit | One of the **limits of a session** was reached (requests, token budget or time). The panel says "The assistant reached its limit and stopped." The assistant still writes a last answer from what it found, so read it as possibly incomplete. See [Settings of the assistant](assistant-settings.md). |

An answer that the model itself cut at its token limit ends with the note "The answer was cut at the model's token limit and may be incomplete."

## History

The clock button **History** shows the conversations, newest first, each with the start of your first message as title (cut at 60 characters) ("(no title)" when empty), its mark and its age ("just now", "3 minutes ago"). A click on a line (**Open**) shows the conversation; **Load more** shows older ones; a second click on the clock button goes back to the chat. Without any conversation the list says "No conversations yet."

- **Delete conversation: {title}** asks once more ("Confirm deleting: {title}") and then deletes that one conversation with its transcript. A running conversation cannot be deleted: "A running conversation cannot be deleted. Stop it first."
- **Clear history** deletes every finished conversation after a question ("Delete all {count} conversations? This cannot be undone."). A running conversation is kept.

What is kept, and for how long:

- **At most 50 conversations.** Starting one more removes the oldest, with its messages.
- A text of the model, of a tool or your own is kept up to **100,000 characters** by default (the content length, the standard length of a text) and a longer one ends with `[cut]`.
- The **arguments** of a tool call are kept up to 200 characters in the transcript.
- The key of the provider is masked in everything that is stored.

## Only in the window

The assistant is reachable from the application window only. A program that sends a bearer token (see [REST API and MCP](api.md)) is refused with HTTP status 403 and the text "The assistant is only available from the application window."; the assistant is not part of the REST interface for programs and not a tool of the MCP server.

## Related pages

[The application assistant](assistant.md); [Typical messages of the assistant](assistant-mistakes.md).
