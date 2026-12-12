---
id: board-and-cards
title: Board and cards
summary: How the board is built from lanes and cards, and what a card has - number, status, labels, a pin, a parent and children - and how to search, archive and read the history of a card.
order: 4
since: 0.1.0
tags: [board, lanes, cards, artifacts, status, labels, pin, watch, parent, children, search, archive, history]
---

# Board and cards

The **Board** is the first page of the application: lanes side by side, cards in the lanes. A card is an **artifact**, the unit of work that you move and that pipelines process. This page explains what you can do with lanes and cards without a pipeline. Pipelines are in [Getting started](getting-started.md).

## Lanes

A new instance has three lanes: Backlog, In Progress and Done. A lane is only a place for cards; by itself it means nothing to the application (see "Progress of a parent" below for how a lane can be given a meaning).

- **Add lane** is in the strip above the lanes. A board has at most 12 lanes, a lane title has at most 40 characters and no two lanes have the same title.
- **Rename** a lane from its menu. The lane keeps its identity: names are what you and the tools use, and a rename breaks nothing.
- **Delete** a lane from its menu. A lane can only be deleted when it holds no cards (archived cards count), and the last lane cannot be deleted. The message is "A lane can only be deleted when it contains no artifacts."
- **Reorganize lanes** is in the board options menu (the button with three dots at the right of the strip). While it is on, every lane shows a handle; drag a lane by its handle. The order is saved at once.
- **Collapse** a lane to a narrow strip of small number icons. That changes the view only; no card moves.
- A card that is made without naming a lane goes into the **first** lane.

Move a card by dragging it to another lane or to another place in its lane. A card that a run is working on cannot be moved (see "While a run works on a card").

## The card

| Part | What it is |
|------|-----------|
| Number | Given when the card is made. Permanent: it is never given to another card, not even after the card is deleted. |
| Title | Required, at most 255 characters. |
| Body | Optional text, Markdown, up to the content length (100,000 characters by default, [Numeric limits](references-limits.md)). |
| Lane | Where the card stands. |
| Status | One value from a list you define. Every card has exactly one. |
| Labels | Any number of names you define. |
| Pin | Whether the card stands at the top of its lane. |
| Parent | At most one other card the card belongs to. |
| Fields | Fields you define for every card (**Artifact fields** in the board options menu). Pipelines read them as `${card.NAME}`. |

Open a card by clicking it. The window has three tabs: **Details**, **Comments** and **History**. The footer has **Start processing**, which starts a pipeline on the card (see [Getting started](getting-started.md)). Pipelines read the title, the body, the number and the fields of the card through references: see [Variables and references](variables-and-references.md).

## Status

Every card has one status. A new instance has one value, `Open`, and a new card gets the default value. You add values in the board settings and choose which one is the default. The application attaches no meaning to a status: `Open` and `Closed`, `Must have` and `Nice to have` are the same to it. The title of the field is `Status` until you rename it in the board settings. A status in use by a card cannot be deleted, and neither can the default value.

Change the status of a card in its window (the entry named after the field). A status is not a lane: a card moves between lanes and changes its status independently.

## Labels

A label is a name you define once and put on cards. A card can have any number of labels; a label is at most 24 characters and a board has at most 100 of them. Define labels in the board settings and put them on a card in its window (the entry **Labels**). A label that has not been defined is refused: it is never made by naming it on a card.

A label is not a mark. A **mark** is a chip that a card rule draws on a card; it is worked out when the card is read and stored nowhere. A label is stored on the card.

## Board settings

The board options menu has **Settings**. The window has five areas: the rules of the board and of the lanes, the status values, the labels, the sorting of the lanes and what the header of a lane shows. Rules say: when a condition holds for a card (its time in a lane, its title, its status, its labels and more), then do something with it: draw a mark or a colour, set a status or labels, move it, archive it or delete an archived one. Add the action **Notify** to a rule that archives, deletes, moves or sets the status or labels of cards, and every card the rule is executed on shows a short green box, "Rule "Name" was executed" (an unnamed rule is called by its place in the list, *Rule 2*), that opens the card when you click it; the box does not say what the rule did. Rules are the place for anything that should happen to cards by itself. See [Card rules](automation-card-rules.md) and [Retention rules](automation-retention.md).

## Pin

Pin a card in its window (**Pin card**) and it stands above every unpinned card of its lane, whatever the sorting of the lane is. Pinned cards keep their own order among themselves. A pinned card that is moved to another lane stays pinned. **Unpin card** takes it back to the top of the part that is not pinned.

