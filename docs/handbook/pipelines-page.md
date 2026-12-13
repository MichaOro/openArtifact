---
id: pipelines-page
title: The pipelines page
summary: The list of pipelines - search, order, the panel with its five tabs - and how to create, rename, tag and delete a pipeline.
order: 510
since: 0.1.0
tags: [pipelines, list, create, rename, delete, tags, search, overview, usage]
---

# The pipelines page

**Pipeline** in the navigation opens the page **Pipelines**: the list of every pipeline of the instance. You make a pipeline here, find one, see where it is used and open it in the editor. The editor itself is described in [The pipeline editor](pipelines-editor.md).

## What the list shows

Each entry is a card (or a row, when you switch the view from **Cards** to **List** in **View**) with:

- the name and the description of the pipeline,
- a **status chip**: `Draft` while nothing is published, `v3 published` while the draft equals published version 3, `Draft has changes` when the draft differs from the published version (see [Draft, versions and publishing](pipelines-versions.md)),
- the chip **Observing** or **Starts refused** when the pipeline is in the observe mode (see [Dry run and observe mode](pipelines-dry-run.md)),
- the number of nodes and the date of the last change (**Changed**).

Above the list: a search field (**Search pipelines …**; it looks at the name, the description and the tags), the button **Filter**, the order **Order** and the choice of view.

- **Filter** opens a panel with the **Tags** of the page (with a search over them) and the **Status**. Tick two tags and only the pipelines that carry both are shown. The status is **All**, **Published** (the published version equals the draft) or **Unpublished** (never published, or the draft has changes); it combines with the tags. The button shows how many are chosen, and **Reset** takes the search and the filters away.
- The orders are **Changed, newest first** (the default), **Changed, oldest first**, **Name A–Z**, **Name Z–A**, **Created, newest first**, **Created, oldest first** and **Most nodes**.
- The search, the filters and the order are part of the address of the page: a reload, **Back** and a link keep them. The page remembers the order you chose last and starts with it when the address names none; **Reset** keeps the order.
- The first tag of a pipeline stands on its card, the others behind **+N**. A click on a tag shows only the pipelines with that tag, and a second click on it shows them all again; a tag in the list of **+N** does the same.
- **Manage tags**, beside **New pipeline**, opens the window **Pipeline tags**: add, rename and delete the tags of the page.

A long list is split into pages (**Per page**); the count under the list counts what the filter lets through.

A new instance has no pipeline, and the page says "No pipelines yet. Create the first one to start designing it."

## The panel of an entry

Click an entry to open its panel. The panel has five tabs:

| Tab | What it shows |
|-----|---------------|
| **Overview** | Status, number of nodes, date of the last change, description and all the tags (a click on one filters the list by it). The buttons **Open** (the editor) and **Properties** (name, description, tags). |
| **Graph** | A small picture of the draft. After **Show** in the tab Versions it shows that published version instead, read-only, with the way back **Back to the draft**. |
| **Versions** | The published versions, **Publish**, **Show** and **Publish again**. See [Draft, versions and publishing](pipelines-versions.md). |
| **Changes** | The log of what was changed in this pipeline (created, renamed, node changed, published, discarded) and by whom. |
| **Usage** | **Used by**: the pipelines that call it with a Pipeline node (**Called by**) and the guards attached to it (**Guard**); a pipeline nobody uses says "Not used anywhere yet." Below it two counts: **Artifacts in it** (the cards that have chosen this pipeline) and **Runs** (its executions). |

The button **Open** opens the editor.

## Make a pipeline

1. Press **New pipeline**. The window **New pipeline** asks for:
   - **Name** (required, at most 255 characters, spaces at both ends are cut off),
   - **Description** (at most 1,000 characters),
   - **Tags** (at most 20). A tag is chosen, not typed: **Choose tags** opens a list of the tags of the Pipelines page with a search field; tick the ones you want, and the chosen ones stand as chips above (the cross on a chip takes it off). A tag belongs to its page, and the same name on another page is another tag. The last entry of the list, **Manage tags…**, opens the window **Pipeline tags** over this one: add a tag there (a name of at most 32 characters, unique on the page ignoring case), rename one by clicking its name, or delete one; each row says how many pipelines carry it, and deleting a tag that pipelines carry asks first, naming their number (`Epic is on 2 pipelines. Delete it and take it off them?`). A tag you add there is in the list at once; a tag you rename or delete changes in the open window too. The page's tags are kept under `/api/tags/pipelines` of the API.
2. Press **Create**. The editor opens at once.

A new pipeline holds a **Trigger** and a **Complete**, already connected. It is not published: until it is, a start runs the draft. Nothing in the pipeline is saved by a button; the editor saves every change when you make it.

Two pipelines may have the same name. The address of a pipeline (`/pipelines/NAME`) is made from its name; when another pipeline has taken it, the address gets `-2`, `-3` and so on.

There is no command that copies a pipeline. To start from an existing one, build the new pipeline from the same action definitions: the definitions are shared, only the pipeline is new (see [The nodes of a pipeline](pipelines-nodes.md)).

## Rename and describe

**Properties** in the Overview tab opens the window **Edit pipeline** with the same three fields; **Save** keeps them. A rename changes the address too, and a card, an execution or another pipeline that points at the pipeline keeps pointing at it: they hold its identity, not its name. Executions that ran before keep the old name they were started with.

## Delete

Delete a pipeline from its entry (the button **Delete pipeline**). The window asks: `Delete "NAME" with all its stages and actions? This cannot be undone.` What happens then:

- The stages, actions and connections of the pipeline and its published versions are deleted. The action definitions the actions used stay: they are separate objects.
- A card that had chosen the pipeline has no pipeline any more; the next start there asks for a new one ("Choose a pipeline first").
- A Pipeline node in another pipeline that called it is left without a pipeline: that run fails with `"NAME" has no pipeline chosen`.
- The executions that ran in it stay in the history with the name they had.

Look at the tab **Usage** first when you are not sure.

## Typical mistakes

| What you see | Cause and cure |
|--------------|----------------|
| **Create** is refused | The name is empty or longer than 255 characters, the description is longer than 1,000, there are more than 20 tags, or a tag is not one of the page's tags. Fix the field. |
| "Pipelines could not be loaded." with a retry link | The server did not answer. Press the retry link. |
| A pipeline you made is not in the list | A search text or a tag filter is still set. Clear them. |

## Limits

- At most 255 characters in a name, 1,000 in a description, 20 tags of at most 32 characters.
- There is no fixed limit on the number of pipelines.

## Related pages

- [Pipelines and the pipeline editor](pipelines.md): the words of the chapter.
- [Getting started](getting-started.md): a first pipeline in ten minutes.
