# ADR-180: The archive is filtered, ordered and paged on the server, with the list bar of the management pages

**Status:** Accepted  
**Date:** 2026-12-12  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-071](071-card-rules.md) (addendum 2: the archive read up to 500 cards and searched and ordered them in the browser), [ADR-176](176-tags-filter-and-order-of-the-management-pages.md) (addendum 1, decision 7: more kinds of filter; addendum 2, decision 1: the archive uses the list bar), [ADR-069](069-management-pages.md) (§12: a list the server pages)  
**Amended by:** —  
**Relates to:** [ADR-091](091-board-search.md) (the rule of a number in a search), [ADR-097](097-card-state.md) (the state), [ADR-098](098-card-labels.md) (labels, AND), [ADR-103](103-questions-to-the-user.md) (open questions)  
**Implemented in:** `openartifact/tasks/listing.py` (`CardQuery`, `matches_search`, `ordered`), `openartifact/tasks/service.py` (`list_page`, `_listed`, `_where`, `_query_where`, `_pipeline_filter`, `_searched`, `count_cards`), `openartifact/tasks/repository.py` (`board_order`), `openartifact/api/tasks.py` (`GET /api/tasks`); `static/js/components/list-filter-model.js` (`prefix`, the kinds `select` and `period`, `dependsOn`), `list-filter-bar.js` (their sections, `url` as a function, `readAddress`, `addressFor`, the panel kept in the window), `management-page.js` (`filter.bar`, `tagKey`, `paged`, `emptyFiltered`), `management-list-model.js` (`rememberedSort` with the name of the order), `static/js/http.js` (`requestList`), `static/js/tasks/archive-model.js` (the filters, orders, query and address of the archive), `archive-view.js`, `api.js` (`listArchive`), `main.js` (the archive in the address), `static/css/management.css`; `tests/test_archive_filter.py`, `tests/js/archive-model.test.mjs`, `tests/js/list-filter-model.test.mjs`, `tests/js/management-list-model.test.mjs`, `tests/e2e/test_archive_filter.py`, `tests/e2e/test_management_tags_pages.py` (the toolbar of the archive)  
**Affected chapters:** guides [API reference](../../guides/api-reference.md), [UI catalog](../../guides/ui-catalog.md); handbook page *Board and cards* (Archive)

## 1. Context

