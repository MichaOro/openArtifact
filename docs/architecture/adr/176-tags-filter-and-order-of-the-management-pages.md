# ADR-176: Tags, filter and order of the management pages

**Status:** Accepted  
**Date:** 2026-12-12  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-069](069-management-pages.md) (the tags of pipelines and actions become tags of a pool per page; agents and guards get tags; the four lists are filtered and ordered on the server)  
**Amended by:** —  
**Implemented in:** migration `0107` (`page_tags`, `page_tag_links`), `openartifact/models/tags.py`, `openartifact/page_tags/` (`schemas.py`, `service.py`, `listing.py`), `openartifact/api/page_tags.py` (`/api/tags/{page}`, `/api/v1/tags/{page}`), `openartifact/http_routes.py` (router `page-tags`), `openartifact/api/graphs.py`, `openartifact/api/agents.py`, `openartifact/api/guards.py`, `openartifact/agents/service.py`, `openartifact/guards/service.py`, `openartifact/graph/schemas.py`, `openartifact/graph/repository.py`, `openartifact/api/mcp.py` (`list_agents`, `list_guards`), `openartifact/assistant/tools_definitions.py` (`list_agents`, `list_guards`), `openartifact/assistant/tools_graphs.py` (`list_graphs`)  
**Affected chapters:** [API reference](../../guides/api-reference.md), handbook pages *Pipelines page*, *Actions list*, *API reference*, *MCP tools*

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
