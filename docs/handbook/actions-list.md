---
id: actions-list
title: The list of actions
summary: How to make, find, rename, tag and delete an action definition on the page Pipeline > Actions, how to see which pipelines and guards use it, and what the page does not offer.
order: 710
since: 0.1.0
tags: [actions page, new action, rename action, delete action, usage, tags, search]
---

# The list of actions

Every action definition has one entry on the page **Pipeline > Actions** (open **Pipeline** in the navigation; **Actions** is below it). The page lists the definitions, lets you make a new one and opens the editor for one. The same page exists for pipelines, with the same layout.

## What the page shows

The page has two tabs: **Pipeline actions** (the definitions that stages of pipelines use) and **Guard actions** (the ones that only guards run, see [Guard actions](actions-guard-actions.md)). Each definition is a card, or a row when you switch the view from **Cards** to **List**. A card shows the name, the description, the type (**Pipeline** or **Guard**), the state (**Draft** or `v3 published`, or **Draft has changes**), the number of **Nodes** and the date it was **Changed**.

- **Search.** The box **Search actions ...** looks in the name, the description and the tags, ignoring upper and lower case.
- **Filter.** The panel has the **Tags** of the Actions page (with a search over them) and the **Status**: **All**, **Published** (the published version equals the draft) or **Unpublished** (never published, or the draft has changes). Two ticked tags show only the definitions that carry both, and the status combines with them. The button shows how many are chosen; **Reset** takes the search and the filters away.
- **Tags of a card.** The first tag stands on the card, the others behind **+N**. A click on a tag shows only the definitions with that tag; a second click shows them all again. A tag in the list of **+N** does the same.
- **Order.** **Changed, newest first** is the default; the others are **Changed, oldest first**, **Name A–Z**, **Name Z–A**, **Created, newest first**, **Created, oldest first** and **Most nodes**.
- **The address.** The search, the filters and the order are part of the address of the page, so a reload, **Back** and a link keep them. The page remembers the order you chose last and starts with it when the address names none; **Reset** keeps the order. The tabs split what the filter lets through.
- **Manage tags.** The button beside **New action** opens the window **Action tags** to add, rename and delete the tags of the page.

Select a card and the panel beside it shows five tabs: **Overview**, **Graph**, **Versions**, **Changes** and **Usage**.

| Tab | What it shows |
|-----|---------------|
| Overview | Type, status, number of nodes, change date, description and all the tags (a click on one filters the list by it), with the buttons **Open** (the editor) and **Properties** (the window to change name, description, tags and type). |
| Graph | A small picture of the definition, the draft or, after **Show** in the Versions tab, a published version read-only. |
| Versions | The published versions, the button **Publish**, and for each older version **Show** and **Publish again**. See [Versions](actions-versions.md). |
| Changes | The history of changes to the definition: who changed what and through which channel. |
| Usage | Where the definition is used, see below. |

## Make an action definition

1. Press **New action** above the list. On the tab **Guard actions** the window is called **New guard action** and starts with the type **For guards**; otherwise it is **New action**.
2. Fill the window: **Name** (required, 1 to 255 characters), **Description** (at most 1000 characters; "What this action does, in a sentence or two"), **Tags** (chosen from the tags of the Actions page with **Choose tags**; see below) and **Type** (**For pipelines** or **For guards**).
3. Press **Create**. The editor opens on the new definition.

A new definition has two nodes, a **Trigger** and an **Output**, already connected: it does nothing and passes at once. Two definitions may share a name; the address of the second ends in `-2`. Tags are trimmed, a tag that differs only in case from another is dropped, a tag has at most 32 characters and a definition at most 20 tags. Each is one of the tags of the Actions page (a tag belongs to its page; the same name on the Pipelines page is another tag): **Choose tags** opens a list of the page's tags with a search field, a tick chooses one, and the chosen ones stand as chips above (the cross takes one off). The last entry of the list, **Manage tags…**, opens the window **Action tags** over this one, to add a tag (at most 32 characters, unique on the page ignoring case), rename one (click its name) or delete one; each row says how many actions carry it, and deleting a tag that actions carry asks first, naming their number. The page's tags are kept under `/api/tags/actions` of the API.

## Rename, describe, tag

Select the definition and press **Properties**. (The pencil on a card opens the editor, not this window.) The window **Edit action** has the same fields as the new-action window. A rename changes the name that the stages show and the address of the editor, and nothing else: a pipeline refers to a definition by its identity, not by its name. The type has rules of its own, see [Guard actions](actions-guard-actions.md).

## Where a definition is used

The tab **Usage** lists, under **Used by**, every place that runs the definition:

- **Stage of**: a pipeline whose stage has an action that runs it, with a link to the pipeline and the name of the stage;
- **Guard**: a guard that runs it as its own action, with a link to the guards page.

When nothing uses it, the tab says **Not used anywhere yet.** A pipeline whose published version still uses the definition is listed too, with the note `v2 published`, even if its draft no longer does: the published version still runs it.

## Delete

Select the definition and press **Delete action**. The window asks `Delete "Greet"? This cannot be undone.` and deletes the definition with all its nodes. It does not ask whether the definition is used. Every action in a stage that ran it stays in its stage, but it points to nothing now and passes without doing anything. Look at the tab **Usage** first.

## What the page does not offer

There is no button to copy a definition and none to import one from a file. To start a new definition from an old one you build it again, or you use **Publish again** inside one definition to go back to one of its own versions.

Related pages: [Actions and action definitions](actions.md), [The action editor](actions-editor.md).
