# ADR-143: A notification is a temporary event that the page shows for a while, and nothing keeps it

**Status:** Accepted  
**Date:** 2026-12-06  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** —  
**Amended by:** [ADR-145](145-the-action-notify-tells-that-a-rule-was-executed.md), [ADR-149](149-watching-a-card-keeps-what-was-missed-on-it.md)  
**Implemented in:** `openartifact/notifications.py` (`Notifications`, `clean_link`, `EVENT`), `openartifact/api/notifications.py` (`POST /api/notifications`, `POST /api/v1/notifications`), `openartifact/api/mcp.py` (`send_notification`), `openartifact/engine/history.py` (`Changes.ended`, `ExecutionHistory.close`, `ExecutionHistory.publish`), `openartifact/event_catalogue.py` (`notification.sent`), `openartifact/ui/forms/personal.yaml` and `openartifact/api/settings.py` (`notification_*`), `openartifact/static/js/components/notification-model.js`, `openartifact/static/js/components/notifications.js`, `openartifact/static/js/main.js` (module `notifications` of the slot `openartifact.shell.modules`), `openartifact/ui/regions/shell.py`  
**Affected chapters:** [API reference](../../guides/api-reference.md), [UI catalog](../../guides/ui-catalog.md), arc42 [5.5 Interfaces](../arc42/05-building-block-view/05.05-interfaces.md), [slot reference](../../reference/slots.md)

## 1. Context

The user works on the board, in an editor or in the chat with the assistant while executions end somewhere else. Today they find out by looking at the
Executions page. A short hint at the place they are working, "Execution #55 failed", would do, as long as it stays a hint: the details are where the
application logs anyway (the log of the execution, the history of the card), and a bell with a list would be a second history to keep up.

## 2. Decision

**A notification is an event, not a record.** `Notifications.send` publishes `notification.sent` on the event bus (`GET /api/events`) and stores nothing:
no table, no migration, no history, no replay (ADR-149 keeps one thing apart from the event: what happens to a watched card while no page is open). A page that is not open when it is sent never gets it, and a reload does not show it again. The
event carries `type` (`error`, `success`, `warning`, `info`), `kind` and `params` (what happened, for the page to word in its own language:
`execution.failed` with the number of the card and the id of the execution), `text` (a finished English sentence: the fallback for a page that does not know
the kind, and the text of a message that was sent freely, cut to 200 characters), `link` (optional) and `at`.

**The link is a path of the application.** It starts with one `/` (not `//`), has no space, control character or backslash and is at most 500 characters. An
address outside the application (`http:`, `javascript:`, `//host`) is refused with 422 on the way in (`ValueError` in the service), and the page checks it
again before it makes a link of it. A click on the box opens the link.

**The name has a dot.** The catalogue of event types asks for `<group>.<name>` (`NAME_PATTERN`), so the event is `notification.sent`, not `notification`.

**Display (every page with the shell).** The module `notifications` of the slot `openartifact.shell.modules` (hidable, 250) listens on the one event stream the page
shares and shows small boxes at the bottom right, stacked, in the top layer (a popover, so an open window does not cover them). A box has the colour and its own
symbol of its type (never colour alone; the type is also in the text for a screen reader), the text (always set as text), a close button and, with a link, is the link as a whole.
An error is announced at once (`role="alert"`, `aria-live="assertive"`), the other types politely (`role="status"`). The pointer or the keyboard on a box
pauses its time; Escape closes the focused box and gives the focus back; with reduced motion a box goes at once instead of fading. The stack takes no pointer events
beside its boxes. The stack itself is a pure model (`notification-model.js`): the oldest boxes stand, at most the set number, the rest wait and are counted as
"+N more"; a waiting box starts its time when it appears; the stack holds at most a hundred (the oldest waiting ones are let go first).

**Personal settings** (bound to the acting person, ADR-131): `notification_duration_success`, `_info`, `_warning` and `_error` (2 to 60 seconds; defaults
5, 5, 8 and 8: an error never stays for good) and `notification_max_visible` (1 to 10; default 4). Empty (`null`) is the default, like the
limits of Data storage; the form shows the default and offers *Reset to default*. The page reads them when its first notification arrives (a page that never gets one
asks for nothing) and follows `settings.changed` without a reload.

**First trigger: an execution that ends.** `ExecutionHistory.close` is the one place where an execution that ran gets its final status. When it goes from
`queued`, `waiting` or `running` to `done`, `failed` or `stopped`, it records the ending in `Changes.ended`, and `publish` (after the commit) sends
`execution.done` (`success`, "Execution #55 successful"), `execution.failed` (`error`, "Execution #55 failed") or `execution.stopped` (`warning`, "Execution #55 stopped"),
each with the link `/executions`. The number is the number of the card. One notification per ending: an execution that goes on and ends again sends again, one that
only waits (a queue, the weighted quota) has not ended and sends nothing. A dry run (also the observe mode) and a run of a hidden technical card send none. A failure to
send is swallowed and logged at debug: a notification never fails or delays the run.

**Nothing of a card in a notification.** The text of an ending is built from the number alone: never the title, the body or a comment of the card, and
never a value of a secret. A test builds the notification of a card with secret-looking text and checks the whole event.

**Sending from outside.** `POST /api/notifications` (browser) and `POST /api/v1/notifications` (integration API, API token) take `{type, text, link?}`; the
MCP tool `send_notification` takes the same. They have the gates of every other route of their surface (the access gate, the API token) and need no more:
a notification changes nothing that is kept. 422 for another type, an empty text or a link that is no path of the application. The tool belongs to the MCP server
alone; the agent tool node *OpenArtifact MCP* does not offer it.

**A caller that cannot read an event does not silence the others.** The shared stream of the page (`tasks/events.js`) calls each listener on its own: one that throws
is reported on the console and the next one still hears the event. The board's own handler treats a name it does not know as a card, so it names `notification.sent` and ignores it.

## 3. Consequences

- The user sees the end of an execution without leaving their work, and nothing new has to be looked after: no list to clear, no table to prune.
- A notification that arrives while no page is open is lost by design. Later wishes (a filter of the executions page for the execution of the box, a switch on a card
  "tell me when this one is done", the action *Notify* of the rules, delivery to a closed browser) build on this event and are not part of this decision.
- A queued start that is cancelled or cannot begin (`_cancel_all_queued`, `_end_unstarted`) does not go through `close` and sends nothing; the emergency stop would
  otherwise send one notification per queued card.
- A new built-in module of the shell slot and a new event name: the golden files of the routes, the assets, the shell and the MCP tools change with it.

## Update (2026-12-06): rules notify, and a guard that notified stands for the ending

The action *Notify* of the rules ([ADR-145](145-the-action-notify-tells-that-a-rule-was-executed.md)) sends the kinds `rule.executed` and `rule.executed_unnamed` (always `success`, a link to the card, the executions or the execution). A run whose guard has already told the user (a firing of the consequence *Notify* is in its `guard_state`) does not send the notification of its ending a second time.

## Update (2026-12-07): what is missed on a watched card is kept

"Nothing is stored" holds for the notification, the event, and stays so; [ADR-149](149-watching-a-card-keeps-what-was-missed-on-it.md) adds the one exception: for a card the user
watches, what happens to it while no page is connected is kept (the card, the type, the time and a short hint, never a text) until the user has seen it, and shown as an overview
when a page opens.
