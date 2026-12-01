---
id: explicit-instead-of-implicit
title: Explicit instead of implicit
summary: An agent only sees what its prompt holds, so name the card and its number.
order: 10
since: 0.1.0
tags: [agents, prompts]
---

# Explicit instead of implicit

A run belongs to a card, but an agent only sees what is written in its prompt. Put the card into the prompt with `${card.text}` and give board tools the card number, for example `artifact="${card.number}"`.