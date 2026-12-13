---
id: api-cards
title: Cards, lanes and comments
summary: The calls of /api/v1 for cards (artifacts), lanes and comments - paths, methods, bodies and answers, how to repeat a create safely, and the messages with their cures - with a complete example from a new lane to a comment.
order: 2020
since: 0.1.0
tags: [api, artifacts, cards, lanes, comments, create, patch, delete, idempotency-key, archive, status, curl]
---

# Cards, lanes and comments

This page lists the calls for the board: artifacts (cards), lanes and comments. The examples use `curl`; in them `$OA` is the address of the application (for example `http://localhost:2909`) and `$TOKEN` is a token ([Getting in](api-access.md)). Every call that sends a body needs the header `Content-Type: application/json`. A card is addressed by `{ref}`: its **number** (`12`) or its **id**.

## Lanes

A lane is a column of the board ([Board and cards](board-and-cards.md)). In requests a card's lane is the field **`status`**, and it takes a lane by its **title** or its **id**.

| Call | What it does |
|------|--------------|
| `GET /api/v1/lanes` | The lanes in order, each with `id`, `title`, `position`, `hue`, `style` (`normal` or `finished`), `artifact_count`, `deletable`, `collapsed` and `meaning`. |
| `POST /api/v1/lanes` | Adds a lane at the end. Body `{"title": "Checking"}`; status 201, the answer is **all lanes**. A title has 1 to 40 characters; there are at most 12 lanes; two lanes may not have the same title. |
| `PUT /api/v1/lanes/{lane}` | Changes a lane (`lane` is its id or title). Body with at least one of `title`, `style`, `collapsed`. The answer is all lanes. |
| `POST /api/v1/lanes/order` | Puts the lanes in a new order. Body `{"lanes": ["Done", "Backlog", ...]}`: every lane once, by title or id. |
| `DELETE /api/v1/lanes/{lane}` | Deletes an empty lane. The answer is the remaining lanes. |

Messages (status 422 unless noted): `Another lane is already called "Done".`, `Unknown style 'weird'. Valid styles: normal, finished` and `Every lane must be named exactly once; missing: In Progress.` A lane that holds cards, and the last lane, are not deleted: status 409, "A lane can only be deleted when it contains no artifacts."

## Cards

| Call | What it does |
|------|--------------|
| `GET /api/v1/artifacts` | All cards in board order. Query: `archived` (`exclude` default, `include`, `only`), `sort` (`archived_at`, `title`) with `order` (`asc`, `desc`), `limit` (1 to 500), `offset`, `parent` (only the children of a card), `label` (repeat it for cards with all of the labels), `open_questions`. The header `X-Total-Count` holds the number of matches. |
| `POST /api/v1/artifacts` | Creates a card; status 201. It is **not started**. |
| `GET /api/v1/artifacts/{ref}` | One card. |
| `PATCH /api/v1/artifacts/{ref}` | Changes a card; only the fields you send. |
| `DELETE /api/v1/artifacts/{ref}` | Deletes a card; status 204. |
| `POST /api/v1/artifacts/{ref}/archive` and `.../unarchive` | Puts a card into the archive and back. |

**Body of a create.** `title` (required, up to 255 characters), `body` (up to 100,000 characters by default, the content length: [Numeric limits](references-limits.md)), `status` (the lane; empty means the first lane), `state`, `labels` (a list of names or ids), `pinned`, `parent_id`, `pipeline_id`, `stage_id`, `action_id` (the pipeline to start with later), `fields` (the artifact fields as `{name: value}`, checked now). A key that is not in this list is refused with status 422 ("Extra inputs are not permitted").

**Body of a change.** The same names plus `before_id` (put the card before another one), `labels_add`, `labels_remove` and `archive` (true: archive after the other changes). At least one field is needed. Everything sent is checked first and done together, or nothing is done. `fields` are merged into the stored ones; `null` as a value clears one.

