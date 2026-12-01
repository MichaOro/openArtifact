---
id: explicit-instead-of-implicit
title: Explicit instead of implicit
since: 0.1.0
---

# Explicit instead of implicit

OpenArtifact does nothing by guesswork. What something needs, it is given by name. This is the rule behind many questions of the kind "why does my agent not know that?".

## An agent only sees what its prompt holds

An agent node sends one request to a language model. The model knows the text of the prompt of that node, nothing else. It does not see the card the run works on, the comments, the other nodes or earlier runs unless the prompt contains them. To give it a value, write a reference into the prompt, for example the output of an earlier node. What is not in the prompt does not exist for the agent.

## Board tools need the card number

The board tools of the OpenArtifact MCP node (list the comments of a card, read a card, move a card) work on the card you name. There is no "current card" the tool could guess: every call that concerns one card takes its number (`12` or `#12`). If an agent should work on the card of its run, say so in the prompt and give it the number with a reference. Without the number it has to ask or it fails with a clear message.

## Why

An explicit input is visible: you can read it in the prompt or the node settings, see it in the execution history and test it. An implicit one works until it silently picks the wrong card. The cost is a little more typing; the gain is that a run always does what its definition says.
