"""What the Artifact node does to artifacts, through the artifact service (ADR-111): the engine's :class:`ArtifactsGateway`.

The node hands over its list of changes with the values rendered (``graph/artifact_changes.py``); this turns it into ONE update (or one
create) of the service, which checks everything first and then does it in one transaction. Names are resolved the way the API and MCP
resolve them: a lane, a state, a label by name; a parent by its number; pipeline, stage and action by name. A field's value is text and is
read as what the field holds (a number, true or false, a list for a multiple choice), so the field's own check can say what does not fit.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Mapping
from typing import Any

from pydantic import ValidationError

from openartifact.artifact_fields.service import ArtifactFieldService
from openartifact.comments.schemas import Author
from openartifact.engine import family_runner
from openartifact.engine.end_actions import EndAction
from openartifact.exceptions import ArtifactError
from openartifact.models import CreatedBy, RunStatus, StartedBy
from openartifact.tasks.schemas import TaskCreate, TaskRead, TaskUpdate
from openartifact.tasks.service import ARCHIVED, BEING_PROCESSED, START_WAITING, ArtifactService
from openartifact.tasks.wakes import NOT_WOKEN, CardWakes

logger = logging.getLogger(__name__)

#: Why the service refused to delete a card, in the words the node says it with (ADR-157): the card is named, and what the user does about it is told.
_NOT_DELETED = {
    ARCHIVED: "it is archived, and an archived card can only be read",
    BEING_PROCESSED: "a run is working on it",
    START_WAITING: "a start of it is waiting in the queue; stop that start first",
}


def _named(items: list[dict[str, Any]], wanted: str, what: str) -> dict[str, Any]:
    for item in items:
        if wanted in (item["id"], item.get("slug")) or str(item["name"]).lower() == wanted.lower():
            return item
    names = ", ".join(str(i["name"]) for i in items) or "none"
    raise ArtifactError(422, f"Unknown {what} '{wanted[:60]}'. Available: {names}")


def _field_value(spec: Any, text: str) -> Any:
    """The text of a *Set field* as what the field holds; empty clears it (it then reads as the default)."""
    if text.strip() == "":
        return None
    if spec is None or spec.kind == "text":
        return text
    if spec.kind == "choice" and not spec.multiple:
        return text.strip()
    try:
        return json.loads(text)
    except ValueError:
        if spec.kind == "choice":  # several values, written as a, b, c
            return [part.strip() for part in text.split(",") if part.strip()]
        return text  # the field's check says what is wrong


class NodeArtifacts:
    """The artifacts as the Artifact node sees them."""

    def __init__(
        self,
        service: ArtifactService,
        fields: ArtifactFieldService,
        public_url: str = "",
        wakes: Callable[[], CardWakes] | None = None,
    ) -> None:
        self._service = service
        self._fields = fields
        self._base = public_url.rstrip("/")
        self._wakes = wakes

    def _card(self, card: TaskRead) -> dict[str, Any]:
        found: dict[str, Any] = {
            "number": card.number,
            "title": card.title,
            "url": f"{self._base}/?artifact={card.number}",
            "lane": card.lane_name or card.status,  # the name (ADR-090), never the storage key
        }
        if card.warnings:
            found["warnings"] = list(card.warnings)
        return found

    async def _payload(self, changes: list[dict[str, str]]) -> dict[str, Any]:
        """The fields of one update (or create) of the service for a list of changes."""
        payload: dict[str, Any] = {}
        specs: dict[str, Any] | None = None
        target: dict[str, str] = {}
        for row in changes:
            key, value = row["change"], row.get("value", "")
            if key == "title":
                payload["title"] = value
            elif key == "body":
                payload["body"] = value if value.strip() else None
            elif key == "lane":
                payload["status"] = value
            elif key == "state":
                payload["state"] = value
            elif key == "add_label":
                payload.setdefault("labels_add", []).append(value)
            elif key == "remove_label":
                payload.setdefault("labels_remove", []).append(value)
            elif key == "parent":
                number = value.lstrip("#")
                if not number.isdigit():
                    raise ArtifactError(422, f"'{number[:40]}' is not the number of a card")
                try:
                    payload["parent_id"] = (await self._service.get(number)).id
                except ArtifactError as error:
                    raise ArtifactError(422, f"Parent #{number}: {error.message}") from error
            elif key == "no_parent":
                payload["parent_id"] = None
            elif key in ("pipeline", "stage", "action"):
                target[key] = value
            elif key == "field":
                if specs is None:
                    specs = {f.name: f for f in (await self._fields.list_fields()).fields}
                name = row["field"]
                if name not in specs:
                    known = ", ".join(sorted(specs)) or "none"
                    raise ArtifactError(422, f"Unknown field '{name[:40]}'. Fields: {known}")
                payload.setdefault("fields", {})[name] = _field_value(specs[name], value)
            elif key in ("pin", "unpin"):
                payload["pinned"] = key == "pin"
            elif key == "archive":
                payload["archive"] = True
        if target:
            chosen = _named(await self._service.pipelines(), target["pipeline"], "pipeline")
            payload["pipeline_id"], payload["stage_id"], payload["action_id"] = (
                chosen["id"],
                None,
                None,
            )
            if "stage" in target:
                stage = _named(chosen["stages"], target["stage"], "stage")
                payload["stage_id"] = stage["id"]
                if "action" in target:
                    payload["action_id"] = _named(stage["actions"], target["action"], "action")[
                        "id"
                    ]
        return payload

    async def read(self, ref: str) -> dict[str, Any]:
        """What the operator Get reads of a card (ADR-154): number, title, the raw body, the names of its labels, state, lane and parent, the pin and
        every artifact field with its value, else its default. An archived card is read like any other (only writing refuses it)."""
        card = await self._service.get(ref)
        parent: dict[str, Any] | None = None
        if card.parent_id:
            try:
                above = await self._service.get(card.parent_id)
                parent = {"number": above.number, "title": above.title}
            except ArtifactError:  # the parent went between the two reads: the card has none now
                parent = None
        fields: dict[str, Any] = {}
        for spec in (await self._fields.list_fields()).fields:
            value = card.fields.get(spec.name)
            fields[spec.name] = spec.default if value is None else value
        return {
            "number": card.number,
            "title": card.title,
            "body": card.body,
            "labels": [label.name for label in card.labels],
            "status": card.state_name,
            "lane": card.lane_name or card.status,
            "parent": parent,
            "pinned": card.pinned,
            "fields": fields,
        }

    async def update(
        self, ref: str, changes: list[dict[str, str]], author: Author, run: str | None
    ) -> dict[str, Any]:
        payload = await self._payload(changes)
        try:
            update = TaskUpdate(**payload)
        except ValidationError as error:
            raise ArtifactError(422, _first(error)) from None
        return self._card(await self._service.update(ref, update, actor=author, run=run))

    async def create(
        self, changes: list[dict[str, str]], author: Author, key: str | None
    ) -> dict[str, Any]:
        payload = await self._payload(changes)
        pinned = payload.pop("pinned", None)
        payload["labels"] = payload.pop("labels_add", None)
        try:
            data = TaskCreate(**{k: v for k, v in payload.items() if v is not None or k == "body"})
        except ValidationError as error:
            raise ArtifactError(422, _first(error)) from None
        made = await self._service.create(data, created_by=CreatedBy.ACTION, actor=author, key=key)
        if pinned and not made.pinned:
            made = await self._service.update(made.id, TaskUpdate(pinned=True), actor=author)
        return self._card(made)

    async def archive(self, ref: str, author: Author, run: str | None) -> dict[str, Any]:
        return self._card(await self._service.archive(ref, author, run=run))

    async def delete(self, ref: str, author: Author, run: str) -> dict[str, Any]:
        card = await self._service.get(ref)
        try:
            await self._service.delete(ref, run=run)
        except ArtifactError as error:
            if error.status == 409 and error.message in _NOT_DELETED:
                raise ArtifactError(
                    409, f"Card #{card.number} is not deleted: {_NOT_DELETED[error.message]}"
                ) from None
            raise
        return self._card(card)

    def is_deleted(self, task_id: str) -> bool:
        return self._service.deferred_end(task_id) == EndAction.DELETE

    # ── the family of a card (ADR-182, ``engine/family_runner.py``) ──

    async def children(self, ref: str) -> dict[str, Any]:
        """What Get Children reads: the counts of the board (ADR-109), and the children that are not archived with their lane and whether each is done."""
        card = await self._service.get(ref)
        listed = await self._service.list_all(
            parent=card.id, sort="number", order="asc", limit=family_runner.CHILDREN_LISTED + 1
        )
        shown = listed[: family_runner.CHILDREN_LISTED]
        return {
            "number": card.number,
            "children_total": card.children_total,
            "children_done": card.children_done,
            "all_children_done": card.all_children_done,
            "children": [{**self._card(child), "done": child.phase == "done"} for child in shown],
            "left_out": len(listed) - len(shown),
        }

    async def start(self, ref: str, own: str) -> dict[str, Any]:
        """What Start Processing does: start another card with the pipeline, stage and action it has. The card of the run and every card above it are refused
        (a card does not start itself, going up is the wake, ADR-182 section 2.6)."""
        target = await self._service.get(ref)
        mine = await self._service.get(own)
        if target.id == mine.id:
            raise ArtifactError(
                422, f"Card #{target.number} is the card of this run: a card does not start itself"
            )
        above, seen = mine.parent_id, {mine.id}
        while above is not None and above not in seen:
            seen.add(above)
            if above == target.id:
                raise ArtifactError(
                    422,
                    f"Card #{target.number} is above the card of this run: Start processing does not go up, wake the parent instead",
                )
            above = (await self._service.get(above)).parent_id
        run = await self._service.start(target.id, started_by=StartedBy.SYSTEM)
        return {
            **self._card(await self._service.get(target.id)),
            "queued": run.status == RunStatus.QUEUED,
            "run": run.execution_number,
        }

    async def wake_parent(self, task_id: str, place: Mapping[str, str] | None) -> dict[str, Any]:
        """What Wake Parent does: the wake service decides by the state of the parent and says what it did; the place (names) is turned into ids first, a name
        that is not there is a broken setting (an error of the node). ``counted``: whether the card of the run lies in a done lane now."""
        if self._wakes is None:
            raise ArtifactError(409, "Waking a parent is not available here")
        try:
            ids = await self._place(place) if place else None
        except ArtifactError:
            raise  # a name that is not there is a broken setting: an error of the node
        except Exception:  # the names could not be read: the wake is no error of the child, it says that it did not happen
            logger.exception("The place of the wake of artifact %s could not be read", task_id)
            return {
                "outcome": NOT_WOKEN,
                "parent": None,
                "reason": "the place of the wake could not be read",
                "counted": False,
            }
        try:
            counted = (await self._service.get(task_id)).phase == "done"
        except (
            Exception
        ):  # the card could not be read: the wake goes on, uncounted (the step says so)
            logger.exception("The card %s could not be read before it woke its parent", task_id)
            counted = False
        woken = await self._wakes().wake_parent(task_id, place=ids)
        return {
            "outcome": woken.outcome,
            "parent": woken.parent,
            "reason": woken.detail,
            "counted": counted,
        }

    async def _place(self, place: Mapping[str, str]) -> dict[str, str]:
        """The pipeline, stage and action of a wake's place, by name or id, as ids."""
        chosen = _named(await self._service.pipelines(), place["pipeline"], "pipeline")
        found = {"pipeline_id": chosen["id"]}
        if "stage" in place:
            stage = _named(chosen["stages"], place["stage"], "stage")
            found["stage_id"] = stage["id"]
            if "action" in place:
                found["action_id"] = _named(stage["actions"], place["action"], "action")["id"]
        return found


def _first(error: ValidationError) -> str:
    """The first problem of a payload, in the words of the schema (without pydantic's prefix)."""
    found = error.errors()[0]
    where = ".".join(str(p) for p in found.get("loc", ()) if p != "__root__")
    message = str(found.get("msg", "invalid")).removeprefix("Value error, ")
    return f"{where}: {message}" if where else message
