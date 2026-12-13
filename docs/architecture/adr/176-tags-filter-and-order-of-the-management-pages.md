# ADR-176: Tags, filter and order of the management pages

**Status:** Accepted  
**Date:** 2026-12-12  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-069](069-management-pages.md) (the tags of pipelines and actions become tags of a pool per page; agents and guards get tags; the four lists are filtered and ordered on the server)  
**Amended by:** [ADR-180](180-the-archive-is-filtered-ordered-and-paged-on-the-server.md) (more kinds of filter; the archive uses the list bar); addendum 1 (the building blocks in the browser, card #634); addendum 2 (the four pages, card #635)  
**Implemented in:** (addendum 2) `static/js/components/management-page.js`, `management-list-model.js`, `static/js/agents/list-page.js`, `agents/api.js`, `static/js/guards/library-page.js`, `guards/editor-window.js`, `guards/model.js`, `static/js/editor/list.js`, `editor/api.js`, `templates/components/tags_modal.html` (`manage_tags_button`), `templates/agents.html`, `guards.html`, `graph_list.html`, `ui/forms/agent.yaml`, `static/css/management.css`, `editor.css`; (addendum 1) `static/js/components/page-tags.js`, `page-tags-model.js`, `checklist.js`, `tag-choice.js`, `tag-manager.js`, `tag-chips.js`, `list-filter-model.js`, `list-filter-bar.js`, `form-widgets.js` (`tags`), `templates/components/tags_modal.html`, `ui/forms/pipeline.yaml`, `ui/forms/action.yaml`, `openartifact/ui/forms.py`; migration `0107` (`page_tags`, `page_tag_links`), `openartifact/models/tags.py`, `openartifact/page_tags/` (`schemas.py`, `service.py`, `listing.py`), `openartifact/api/page_tags.py` (`/api/tags/{page}`, `/api/v1/tags/{page}`), `openartifact/http_routes.py` (router `page-tags`), `openartifact/api/graphs.py`, `openartifact/api/agents.py`, `openartifact/api/guards.py`, `openartifact/agents/service.py`, `openartifact/guards/service.py`, `openartifact/graph/schemas.py`, `openartifact/graph/repository.py`, `openartifact/api/mcp.py` (`list_agents`, `list_guards`), `openartifact/assistant/tools_definitions.py` (`list_agents`, `list_guards`), `openartifact/assistant/tools_graphs.py` (`list_graphs`)  
**Affected chapters:** [API reference](../../guides/api-reference.md), [UI catalog](../../guides/ui-catalog.md), handbook pages *Pipelines page*, *Actions list*, *The agents page and the agent editor*, *The guard editor*, *API reference*, *MCP tools*

## 1. Context

With 50, 100 or 1000 agents, guards, pipelines or actions a management page must find what one looks for quickly, for example every agent with
the tag "Anthropic" that is not published, the last changed first (card #572). Until now only pipelines and actions had tags: a JSON list on the
graph (`graphs.tags`, migration 0056, ADR-069), typed as text separated by commas, filtered by one tag. Agents and guards had none, and every page
sorted and searched in the browser. The owner decided (card #572):

1. A tag belongs to **one management page**. Agents, guards, pipelines and actions each have their own tags; "Agentic" on two pages is made on each.
   Nothing links tags of two pages. The labels of the cards (ADR-098) are something else.
2. A tag is **chosen, not typed**: it is given and taken in the window that makes or changes an element, from the tags of its page.
3. The tags are **made and kept per page**.
4. Several tags in the filter are combined by **AND**, like the filters of the archive (#586), and with the status as well.
5. The status filter is **All, Published, Unpublished**; the orders are by name, by creation and by the last change. There is no order by status.

This ADR is step 1 of 3 of card #572 (card #633): the data, the API and the lists on the server. The windows, the filter bar and the management of
the tags in the browser are the steps 2 and 3.

## 2. Decision

### 2.1 Data: one pool table with the page, one table of links

- **`page_tags`** (`id`, `page`, `name`, `created_at`): `page` is `agents`, `guards`, `pipelines` or `actions` (a check). The name is unique per page
  ignoring case: a unique index on `(page, name)` with `name` in `NOCASE` (as `card_labels.name` and `agents.name`), and the service compares with
  `casefold`, which also folds letters beyond ASCII that `NOCASE` does not.
- **`page_tag_links`** (`id`, `tag_id`, `agent_id`, `guard_id`, `graph_id`, `position`): one row per element and tag. Exactly one of the three
  element columns is set (check `ck_page_tag_links_one_element`), each a **foreign key that cascades**, as `tag_id` does. `position` keeps the order
  in which the tags were given (the first is the one a card shows, card #572 decision 4).
- Both tables are **visible data** (`VISIBLE_TABLES` of the data storage, ADR-084): no rule of the storage cleans them; a tag goes only when
  the user deletes it, a link with its element or its tag.

Why this shape and not another:
- **One pool table with a page column**, not four tables: the four pools have the same rules, so one service and one router serve them; a fifth
  page would be one more value of the check.
- **Three foreign key columns, not one `element_id` without a key:** an element lives in one of three tables (`agents`, `guard_definitions`,
  `graphs`; pipelines and actions are both graphs). With real keys a deleted element takes its links along in the database (SQLite with
  `foreign_keys=ON`), so no deletion path of the application (the API, MCP, the assistant, the maintenance) has to remember it, and the number of
  uses of a tag is never wrong. One column without a key would have needed a clean-up at every one of those paths.
- **Two new tables, no rebuild:** the migration rebuilds nothing, so the guard views are no obstacle (it is still tested with them installed).
- That a tag of the pipelines page is only given to a pipeline is the rule of the service (`assign` resolves names in the pool of the element's page);
  the database cannot say it across two tables.

### 2.2 `graphs.tags` stays, as a copy the service keeps

The graph API has always returned `tags`, the change log of a graph (ADR-126) compares it, the assistant's `list_graphs` and the search `q` read it.
Removing the column would mean a rebuild of `graphs`, the table that most others point at, for no gain to a reader. So the column **stays**, and it
is no longer a truth of its own: it is a **copy of the links** in their order, written only by `page_tags.service` (`assign` when an element's tags
are set, and the rename and the deletion of a tag for every graph that carries it). The links are the one truth. Every reader stays as it was, and
the downgrade has the list at hand. Agents and guards have no such column: their reads take the names from the links (`tags_of`).

### 2.3 The migration carries the tags of pipelines and actions over

Migration `0107` makes the tables and, for every graph, turns its list into tags of the pool of its page and links, in the old order. A name that
two graphs of one page spell differently ("Epic", "epic") is one tag, spelt as the **oldest** graph spelt it; the list of every graph is written again
with the pool's spelling, without moving `updated_at` (the order *Changed* of the pages stays). A value that is no JSON list of texts (which no
version of the code wrote, and which the code could not read) becomes `[]`. The limit of 500 per page is not applied to what is carried over: no
tag is dropped. The **downgrade** writes `graphs.tags` of every graph from its links (so what changed after the upgrade is kept) and drops both
tables; the tags of agents and guards are lost, since the code of before has no place for them.

### 2.4 Rules and the API of the pools

`/api/tags/{page}` for the browser and `/api/v1/tags/{page}` for integrations (one router, `build_page_tags_router`); a tag in a path is named by
its name or its id. A separate prefix, not `/api/agents/tags`, because `/api/agents/{ref}` takes a name and an agent may be called "tags".

| Route | What it does |
|-------|--------------|
| `GET /api/tags/{page}` | `{page, tags, max_tags}`; each tag `id`, `name`, `used_by` (how many elements carry it), `created_at`; by name ignoring case |
| `POST /api/tags/{page}` | `{"name"}`: trimmed, inner spaces made one, 1 to 32 characters, no control characters (422); a name the page has, ignoring case: 409; 500 on the page: 422. `201`, the page's tags |
| `PATCH /api/tags/{page}/{tag}` | `{"name"}`, the same rules; another case of its own name is allowed. The elements carry it under the new name |
| `DELETE /api/tags/{page}/{tag}` | While elements carry it: **409** `code: tag_in_use` with `used_by`, unless `?confirm=true`; then it is taken off them. Answers the page's tags and `removed_from` |

The deletion asks first, as the deletion of a card label does (ADR-098): the answer says how many elements would lose the tag, the browser asks
the user and sends `confirm=true`. A rename and a deletion are a change of the **pool**, not of the elements: no element's `updated_at` moves and
no entry is written to their change logs.

### 2.5 An element's tags

`tags` is a field of creating and changing an agent (`POST`/`PATCH /api/agents`), a guard (`POST /api/guards`, `PATCH` with
`GuardDefinitionUpdate`), a pipeline and an action (`POST`/`PATCH /api/pipelines|actions`), on `/api` and `/api/v1` alike. It is the whole set
the element carries from then on (`[]` takes every tag off; left out: unchanged). The names are tidied as before (trimmed, a repeat in another case
dropped, at most 32 characters, at most 20 tags) and then looked up **by name, ignoring case**, in the pool of the element's page; a name the page
has no tag of is **422** with `code: unknown_tag` and every such name in the message ("The agents page has no tag 'Budget': a tag is chosen from
the page's tags, make it there first"), and nothing is changed. The answer gives the pool's spelling, in the order given. Ids are not taken here: a
tag name is at most 32 characters and the window chooses by name.

- The tags of an element are **its own, not part of a draft or a version**: they do not make `draft_changed` true and a publication does not copy
  them, for agents, guards and graphs alike. A changed set of tags is a change of the element: `updated_at` moves and the change log has
  `settings_changed` with the field `tags` (as pipelines and actions had).
- The **assistant's tools that write** do not set tags: `create_graph` makes a graph without tags, `set_guard_draft` takes the fields of the draft,
  and tags are not one of them (`GuardDefinitionWrite` is unchanged).

### 2.6 The four lists, filtered and ordered on the server

`GET /api/agents`, `/api/guards`, `/api/pipelines`, `/api/actions` (and `/api/v1/agents`, `/api/v1/guards`) take, besides what they took:

- **`tag`**, repeatable: an element is kept when it carries **every** tag given (AND, decision 4), compared ignoring case. A name the page has no
  tag of keeps nothing (a link to a deleted tag shows an empty list, not an error). At most 20, each at most 32 characters (422).
- **`status`**: `published` or `unpublished`, combined with the rest by AND.
- **`q`**: the text is in the name, the description or a tag, ignoring case (what pipelines and actions had; agents and guards get it too).
  Agents and guards also look where their pages searched before (addendum 3, decision 1).
- **`sort`**: `name` (A to Z, ignoring case), `name_desc`, `created` (newest first), `created_asc`, `changed` (the last changed first),
  `changed_asc`; the guards also `used` (attached in the most places first, the page's order until now), pipelines and actions also `nodes` (the
  most nodes first, the page's order until now). A tie is ordered by name. **Without `sort` each list keeps the order it always had** (agents and
  guards by name, pipelines and actions the last changed first), so the pages of today, which order in the browser, see no difference.

The rule is one module (`page_tags/listing.py`, `apply`), used by the four routes and by the tools. The lists are read whole and filtered in the
application, as they were: a page has at most some hundreds of elements (at most 500 agents and 1000 guards), and the status of a graph comes
from comparing its draft with its published version, which the list computes anyway.

**The status, one definition for all four:** an element is **published** when it has a published version and its draft equals it
(`published_number` is set and `draft_changed` is false); otherwise it is **unpublished**: never published, or the draft has changes. The four keep
these two fields already, with one difference this rule covers: an agent says `draft_changed: true` while nothing is published, a guard and a graph
say `false`; the number decides that case for all of them (`listing.is_published`). No new field is added to the answers: the pages show the
status as they do today.

### 2.7 MCP and the assistant

Where a list already exists as a tool it takes the same filter; no tool is added. MCP `list_agents` and `list_guards` take `tags` (a list, every one),
`status` and `sort`; the assistant's `list_agents`, `list_guards` and `list_graphs` take the same arguments and answer `tags` for every element. A
wrong value is a refusal that says what is expected. `q` is not offered to the tools (they had no search; a model reads the list).

## 3. Consequences

- **Until step 2 the browser has no place to make a tag.** The window of a pipeline or an action still takes tags as text separated by commas; a
  name that is not one of the page's tags is refused in the window with the message of 2.5 (no silent failure), and the tags are made through the
  API. Tags that existed before are carried over, so editing an element with its old tags works as before. Step 2 replaces the text field by the
  choice from the page's tags and adds the management of the tags to each page.
- The lists answer the same fields as before plus `tags` on agents and guards; nothing was removed. A request without the new parameters gets
  what it got before.
- `graphs.tags` must never be written by other code than `page_tags.service`; the model says so. A later migration may drop the column once nothing
  reads it.
- A page's pool holds at most 500 tags and an element at most 20, each a name of at most 32 characters (names, not content: ADR-142 does not
  apply). The tags of the board's cards (labels, ADR-098) stay apart.
- No event is published for a change of a pool in this step; the page that changes the pool reloads it. Step 2 decides whether open pages of
  other tabs need one.

## Addendum 1 (2026-12-12): the building blocks in the browser (step 2 of card #572, card #634)

Step 2 makes the reusable parts the pages are built from in step 3, and puts the tag choice into the one place that needed it at once: the
window *Properties* (and *New*) of pipelines and actions, which took tags as text separated by commas, and which the server of step 1 refuses
for a name the page's pool has not got. Each part is one module of `static/js/components/`; the rules without the page are two pure models
with unit tests (`tests/js/page-tags-model.test.mjs`, `tests/js/list-filter-model.test.mjs`).

| Part | Module | What it is |
|------|--------|------------|
| The pool of a page | `page-tags.js` (`tagPool(page)`, `listTags`, `createTag`, `renameTag`, `deleteTag`) | The API of 2.4, and ONE copy of each page's pool in the tab that every part listens to (`subscribe`) |
| The rules | `page-tags-model.js` | Names as the server keeps them (trim, one space, compare ignoring case with `ß` = `ss`), the choice that follows the pool, the first tag and the rest of a row, the checks before a request (empty, over 32, taken), what deleting needs |
| A list to tick | `checklist.js` (`Checklist`) | A search field over rows of catalog checkboxes (`checkbox.js`), each with the number that carries it; used by the tag choice and by a multi filter of the bar |
| The tag choice of a window | `tag-choice.js` (`TagChoice`), the form widget `tags` with `config: {page}` | The chosen tags as chips with a cross, *Choose tags* opens the list (a popover in the open dialog), its last entry *Manage tags…* |
| The management of a page's tags | `tag-manager.js` (`TagManager`, `openTagManager(page)`), `templates/components/tags_modal.html` (`tags_modal()`, id `tags-modal`) | One window for the four pages, titled by the page (*Pipeline tags*): rows with the count, add, rename in place, delete with a question in the row |
| The tags of a row or a tile | `tag-chips.js` (`tagChips(names, {onTag, active})`) | The first tag as a small chip, the others behind *+N*; a click on a tag says *filter by it* |
| The filter of a list | `list-filter-model.js`, `list-filter-bar.js` (`ListFilterBar`, `managementFilterBar`) | Search, the filter panel, the number of chosen filters, Reset and the order, all in the address, the query for the server |

Decisions, and why:

1. **A tag is made in the management only, not by typing in the choice.** The card's proposal 2 says so ("ein neuer Tag entsteht also nicht
   durch Tippen im Dialog"); the choice offers *Manage tags…* as its last entry, which opens the management **over** the open window (a second
   modal; Escape closes the top one only, `modal.js`). A tag made there is in the choice at once, because both read the same pool.
2. **No event of the server for a change of a pool** (the question 3 of this ADR left open). One user works in one tab at a time (single
   user); the parts of one tab share the pool in the browser, and a window loads the pool again each time it opens, so another tab sees a
   change at its next window. An event can be added later without changing a part.
3. **The open window follows the management.** The choice keeps the ids of the pool beside the names (`chosenEntries`, `followPool`): a tag
   renamed while the window is open shows its new name and is saved under it, a deleted one leaves the choice (the user deleted it just now);
   a name the pool has not got stays, so that the server says what is wrong instead of a silent drop. The filter bar follows the same way
   (`followRenames`), so a renamed tag in the address does not leave the list empty.
4. **The management is the labels' pane in a window of its own** (ADR-098, `tasks/labels-pane.js`): the same rows (`lb-row`), a click on a name
   renames it in place (`InlineName`), the bin of a tag nobody carries deletes at once, the bin of one that elements carry asks in the row
   (*Epic is on 2 pipelines. Delete it and take it off them?*) and sends `confirm=true`. When the count it shows is old (another tab gave the
   tag since), the server's 409 `tag_in_use` brings the true `used_by` and the question takes it. No colours, no order of its own (the pool is
   by name), no grip. A full pool (500) greys the field to add.
5. **The collector *+N* is a menu (`ActionMenu`), not a `PopoverPanel`** as proposal 6 suggested. A card of a management page has a fixed size
   and cuts what overflows it (`overflow: hidden`), and a `PopoverPanel` is placed inside its anchor, so it would be cut; it also registers its
   document listeners once per instance and never removes them, which a list of hundreds of rows drawn again on every change cannot afford.
   The menu is one instance for every row, placed fixed in the body or the open dialog, with the keys and the roles of a menu button. A click
   and a double click on a tag do not reach the row (no selection, no opening), nor its Enter and Delete keys.
6. **A click on a tag filters by exactly that tag; a second click on it takes it off** (proposal 3); the status and the search stay.
7. **The filters are data.** A list names its filters (`{key, kind, ...}`; the kinds are `multi`, several values each a repeated parameter,
   AND on the server, and `choice`, one value or *All*) and its orders; the bar draws each by its kind and the model keeps the rules for any of
   them, so the archive (card #586) passes its own definitions to the same bar. The key of a filter is the name of its parameter in the address
   and in the API's query.
8. **The address keeps everything**: a choice adds an entry to the history (Back goes back one step), typing in the search replaces the entry
   (no entry per letter), the order the page has without a choice is not written (the plain address is the plain list), and the parameters of
   others in the address stay. Back, Forward and a reload show the same list.
9. **The number on the filter button counts the chosen values** (two tags and a status: 3), not the kinds of filter as the executions do:
   with tags combined by AND, each one narrows the list. The search is not counted (it is in sight). **Reset** takes the search and the
   filters away and keeps the order, which narrows nothing.
10. **The form widget `tags` is the tag choice when its manifest names the page** (`config: {page: pipelines}`; the server refuses another page
    than the four, `ui/forms.py`); without a page it stays the line of text separated by commas, for a form of a third party that has no
    pool. `ui/forms/pipeline.yaml` and `action.yaml` name their page; a page that offers the choice includes `tags_modal()` once
    (`graph_list.html`).
11. **A small size of the catalog's toggle chip**, `chip-button--sm`, for the tags of a row (the size belongs to the component; the contrast test
    of the catalog checks it, `tests/e2e/test_ui_catalog.py`).
12. **The reset of the browser tests empties the four pools** (`tests/e2e/reset.py`, step `page_tags`), so two test files that make the same tag
    on a page do not meet a 409.

What step 3 does with them: the four pages put `managementFilterBar` in place of the toolbar's search, order and *All tags* filter of
`ManagementPage` and load their list with its `query`; their rows draw `tagChips(item.tags, {onTag: (name) => bar.clickValue("tag", name),
active: bar.values("tag")})`; *Manage tags* enters each page's toolbar menu (`openTagManager(page)`); the windows of agents
(`ui/forms/agent.yaml`) and guards (`ui/forms/guard.yaml`, whose tags are not part of the draft and are sent with `PATCH /api/guards/{id}`)
get a field `tags` with their page, and `agents.html` and `guards.html` include `tags_modal()`.

## Addendum 2 (2026-12-12): the four pages (step 3 of card #572, card #635)

Step 3 puts the building blocks of addendum 1 on the agents, guards, pipelines and actions page. ONE frame does it for the four
(`ManagementPage`, `components/management-page.js`); what differs between the pages is data: the pool (`filter.page`), the order the page
always had (`filter.defaultSort`: by name for agents and guards, the last changed first for pipelines and actions) and its own order
(`filter.extraSorts`: *Most used* of the guards, *Most nodes* of pipelines and actions).

| What | Where |
|------|-------|
| The list bar in place of the frame's search, order and *All tags* menu | `ManagementPage` with `filter: {page, defaultSort, extraSorts}` draws `managementFilterBar` in row one; a change calls `onFilter(query)` and goes back to the first page |
| The list filtered and ordered on the server | each page loads with `page.fresh((query) => list(query))` (`listAgents(query)`, `listGraphs(kind, null, query)`, `GET /api/guards?…`) and draws with `setItems`; the frame keeps the server's order and only splits it by its tabs (`management-list-model.js`, `visibleEntries`) |
| The tags of a row | `tagsOf(item)`; the frame puts `tagChips` first on the card's line of facts, a click calls the bar's `clickValue("tag", name)` and the tags the list is filtered by are pressed |
| *Manage tags* | `manage_tags_button(page)` beside *New …* in the page's row of buttons; the frame wires it to `openTagManager(page)`; the three page templates include `tags_modal()` |
| The tags of an agent | the field `tags` (`config: {page: agents}`) in `ui/forms/agent.yaml`: *New agent* and *Properties*; sent with `POST`/`PATCH /api/agents` |
| The tags of a guard | a `TagChoice` in the header line of the guard editor (beside the mark of the draft); `model.body` sends `tags` with the draft's fields to `POST`/`PATCH /api/guards` |

Decisions, and why:

1. **The archive keeps its own search and order.** The frame is used by the board's archive too, which filters and orders in the browser
   (`search`, `matches`, `rank`, `sorts`). The frame takes either `filter` (a list of the server) or those (a list of the browser);
   `visibleEntries` holds both rules without the DOM. What the bar replaced and nothing else uses is removed: the frame's menu of tags
   (`#filterMenu`, the state `tag`, the key `components.management.all_tags`), the button `.mg-filter`, and the sort labels of the
   pages (`graph_list.sort_changed`, `sort_name`, `sort_name_desc`).
2. **Only the answer of the latest load is drawn** (`latestOnly`, `page.fresh`). Every change of the bar loads the list again; an answer that
   comes after a newer request was sent is dropped, and an older request that fails says nothing (the latest one says why). A change of the
   pool (a tag renamed or deleted in the management) loads the list again too, because the rows that carry the tag changed; the pool loaded
   again unchanged (a window opened) does not.
3. *(Replaced by addendum 3, decision 1.)* **The search is the server's**: the name, the description and a tag (2.6). Before, the agents page also searched the start of the prompt
   and the model, and the guards page the condition in words; those are not part of `q`, and the pages show only what the server lets
   through, so they are no longer searched. The placeholder of the guards page says *Search guards* instead of "Search by name or what it
   does". Widening `q` per page is a change of the API, left for a card of its own.
4. *(Replaced by addendum 3, decision 3.)* **The order is in the address only.** The frame remembered the order of a page in the browser (`oa-management-<page>`); for the four
   pages the order is now the address's (addendum 1, decision 8) and the page's default without one, so a remembered order no longer applies.
   The view (cards or rows) and the page size are still remembered.
5. **A guard's tags are in the header of its editor, not in its form.** The form of the guard editor is the draft (`ui/forms/guard.yaml`),
   and the tags are not part of it (2.5). The window must fit a screen of 800 pixels without scrolling (`tests/e2e/test_guard_forms.py`);
   a section of its own made it about 70 pixels too high. The header line holds what belongs to the guard and not to its draft (the name in the
   title, the mark of the draft), so the tag choice stands at its end. *Save draft* sends the tags with the draft's fields; the server keeps
   them apart, so a published guard whose tags changed stays published. A state without a field `tags` sends none (the server keeps the
   guard's tags) instead of taking them all off. The same window in the pipeline editor shows the choice too; without `tags_modal()` there
   it has no *Manage tags…* (addendum 3, decision 5, adds it).
6. **The tags of a row open its line of facts**, not the row of chips: the row of chips is full on most cards (a guard has three chips that
   already shorten each other), and a card has a fixed height (ADR-069 §10) with room for a line as high as a small chip but not for one
   more line. The tags keep their room (at most 60 % of the line); the facts after them give way.
7. **Manage tags is a button of the page beside *New …***, not an entry of the list's toolbar. The card proposed an entry of the page's
   toolbar menu; the pages have no menu, and their own buttons stand in one row (`action-row`). Row one of the toolbar beside the panel is
   650 pixels wide at 1280 pixels, which the bar and the page size fill: a button more there would push the page size to a second row.
8. *(Replaced by addendum 3, decision 2.)* **Row one keeps the bar and the page size together**: the bar takes the room before "Per page" (`flex: 1 1 26rem`), its order is set in
   the small size of the bar's buttons, and the search gives way first (from 7 rem). With a filter chosen, *Reset* may wrap inside the bar.
   The tabs of the actions page are row two (ADR-069 §7: the filter was row two before; it is part of the bar now).
9. **A link with `?open=<id>` on the guards page** (the way back from a guard's action) removes only `open` from the address, so the filter
   stays, and opens the guard even when the filter does not show it.

Tests: `tests/js/management-list-model.test.mjs` (the two kinds of list, the latest answer), `tests/js/guards-model.test.mjs` (the tags of the
body), `tests/e2e/test_management_tags_pages.py` (on each of the four pages: two tags in the element's own window, AND and status on the
server, the address and a reload, the orders by name and by change, the tag of a row and of *+N*, Reset, *Manage tags*; a renamed tag
followed by the rows and the address; `?open` keeps the filter).

## Addendum 3 (2026-12-12): the review of the four pages (card #635)

The review of step 3 found four gaps: the search lost what the pages had found before, the bar wrapped badly beside the panel, the order was
no longer remembered, and the tags were missing in the panel and in the guard window of the editors.

| What | Where |
|------|-------|
| The words a page searched before | `listing.apply(..., words=)`: a list gives more words per element; agents: the start of the user prompt, the model, the provider and "provider · model" (`agents/service.py`, `_search_words`); guards: the line of a card, the trigger and the condition in words (`guards/search_words.py`, `summary_line`) |
| The language of a guard's words | `ListQuery.language`; `GET /api/guards` and `/api/v1/guards` take it from the request (`language_for`) |
| The toolbar | `.mg__toolbar` spans the entries and the panel (`grid-column: 1 / -1`); two groups, the list bar and the tools (`management.css`) |
| The whole placeholder | the bar measures it in the field's font (`ListFilterBar.#fitPlaceholder`, `--lf-placeholder`) |
| Reset in its place | the bar's Reset has `data-idle` while there is nothing to reset (unseen, out of reach, its room kept); the filter's number is a badge on the button's corner |
| The remembered order | `rememberedSort` (`management-list-model.js`), the frame's `prefs.sort` in `oa-management-<page>` |
| The tags in the panel | `ManagementPage.tagSection(names)` (all tags, `tagChips(..., {all: true})`): the Overview of agents, guards, pipelines and actions |
| *Manage tags…* in the editors | `regions/editor/windows/guard.html` includes `tags_modal()` |

Decisions, and why:

1. **The search finds at least what each page found in the browser before** (replaces addendum 2, decision 3). A search that finds less after
   an update looks like lost data. `q` stays one parameter; a list adds the words it searched before: an agent's start of the user prompt, its
   model, its provider and "provider · model" as a card shows it; a guard's trigger and condition in words. The words of a guard are built on
   the server from the same keys of the dictionary as the page's (`guards.summary.*`, `guards.field.*`, `guards.operator.*`,
   `components.rule_model.*`), in the language of the request, so what the card shows is what the search finds; a lane named in a condition
   is its title. The provider names and the lanes are read only when `q` is given. MCP and the assistant offer no `q` (2.7), so nothing changes
   there. The placeholder of the guards page says again "Search by name or what it does".
2. **The toolbar spans the entries and the panel, in two groups** (replaces addendum 2, decision 8). Beside the panel the toolbar had 480 pixels
   at 1024 (two thirds of the room beside the sidebar), less than search, filter, order and Reset need with the whole placeholder; shortening
   texts was ruled out. Above the entries and the panel it has the page's width (736 pixels at 1024, 992 at 1280). The groups: (search ·
   filter · order · Reset) and ("Per page" · switch); the row wraps between them first, so the tools go to a second row at the right end, and
   the list bar wraps inside only when it alone is wider than the page (in German, the guards' bar at 1024 beside the open sidebar is 12 pixels
   too wide: Reset goes to a second line, in its kept place). The search is never narrower than its whole placeholder, measured in the field's
   font when the bar is on the page and again when the fonts have loaded. Reset keeps its place while nothing is to be reset (it was hidden,
   and its appearing moved or wrapped what followed), and the number of the filter button is a badge on its corner, so an active filter moves
   nothing. The panel's room below stays reserved (ADR-069 §10), so opening it moves nothing either. One rule in `management.css` for the
   four pages and the archive.
3. **The order is remembered per page** (replaces addendum 2, decision 4). An address that names an order wins (a link, Back) and is not
   remembered. Without one, the order chosen last on the page applies: it is set in the control, written into the address (its entry is
   replaced, no new step of the history) and sent with the first load. Choosing an order remembers it; Reset keeps it (it takes the search
   and the filters only, addendum 1). An order the page no longer offers is forgotten.
4. **The Overview of the panel lists every tag as a chip** (the row shows the first and *+N*; the panel has room). A click filters like a tag
   in the row. The same block for the four pages (`tagSection`); the pipelines and actions Overview drew plain names before, the class `mg-tag`
   is removed.
5. **The guard window of the pipeline and action editor has *Manage tags…***: the editor page includes `tags_modal()` beside the guard window
   (the same template), so the window's tag choice ends in *Manage tags…* there as on the guards page. No slot changes: the window of the tags
   comes with the guard window, which needs it.
6. **A name typed in the management of the tags survives an answer of the pool.** The window draws its rows again on every answer of the
   pool, and the load it starts when it opens often answers while the first name is typed: the field was drawn new and empty, the name lost
   (the browser test of the Properties window failed now and then for it). The window keeps the typed name and the focus over a new
   drawing, and empties the field only after the tag was made.

Tests: `tests/test_page_tags.py` (per page every word the old search read, on `/api` and `/api/v1`; a guard's words in English and German, a
lane by its title), `tests/js/management-list-model.test.mjs` (`rememberedSort`), `tests/e2e/test_management_tags_pages.py` (the toolbar at
1280 and 1024 pixels on the four pages, with and without the panel, with and without a filter, with the filter's popover open, in English and
in German at one width each: the input's `scrollWidth` within its `clientWidth`, the placeholder within the field, each group on one line, the
tools at the right end, nothing moved; the remembered order; every tag in the Overview; *Manage tags…* in the guard window of the pipeline
editor).
