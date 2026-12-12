# ADR-149: Watching a card keeps what was missed on it

**Status:** Accepted  
**Date:** 2026-12-07  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-143](143-notifications-are-temporary-events-the-page-shows-for-a-while.md) (a notification is no longer kept nowhere: what happens to a watched card while no page is connected is kept until the user has seen it)  
**Amended by:** —  
**Implemented in:** migration `0106` (`card_watches`, `missed_notifications`), `openartifact/models/watch.py`, `openartifact/card_watch.py` (`CardWatch`, `entry_recorded`, `run_ended`, `bind`, `WATCH_TYPES`), `openartifact/activity/recorder.py` (`record`), `openartifact/engine/history.py` (`ExecutionHistory.close`, `Changes.watched`), `openartifact/api/card_watch.py`, `openartifact/api/notifications.py` (`/missed`), `openartifact/app_services.py` (service `card_watch`), `openartifact/engine/storage.py` (`VISIBLE_TABLES`), `openartifact/static/js/tasks/card-watch.js`, `openartifact/static/js/components/watch-dialog.js`, `openartifact/static/js/components/watch-model.js`, `openartifact/static/js/components/notifications.js` (the overview), `openartifact/templates/regions/board/window_watch.html`, `openartifact/distribution.py` (rail entry `watch`); addendum 1: `openartifact/tasks/service.py` (`list_all`, `watched`), `openartifact/static/js/tasks/card-icon-row-model.js`, `openartifact/static/js/tasks/board.js`, `openartifact/static/js/components/watch-popover.js`, `openartifact/static/js/components/watch-types.js`, `openartifact/templates/index.html`  
**Affected chapters:** [Notifications](../../guides/notifications.md), [API reference](../../guides/api-reference.md), [UI catalog](../../guides/ui-catalog.md)

## 1. Context

The notifications of ADR-143 and ADR-145 are temporary on purpose: an event that every open page shows for a while, kept nowhere. That fits "an execution ended" and
"a rule was executed", which the user finds in the log anyway. It does not fit following one card: the user wants to be told when something happens to *this*
card, and to find out afterwards what happened while no page was open.

## 2. Decision

**A card can be watched.** A person watches a card and chooses the **types** to be told about: `run` (an execution of the card ended), and the kinds of the card's history
`lane`, `state`, `title`, `description`, `labels`, `parent`, `comment`, `field`, `archived` (archived or taken out of the archive), `pinned` (pinned or unpinned) and `guard`
(a guard acted). When watching starts the usual four are chosen: `run`, `lane`, `comment`, `archived`; a watch needs at least one type (to stop, the watch is deleted). The
action *Notify* of a rule is no type: it hangs on the rule, not on the card. The general message "Execution #N ended" of ADR-143 **stays for every card**; for a watched card
with `run` chosen it is the same box, and it leads to the history of the card instead of the executions.

**One place for every actor.** `activity.recorder.record` is where every entry of a card's history is written, whoever writes it (the user in the browser, an agent, a rule,
a pipeline, the API, MCP, a guard). It asks `card_watch.entry_recorded` in the writer's transaction. The end of an execution is told from `ExecutionHistory.close`
(`card_watch.run_ended`). Both only read the watch of the card and never fail the writer (an error is logged at debug and swallowed).

**The user's own actions tell nothing.** An entry whose actor kind is `user` (what `author_of` gives a request of the browser without a token) is the user's own action in the
browser and is silent. Agents (`run`), rules and the sweeper (`system`), the assistant (`assistant`), the API (`api`) and MCP (`mcp`) tell. The browser cannot be told apart from a
script that uses the browser's API in an installation without a token (both are `user`); this is the conservative reading: such a change tells nothing. The end of an execution
always tells: it is a consequence, not an action of the browser.

**Told at once, or kept.** If a page is connected (the event stream has a subscriber) when the entry is written, the notification `card.<type>` (`type` `info`, the card
`number` and, for a lane or a state, its name in `params`; an English `text`; the link `/?artifact=N&tab=history`) is sent when the transaction commits, so a change that is
rolled back tells nothing. If no page is connected it is **kept** in the same transaction: a row in `missed_notifications`. "A page is connected" is the one measure the
application has (`EventBus.subscriber_count`, as the assistant uses it): a script that reads `/api/events` counts as a page. An event that happens in the few seconds
between a reload and the reconnection of the stream is neither shown nor kept; this is the limit of an event stream without replay.

**What is kept.** Two tables, both bound to the acting person (`person`, the id of ADR-131 addendum 17, as the personal settings are keyed) and to the card (a foreign key that
cascades, so a deleted card takes its rows with it): `card_watches` (person, card, the types as a JSON list, time) and `missed_notifications` (person, card, type, the kind of
the actor, a hint of at most 64 characters, time). **There is no text of a card or of a comment in them**: the hint is only what the board names itself (the lane or the state
a card went to, `archived`, `unarchived`, `pinned`, `unpinned`, how an execution ended). At most 200 entries are kept per person; the oldest drop. An entry stays until it has
been seen. Only one person exists today (the operator); the tables do not depend on that.

