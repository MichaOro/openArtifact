# Notifications

The application tells you something short while you work somewhere else: a small box at the bottom right of every open page. This guide covers what sends a box, how to
watch a card, what is kept while no page is open, and the settings. The decisions are [ADR-143](../architecture/adr/143-notifications-are-temporary-events-the-page-shows-for-a-while.md),
[ADR-145](../architecture/adr/145-the-action-notify-tells-that-a-rule-was-executed.md) and [ADR-149](../architecture/adr/149-watching-a-card-keeps-what-was-missed-on-it.md); the routes
are in the [API reference](api-reference.md#notifications-apiv1notifications-adr-143).

## The box

A box has the colour **and** the symbol of its type (`error`, `success`, `warning`, `info`) and a short text. Several boxes stand stacked; each stays for a while (5 seconds for success
and information, 8 for warning and error) and fades; over the number you set (4 by default) a line says "+N more". The pointer or the keyboard on a box pauses its time, **Escape**
closes the focused box, its close button does the same, and a box with a link opens it when you click anywhere on it. An error is announced to a screen reader at once, the others
politely; with reduced motion in your system a box goes without fading. The times and the number are your personal settings (*Settings > Personal*, the section *Notifications*).

A notification is only a hint: it never holds a secret, and never the text of a card or of a comment. The details stay where the application logs them anyway (the log of the execution,
the history of the card).

## What sends one

- **An execution that ends** (done, failed or stopped): "Execution #55 failed". Never for a dry run or a hidden card. A click opens the executions.
- **A rule with the action *Notify*** (the rules of a lane, of the board, the retention rules and the guards): `Rule "Ship it" was executed`, always a success, never what the rule did.
- **A watched card** (below).
- **You or a script**, over `POST /api/notifications`, `POST /api/v1/notifications` or the MCP tool `send_notification`.

## Watching a card

Open a card and choose **Watch card** in the rail (the bookmark symbol). A small window lists the types you can be told about; the usual four are chosen to begin with:

| Type | You are told when |
|------|-------------------|
| Run ended (chosen) | an execution of the card ended: the same box as above, which then leads to the card's history |
| Lane changed (chosen) | the card went to another lane |
| Comment added (chosen) | a comment was written |
| Archived or restored (chosen) | the card was archived or taken out of the archive |
| State changed | the state of the card changed |
| Title changed, Description changed | the title or the description changed (the box never shows the text) |
| Labels changed, Parent card changed, Field changed | the labels, the parent card or a field changed |
| Pinned or unpinned | the card was pinned or unpinned |
| Guard acted | a guard fired on a run of the card |

You need at least one type. *Watch* saves, the entry then reads **Watching** and is pressed; open it again to change the types or to **Stop watching**. A rule that was executed is not a type:
it belongs to the rule, not to the card.

**What you do yourself in the browser is not reported.** Agents, rules, pipelines, the API and MCP are. (A script that uses the browser's own API without an access token cannot be told
apart from you and is silent too; with a token it is reported.) A click on the box of a watched card opens that card on its **History** tab.

## What you missed

If no page of the application is open when something of a chosen type happens to a watched card, it is **kept**. The next time a page opens, **one box** lists the cards it concerns, the
newest first, as numbers with their count (`#55 ×3`). It stays until you close it (its button or **Escape**); there is no bell and no page of its own. A click on a card goes straight to its
History tab. What you have seen (a card you clicked, or everything when you close the box) is forgotten. At most 200 entries are kept per person; the oldest drop.

Only the card, the type, the time and a short hint (the lane or state a card went to, how a run ended) are kept, never a title, a description or a comment. Both tables belong to the acting
person ([ADR-131](../architecture/adr/131-core-distributions-slots-and-discovery.md)). "No page is open" means that nothing is connected to the event stream `GET /api/events`; a change in the few seconds
between a reload and the new connection is neither shown nor kept.

## Over the API

`GET`, `PUT` and `DELETE /api/tasks/{ref}/watch` (the browser) and `/api/v1/artifacts/{ref}/watch`, `GET /api/notifications/missed` and `POST /api/notifications/missed/seen` (both) are
described in the [API reference](api-reference.md#notifications-apiv1notifications-adr-143). They answer 403 when no person acts for the request (a managed token).