A pinned card shows a small pin in its top right corner. Click the pin to unpin the card; the click does not open it.

## Watch

Watch a card in its window (**Watch card**) and choose what you want to be told about: a run that ended, a lane, a state, a title, a description, labels, a parent or a field that changed, a comment, archiving, pinning, a guard that acted. What you change yourself in the browser is not reported. A watched card shows a bookmark in its top right corner. Click the bookmark and a small window opens next to it with the same choices: **Save** keeps them, **Stop watching** ends the watch and the bookmark goes at once. The click does not open the card.

## The icons in the corner of a card

The top right corner of a card holds its icons in one row, from left to right: the buttons that an extension adds, the bookmark of a watched card, the pin of a pinned card and the bin. A card shows only the icons it has, with no gaps. The bin appears when the mouse is over the card or the card has the keyboard focus; then the bookmark and the pin move one place to the left. On a touch screen the bin is always shown.

## Parent and children

A card can have one parent, and a card can have any number of children. The parent is set in the window of the child (the entry **Parent**, a search by number or title). A card cannot be the child of one of its own children or grandchildren: the server refuses it with 422 and the message "The parent must not be a descendant of this artifact". When a parent is deleted, its children stay and lose their parent.

By default every card stands in its own lane (**Settings > Personal > Display**, **Board view**: Classic). With the view **Grouped**, a card whose parent is on the board is drawn as a row in an accordion under its parent instead; the lane and the data of the card do not change. A parent shows its progress, the number and a bar of how many of its children are done (**Parent progress** in the same place chooses between the two). A child counts as **done** only when its lane **means** done. A lane means something when a rule of the lane has the action **Lane meaning** with the value Done (the rule can have no condition, so that it holds for every card of the lane). The lane called Done of a new instance has no meaning, so children in it are not counted until you give it one. An archived child counts as it did when it was archived.

## Search

The field above the lanes finds cards by **title and number**, never by their body. Case and accents are ignored, and every word you type must be in the title. A number with a hash sign in front of it keeps only the card with that number. A number without the hash sign, such as `154`, keeps that card and every card whose title contains those digits. Cards that do not match are hidden, a lane shows how many of its cards match, and the field is cleared with Escape or the cross. The search works in the browser on the cards the board has loaded; it is not a search of the body or of the comments.

## Archive

**Archive** (in the window of the card, or by a rule) takes a card off the board without deleting it. The archive is read-only: an archived card cannot be changed, commented or run (the answer is 409 `archived`). Show the archive from the board options menu (**Show archive**). **Remove from archive** puts the card back at the top of the lane it came from.

The archive is a list with the bar of the management pages: a search, **Filter**, the order and **Reset**. The search finds a card by its number (a number with a leading hash sign finds only that card; plain digits find that card first, then the cards with the digits in the title) and by words in its title and text. **Filter** chooses by the lane a card was archived from (**Lane deleted** for a lane that is gone), when it was archived (**Last day**, **7 days**, **30 days** or a **Custom range** of two days), its status, its labels (a card must carry every label ticked), whether it has a parent or children, whether it has open questions, and its pipeline and then a stage of that pipeline. Every filter narrows the list further. Clicking a label of a card filters by it; clicking it again takes it off. The order is the day of archiving, the title, the day of creation or the number, each in both directions; the archive opens with the newest archived first and remembers the order you chose last. When the filters find nothing, the list says so and offers **Reset filters**.

The address of the page holds the archive and its filter, so a reload, a link and **Back** show the same list. Every archived card is in the list, however many there are; it is read one page at a time. The children of an archived card stay on the board and keep their parent. A card that a run is working on cannot be archived.

## History

The **History** tab of a card is one timeline, newest first. It holds what was done to the card (created in a lane, moved, renamed, a status or a label changed, a parent set, pinned, archived and taken out of the archive) and who did it, and the executions of the card with a row each. The filter shows everything, only executions, only changes or only comments. At most 500 entries are kept for a card. An execution row opens the steps of that execution: see [Getting started](getting-started.md).

## While a run works on a card

A card that a run is working on is locked. Its lane, its parent and its pipeline cannot be changed, it cannot be archived and it cannot be deleted; the answer of the application is 409. Its title and its body can still be edited. **Stop processing** ends the run and unlocks the card.