**This amends ADR-143**: "nothing is stored" held for the notification as an event and still does (the event, `notification.sent`, is kept nowhere), but what happens to a
*watched* card while no page is open is now kept, and only that. A notification of a card that nobody watches, a notification that is sent freely, the ending of an execution
of an unwatched card and the action *Notify* of a rule leave nothing behind.

**The overview.** When a page opens, the shell asks `GET /api/notifications/missed` once. If something was missed it shows **one box** (no bell, no page of its own) that stays until
it is closed: the cards as numbers with the count (`#55 ×3`), the newest first, at most twenty and "+N more cards", each a link to the card's History tab
(`/?artifact=N&tab=history`, which the board opens on that tab). A click on a card acknowledges that card; closing the box (its button or Escape) acknowledges what it showed
(`POST /api/notifications/missed/seen`). The box is a polite live region and takes no focus.

**API.** `GET`, `PUT` and `DELETE /api/tasks/{ref}/watch` (the browser) and `/api/v1/artifacts/{ref}/watch`, `GET /api/notifications/missed` and `POST
/api/notifications/missed/seen` (both surfaces). They belong to the acting person: 403 when no person acts for the request (a managed token). There is no MCP tool.

**The switch.** The rail of a saved card has an entry *Watch card* (a bookmark symbol: not the eye of the value help, no bell), pressed and called *Watching* while the card is
watched. A click opens a small window with the types as checkboxes in two columns, *Watch* (or *Save*), *Stop watching* and Cancel.

## 3. Consequences

- Watching needs a card that is saved; a card that is being created has no entry.
- The two tables are visible data (`VISIBLE_TABLES` of the data storage); no rule of the storage cleans them: a watch goes with its card or when the user stops it, what was missed
  goes when it is seen or past 200.
- A change made by a script that uses the browser's own API without a token is silent; with a token the same change tells (`api`).
- The hook runs in the transaction of the writer: one more read per history entry (the watch of its card, an indexed lookup).
- The earlier test that no table holds notifications now names the one table that does; the notification test that nothing of a card is in a notice is extended to what is kept.
- Not built: the choice to tell the general message for watched cards only, a switch on the card of the board, MCP tools, other persons' views.

## Addendum 1: the board shows which cards are watched (card #575, 2026-12-12)

**Context.** The board did not know which cards are watched: the state was asked per card only when its dialog opened. The owner wants to see at a glance
which cards are watched and which are pinned, and to change a watch without opening the card.

**The list says it.** `GET /api/tasks` and `GET /api/v1/artifacts` (the same read model, `TaskRead`) carry `watched` per card: `true` or `false` for the acting
person, read with **one query for the whole list** (`card_watch.watched_ids`: the ids of the cards the person watches; no query per card, a test counts the
statements). `watched` is `null` where it is not read: one card by id or number, the answer of a change, the events of a change, and a list asked by a request
that no person acts for (a managed token). The board keeps what the list said when a card arrives with `null` (an event of a change does not take the icon away).
No migration: the watch is the row of `card_watches` it always was.

**One icon row in the card's corner.** The corner of a board card is ONE flexible icon list (`components/icon-list.js`, the model of every such list:
`tasks/card-icon-row-model.js`): a fixed order, only the active icons, no gap, anchored at the right edge and growing to the left. Left to right: the buttons of
other parts (slot `openartifact.board.card-actions`, ADR-131 addendum 31), the **watch icon** of a watched card (the bookmark of the rail's entry), the **pin** of
a pinned card (ADR-108), the **bin**. All are quiet icon buttons of one size (`icon-button--sm`), without a border, with the one hover tint (the bin turns red,
the one danger tint of ADR-036), on one horizontal line. The owner's order (a): the bin stands at the right end and is drawn only while the mouse is over the card
or the card holds the focus; at rest the pin is the right-most icon, and with the mouse over the card the watch icon and the pin move one place to the left. On a
device without hover (touch) the bin is always drawn, as before. The row keeps the room of all its icons with the bin (`--card-icon-slots`), so the text of
the card does not move when the bin appears. The watch icon and the pin are always drawn on a watched or pinned card.

**The popover.** A click on the watch icon opens a small popover next to it (`components/watch-popover.js`), not the card and not a drag: the same types as the
dialog's window (the shared checkboxes `components/watch-types.js`, which the window uses too), *Save* and *Stop watching*; Escape, a click elsewhere, a resize
or a scroll close it. It asks `GET /api/tasks/{ref}/watch` when it opens (the board knows only whether there is a watch); *Stop watching* takes the icon away at
once. The words are the ones of the window; the intro sentence of the window is left out of the small popover.

**Follows at once.** There is no event for a change of a watch (it belongs to one person). The board changes the icon directly after the answer of the API:
of the popover, and of the card dialog's window (`CardWatch` tells `board.setWatched`), and when the dialog reads the watch of the card it shows. Another open
tab learns it at its next load of the list.

**What stays.** The logic of watching and of pinning is unchanged: the same routes, the same types, the same rule of at least one type; a click on the pin still
unpins. The `Not built` of the consequences above loses "a switch on the card of the board".
