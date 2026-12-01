---
id: handbook
title: About this handbook
since: 0.1.0
---

# About this handbook

This is the handbook of OpenArtifact. It ships inside the application, so the assistant (and the tools `search_docs` and `read_doc`) read the chapters of the version that is running.

## How a chapter is written

Every chapter is one Markdown file in this folder. It starts with a front matter block:

- `id`: the short, stable name the tools use (`read_doc` takes it).
- `title`: the heading a person sees.
- `since`: the application version in which what the chapter describes first exists (for example `0.1.0`).
- `until`: optional, the version in which it stops to apply.

A chapter whose `since` is higher than the running version is marked "not available in this version". Then an update is worth suggesting.

## The chapters

The chapters are written in the handbook project of the board (epic #240). Until they are there, this folder holds this page and one chapter on a rule that explains much of the application: [explicit instead of implicit](explicit-instead-of-implicit.md).