The archive held 382 cards on 2026-12-12 (a copy of the live database), and it grows. It read them with one request (`GET /api/tasks?archived=only&...&limit=500`) and searched,
ordered and paged them in the browser: from the 501st archived card on, the rest were missing without a word. The owner wants to find cards by what
they are (card #586): the lane a card was archived from, its status, its labels, whether it has a parent or children, its pipeline and stage, other
states of a card, and when it was archived ("the cards that were in Done", "the last day, 7 days, a month"). His decisions: the archive opens as
before (no filter, archived newest first); every filter is combined with every other by AND (two labels: a card carries both); an empty list says
that the filters find nothing and offers to reset them. The management pages have had a list bar for this since card #572 (ADR-176); the archive
uses it, not a copy.

Every value the filters need is stored already (`tasks.archived_from_status`, `archived_at`, `created_at`, `state_id`, `task_labels`, `parent_id`,
`pipeline_id`, `stage_id`): no migration.

## 2. Decision

### 2.1 The server filters, searches, orders and pages (`GET /api/tasks`)

New parameters, each an AND with the others and with what the route took (`archived`, `parent`, `label`, `open_questions`):

| Parameter | Keeps |
|-----------|-------|
| `q` | The archive's search as it was in the browser: `#12` the card with that number; `12` that card and the cards whose title holds the digits (ADR-091); other text, case ignored, in "#number title text" |
| `from_lane` | The cards archived from this lane (a name or an id, [ADR-090](090-lane-ids-and-names.md)); `deleted`: from a lane that no longer exists |
| `state` | The cards in this state (a name or an id, ADR-097) |
| `relation` | `has_parent`, `no_parent`, `has_children` (the parent of at least one card, on the board or in the archive) |
| `pipeline` | The cards of this pipeline (an id, its URL name or its name); `none`: without a pipeline |
| `stage` | With `pipeline`: the cards at this stage (an id or a name of its stages, in the published version or the draft) |
| `archived_since`, `archived_until` | Archived in the period, both ends included (ISO 8601; without a zone: UTC) |

`sort` takes `created_at` and `number` besides `archived_at` and `title` (newest and highest first without `order`). There is no order by labels,
state or lane: the filters are for that (owner). A name that stands for nothing (a lane, a state, a pipeline, a stage) is 422 with what there is; a
stage without a pipeline and a period that ends before it starts are 422 with the reason. Every existing parameter and default is unchanged;
`/api/v1/artifacts` and the MCP tools take none of the new ones (additive only; they can follow on request).

**How, and why so.** The filters are SQL clauses (`_where`, `_query_where`), one per label as the count always had it. A list that is paged reads
only the columns it orders by (`id`, `number`, `title`, `archived_at`, `created_at`, in the board order) for every card that passes, orders them in
Python with the same keys as before (a stable sort, so ties keep the board's order) and then reads the cards of ONE page. The search stays in
Python on those rows (with the text only when the search reads text): SQLite folds case for ASCII only, and the browser folded `Ü` to `ü`; a text
with a reference was searched in its resolved first words (`preview`), which only the application can make. The board (no `limit`) reads its cards
at once as it always did. `list_page` gives the cards and `X-Total-Count` from one reading; `count_cards` (used by `/api/v1`) shares `_where`.

**No index.** Measured on a copy of the live database (382 archived cards: a page in 24 to 42 ms, the old request of 500 cards 89 ms) and on
that copy inflated to 5,000 archived cards: a page in 48 to 195 ms by filter, order and search, the old request 318 ms. `archived_at` uses its index for a period, `has_children` the index of `parent_id`, a
label the index of `task_labels`; `archived_at IS NOT NULL` scans, because the archive is most of the table. Nothing called for a new index (it would
be a migration).

### 2.2 The list bar gets three kinds and a prefix (ADR-176 addendum 1, decision 7)

The filters stay data; any list can use the new kinds:

- **`choice` with `dynamic`**: chips whose options come later (`setOptions`); a value of the address is kept until they come and shown as it is
  when it has no option.
- **`select`**: one value of a long list (a select, *All* first). With `dependsOn: {key, except}` it is greyed until that filter has a value that
  is not an exception, loads its options for it (`load`), and loses its value when that filter changes (another pipeline: the stage of the first
  one is none of the second's).
- **`period`**: the chips of its presets (the last day, 7 and 30 days, counted back from the moment the list is loaded, as the executions' range is)
  and *Custom range* with two days, from and to (either may stay empty). The value is `7d` or `2026-12-01..2026-12-10`; the API gets
  `archived_since`/`archived_until`, from the start of the first day to the end of the last in the browser's time zone.

The executions page keeps its own period: it is a part of a server-rendered form (`regions/executions/filters/started.html`, read by
`executions/filter-bar.js`), not a component; lifting it would have changed that page. The new kind reuses its pattern (presets as chips, the
moment worked out when the list loads) and adds the two days the card asks for.

`prefix` puts the names of a list in the address behind it (`archive.q`, `archive.label`): the archive shares the board's address, whose search
has `q` (ADR-091). `url` may be a function: the archive writes its values only while it is shown. A bar with more than three filters lays its
sections out in two columns, and the panel moves left when it would run out of the window.

### 2.3 The frame takes a bar of the page and pages on the server (ADR-069 §12)

`ManagementPage` takes `filter.bar(row, {onChange})` (the page's own `ListFilterBar`; no pool of tags, no *Manage tags*), `filter.tagKey` (the
filter a click on a row's tag sets: `label` for the archive) and `filter.paged`: `page.query` then carries `offset` and `limit` of the page shown,
`setItems(items, total)` takes `X-Total-Count`, and a change of the page, of its size or of the room loads that page. `filter.emptyFiltered` is
what the empty list says while a filter is on, with *Reset filters*. The four management pages pass none of these and are unchanged.

### 2.4 The archive

- **The bar**: search, the filter button with its number, the order, Reset; in the panel *Lane when archived* (chips of the lanes and *Lane
  deleted*), *Archived* (period), *Status*, *Labels* (a list to tick with a search, every one), *Parent* (*Has a parent*, *No parent*, *Has
  children*), *Open questions*, *Pipeline* (*No pipeline* and the pipelines) and *Stage*. The owner's two wishes are two clicks each: the filter
  button, then *Done*; the filter button, then *7 days*.
- **A label of a row** is a tag chip (`tagChips`) first on its line of facts; a click filters by exactly that label, a second click takes it off.
- **The orders**: archived (newest, oldest first), title (A–Z, Z–A), created (newest, oldest first), number (highest, lowest first). The keys of
  the four old ones are kept, so the order the archive remembered (`oa-management-archive`) still applies.
- **The address**: `?view=archive` while the archive is shown, its values behind `archive.`; showing and hiding it is a step of the history, so
  Back and Forward show and hide it, a reload and a link open it with its filter. Hiding it takes its names out of the board's address.
- **Pages**: one page per request; *Per page* and the pager are as they were; the count is every archived card that fits.
- **Errors**: a filter the server refuses (a lane or a label of a link that was deleted) shows the server's sentence; *Reset* is in reach.
- **Removing a card from the archive** takes it out of the page at once and loads the page again, so the next card fills its place.

### 2.5 What the browser searched, and that the server finds it

The browser searched `#number title text` (the text: the card's body, or for a body with a reference its resolved first words) with three rules
(`archiveMatches`): `#12` the number only, `12` the number or the digits in the title, else the whole query in that line, case ignored. The server
does the same (`listing.matches_search`) and reads both the body and, for a body with a reference, the resolved first words, so it finds at least
what the browser found. `tests/test_archive_filter.py` checks each rule, a letter beyond ASCII in another case, a reference that is resolved, and
"#number title" read as one line. The four functions of the browser wait in the quarantine.

## 3. Consequences

- More than 500 archived cards are all in the archive and counted (`tests/test_archive_filter.py` with 621).
- Every change of the bar or of the page is a request; only the answer of the latest is drawn (`latestOnly`).
- The board's address carries the archive while it is shown; a link to `/?view=archive&archive.from_lane=<id>` opens the archive filtered.
- The search of the archive reads the texts; the board's search still reads the title and the number only (ADR-091).
- The lane filter offers *Lane deleted* although a lane that archived cards came from cannot be deleted today (they still count as its cards);
  it finds the cards of lanes that went before that rule, and costs nothing.
- `labels.tasks_with_all` and the archive's browser search (`SORTS`, `searchText`, `archiveMatches`, `archiveRank`) were unused, waited in the
  quarantine and are removed. The frame's list in the browser (`search`, `sorts`, `matches`, `rank`) has no page any more; it stays as a documented way of the
  frame.
- Open: the new parameters on `/api/v1/artifacts` and `list_artifacts`; the title of the status filter is *Status* even when the owner renamed the
  field (ADR-097); more filters when the owner misses one.
