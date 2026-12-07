---
id: recipes
title: Worked examples and solution recipes
summary: What a recipe is, how every recipe page is built, the list of recipes with a table from a problem to its recipe, and how to run a recipe on your own instance.
order: 2300
since: 0.1.0
tags: [recipes, examples, solutions, how to, tutorial]
---

# Worked examples and solution recipes

The pages about one node or one setting say what it does. A **recipe** goes the other way: it starts from a job you want done, names the nodes that do it and builds the whole pipeline, with every setting written out, the values it was run with and the output it gave. A recipe is the page to copy from when you know what you want and not yet which node it needs.

Every recipe was built and run by a test, from the settings printed on its page: the nodes, the connections, the text of every field and the output under the heading **Expected result** are the real ones. Where a recipe talks to a web service, the test uses a recorded answer and never the network. Where it needs a PostgreSQL database, the test starts a throwaway one.

## How a recipe is built

Every recipe has the same sections in the same order, so that you find the part you need at the same place:

| Section | What it holds |
|---------|---------------|
| **Problem** | The job, in a few sentences. |
| **Wanted result** | What exists after the run: the comment, the variable, the row. |
| **Prerequisites** | What must be there first: a card field, a secret, a database, a runner. |
| **Nodes used** | The nodes, each with the page that explains it. |
| **The pipeline** | The connections as text, `Node.port -> Node.port`. The notation is explained in [Getting started](getting-started.md) and [The text notation](graph-editor-notation.md). |
| **Full configuration** | Every setting of every node, as a block you can copy. A setting that is not named has its default. |
| **Example values** | The data the recipe was run with. |
| **Expected result** | The real output of the steps and what the card shows. |
| **When it fails** | The failures that can be expected, with the exact message and what to do. |
| **Another way** | A different solution built from the product's own features, and when it is the better one. |

## The recipes

- [A first pipeline with two stages](recipes-first-pipeline.md): two actions, an input, a result written back as a comment and as a card field.
- [Fetch JSON from an external API](recipes-external-api.md): an HTTP request with a stored key, the answer turned into variables, single values picked out.
- [Carry one JSON object through several nodes](recipes-json-between-nodes.md): build it, change it in a Code node, hand it to a second action, read values out of it.
- [Handle failures](recipes-error-paths.md): retry, an error output, a branch on the kind of failure, a fallback and a failed run that says why.
- [Read rows from PostgreSQL](recipes-postgres.md): read, process, write back and report.
- [Read GitHub issues and answer them](recipes-github-issues.md): read an issue, let an agent sort it, write a comment back.
- [An agent that looks into a repository](recipes-repository-agent.md): an agent with the GitHub MCP tool, held to reading, reads and writes a summary.
- [Several agents, each with its own job](recipes-several-agents.md): three agents in three stages hand their results on, with a Hand Over Tool and an answer format.
- [An automatic code check for a pull request](recipes-code-check.md): fetch a diff, check it against rules with an agent, write the result as a pull request comment.
- [Protect an automatic run with guards](recipes-guarded-run.md): an agent limit and two guards ask you or tell you; an interval guard as another way.

## I have this problem

| I have this problem | Recipe |
|---------------------|--------|
| I want to build a pipeline from scratch and see it run on a card | [A first pipeline with two stages](recipes-first-pipeline.md) |
| One action must hand a value to the next action | [A first pipeline with two stages](recipes-first-pipeline.md), section The pipeline |
| I want a result written on the card, as a comment or in a field | [A first pipeline with two stages](recipes-first-pipeline.md) |
| I need data from a web service that answers JSON | [Fetch JSON from an external API](recipes-external-api.md) |
| The web service wants a key, and I do not know where to put it | [Fetch JSON from an external API](recipes-external-api.md), section Full configuration |
| I have a JSON text and want one value out of it | [Fetch JSON from an external API](recipes-external-api.md) and [Carry one JSON object](recipes-json-between-nodes.md) |
| One object has to travel through several nodes and be changed on the way | [Carry one JSON object through several nodes](recipes-json-between-nodes.md) |
| A JSON object must cross from one action to another | [Carry one JSON object through several nodes](recipes-json-between-nodes.md) |
| A service is sometimes down and the pipeline should try again | [Handle failures](recipes-error-paths.md) |
| I want a different path when a node fails, depending on why | [Handle failures](recipes-error-paths.md) |
| I want a failed run to leave a message on the card | [Handle failures](recipes-error-paths.md) |
| I want to read rows from a PostgreSQL table | [Read rows from PostgreSQL](recipes-postgres.md) |
| I want to change rows in PostgreSQL from a pipeline | [Read rows from PostgreSQL](recipes-postgres.md), section Full configuration |
| I want to read GitHub issues and write an answer on them | [Read GitHub issues and answer them](recipes-github-issues.md) |
| I want a comment to GitHub only when I allowed it | [Read GitHub issues and answer them](recipes-github-issues.md), section When it fails |
| I want an agent to look into a repository and write a summary to the card | [An agent that looks into a repository](recipes-repository-agent.md) |
| I want an agent to read GitHub but never change it | [An agent that looks into a repository](recipes-repository-agent.md) |
| I want several agents in one pipeline, one after the other | [Several agents, each with its own job](recipes-several-agents.md) |
| I want one agent's result to be the input of the next agent | [Several agents, each with its own job](recipes-several-agents.md) |
| I want every pull request checked against my rules by itself | [An automatic code check for a pull request](recipes-code-check.md) |
| I want a pull request comment written by a pipeline | [An automatic code check for a pull request](recipes-code-check.md) |
| I want an unattended run to stop and ask me when an agent loops | [Protect an automatic run with guards](recipes-guarded-run.md) |
| I want to be told when an automatic run fails | [Protect an automatic run with guards](recipes-guarded-run.md) |
| A run failed and I want to know which message means what | The section **When it fails** of the recipe closest to your nodes |

## Where to go next

- [Task index](task-index.md): "I want to ..." for the whole handbook.
- [Variables and references](variables-and-references.md) and [Passing data between nodes](passing-data.md): how a value gets from one node to another.
- [When a node or an action fails](actions-failures.md) and [Failures and their kinds](execution-nodes-failures.md): the failure settings the recipes use.
