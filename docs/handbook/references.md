---
id: references
title: Technical references and glossary
summary: The lookup pages of the handbook, the index of node kinds, the index of features, the glossary and the search words, and the reference pages for limits, settings areas and formats.
order: 2500
since: 0.1.0
tags: [reference, lookup, glossary, index, limits, settings, formats, search words, chapter]
---

# Technical references and glossary

The other chapters explain how to do things. This chapter is for looking things up: a table that is complete, a word that you do not know, a number you need, a setting you cannot find. Nothing here is new behaviour; every row points to the page that explains the thing. Several tables are checked against the application by tests, so that they fail when the application changes.

## The words of this chapter

| Word | What it is |
|------|-----------|
| Lookup page | A page that is a table of pointers: kinds of node, features, words, search words. |
| Node kind | The sort of a node, for example `if` or `agent`. The editor shows a label for it and the application stores the kind. |
| Limit | A number the application holds to: a size, a count, a time or a range of a setting. |
| Settings area | A page, tab or section of **Settings**, or an environment variable of the operator. |

## The pages of this chapter

- [Numeric limits](references-limits.md): the limits of data, pipelines, runs, stored data, the board, the API and access, each with its page.
- [Numeric limits of nodes, tools, agents and guards](references-limits-nodes.md): the limits of single kinds of node, tools, agents, guards and the assistant.
- [Settings areas](references-settings.md): the pages and tabs of **Settings** with every field, and the settings of the operator.
- [Formats and notation](references-formats.md): the text notation of pipelines, the syntax of a reference and the JSON shapes in short.
- [Index of node kinds](lookup/lookup-node-index.md): every kind of node with its label, stored kind, menu group, where it may be used and its page.
- [Index of features](lookup/lookup-feature-index.md): the pages, areas and concepts of the application and the pages that explain them.
- [Glossary](lookup/lookup-glossary.md): the words of the handbook with a short definition each.
- [Search words and other names](lookup/lookup-search-words.md): the names you may know from other tools, and what the handbook calls the thing.

## I want to ...

| I want to ... | Page and section |
|---------------|------------------|
| Find the page of a node I see on a canvas | [Index of node kinds](lookup/lookup-node-index.md) |
| Know where a node may be used | [Index of node kinds](lookup/lookup-node-index.md), column **Used in** |
| Find the page about a screen or a function of the application | [Index of features](lookup/lookup-feature-index.md) |
| Learn what a word of the handbook means | [Glossary](lookup/lookup-glossary.md) |
| Look for something under a name from another tool (job, cron, webhook, API key, LLM) | [Search words and other names](lookup/lookup-search-words.md) |
| See whether the product has a schedule or a webhook | [Search words and other names](lookup/lookup-search-words.md), the rows **schedule** and **webhook** |
| Find a size, a count or a time limit | [Numeric limits](references-limits.md) and [Numeric limits of nodes, tools, agents and guards](references-limits-nodes.md) |
| Find where a setting is | [Settings areas](references-settings.md) |
| Know which setting only the operator has | [Settings areas](references-settings.md), section "Settings of the operator" |
| Write a pipeline as text | [Formats and notation](references-formats.md), section "The text notation of a pipeline" |
| Look up the syntax of a reference | [Formats and notation](references-formats.md), section "The syntax of a reference" |
| See the shape of the result of a Code node | [Formats and notation](references-formats.md), section "The JSON shapes" |
| Find a task by what I want to do | [Task index](task-index.md) |
| Find an error message | [Index of messages](troubleshooting-messages.md) |

## Not in this chapter

How the application is operated (installation, backup, update, the runner, monitoring from outside) belongs to the chapter about operation, which has its own pages. The worked examples are in [Worked examples and solution recipes](recipes.md).

## Related pages

[Task index](task-index.md), [Troubleshooting](troubleshooting.md), [Getting started](getting-started.md).