**The answer** is the card: among its keys `id`, `number`, `title`, `body`, `body_resolved` (the body with references like `${card.title}` filled in; `null` without a body), `preview` (the first words), `status` and `lane_id` (the id of the lane), `lane_name`, `state_name`, `labels`, `pinned`, `parent_id`, `pipeline_id`, `stage_id`, `action_id`, `fields`, `created_by` (`api` for a card made here), `created_at`, `updated_at` and `archived_at`. A list answers the same keys for each card.

A card that a **run works on** cannot change lane, parent, pipeline, fields or archive, and cannot be deleted: status 409, "The artifact is being processed". Stop the run first ([Pipelines, runs and executions](api-runs.md)).

### Repeat a create safely

A script that creates cards may be run twice by mistake. Send the header **`Idempotency-Key`** (1 to 160 characters) with the create: the same key with the same body answers with the card made the first time and makes no second one. The same key with another body is refused: status 422, "This idempotency key was used for another request". A key is kept for 24 hours.

## Comments

| Call | What it does |
|------|--------------|
| `GET /api/v1/artifacts/{ref}/comments` | The comments of a card, oldest first. |
| `POST /api/v1/artifacts/{ref}/comments` | Adds a comment: body `{"body": "text"}` (1 to 100,000 characters, Markdown stored as written); status 201. |
| `PATCH /api/v1/artifacts/{ref}/comments/{comment_id}` | Changes the text, `{"body": "..."}`. Only the writer may (the same kind and name of author), and never an answer or a question. |
| `DELETE /api/v1/artifacts/{ref}/comments/{comment_id}` | Deletes a comment; status 204; the same rule. |

A comment has `id`, `task_id`, `body`, `author_kind` (`api` here), `author`, `execution_id`, `kind` (`comment`, `question`, `answer`), `editable`, `deletable` and the times. The `author` is the **name of the access token** you used, or `api` for the environment token (which may also pass `author`). An empty body is refused (422, "A comment cannot be empty").

## A card from start to finish

A new lane, a card in it, the same create repeated, a move, a comment and a read.

```
curl -s -X POST $OA/api/v1/lanes \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"title": "Checking"}'
```

The answer is the list of all lanes; the new one is last:

```json
{"title": "Checking", "position": 3, "style": "normal", "artifact_count": 0, "deletable": true}
```

```
curl -s -X POST $OA/api/v1/artifacts \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -H "Idempotency-Key: notes-1" \
  -d '{"title": "Check the release notes", "body": "Notes for ${card.title}", "status": "Checking"}'
```

Status 201. The interesting keys of the answer:

```json
{"number": 1, "title": "Check the release notes", "body": "Notes for ${card.title}", "body_resolved": "Notes for Check the release notes", "lane_name": "Checking", "state_name": "Open", "created_by": "api"}
```

The same command again returns the same card with the same `number` and creates none. Move it and comment on it:

```
curl -s -X PATCH $OA/api/v1/artifacts/1 \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"status": "Done"}'
```

```
curl -s -X POST $OA/api/v1/artifacts/1/comments \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"body": "Checked."}'
```

```json
{"body": "Checked.", "author_kind": "api", "author": "api", "kind": "comment", "editable": true}
```

```
curl -s -H "Authorization: Bearer $TOKEN" $OA/api/v1/artifacts/1
```

The card now has `"lane_name": "Done"`.

## Typical mistakes

| Status and text | Cause and cure |
|-----------------|----------------|
| 404 `Artifact not found` | A number or id that does not exist. |
| 422 `Unknown lane 'Nowhere'. Lanes: Backlog, In Progress, Done` | `status` is neither a title nor an id of a lane. The message lists the lanes. |
| 422 with `"loc": ["body", "title"]`, `"msg": "Field required"` | The create has no `title`. A list answers a body that does not fit the shape, with the place and the problem of each field. |
| 422 `At least one field to change is required` | The change body is empty. |
| 409 `The artifact is being processed` | A run works on the card. Stop it, or wait. |

## Related pages

[Board and cards](board-and-cards.md); [Pipelines, runs and executions](api-runs.md); [Errors and status codes](api-errors.md).
