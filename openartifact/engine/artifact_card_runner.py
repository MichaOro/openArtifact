"""The Artifact node of the second shape (ADR-154): Operator, Resource and what they need, run on the run's own card or on another one.

The operator *Get* reads, so the dry run runs it for real. The comments are read the way the first shape reads them (the
transcript, its limits); the rest is read with one call of the artifact gateway and told as a short text (``output``) and as data. A body
(or a field value) that does not fit what a run keeps of ``data`` is not cut: it is a text file of the node, ``card_body.md`` /
``card_value.md``, and ``data.body`` holds the marker that says where it went (ADR-142, ADR-146; a reference to it reads the whole text).
A run that cannot keep files (the action a guard runs) fails with that said, instead of losing the text.

The operator *Get* of the *Children*, and the operators *Start* (the processing of another card) and *Wake* (the parent of the run's card), are in ``family_runner.py`` (ADR-182);
the first reads, the other two write and are skipped by the dry run.

The operators *Create*, *Update*, *Remove*, *Archive* and *Delete* write (ADR-155, ADR-156, ADR-157), so the dry run skips them. Each is the call the first shape makes for the same thing: a
comment or a question is written the way *Add comment*, *Ask the user* and *Ask yes or no* write them (a question only hands its text to the
engine, which ends the run at the node), a label is put on or taken off with one change of the card, a new card is made from the list of changes of
*Create artifact*, and an *Update* is the one change of the list of *Update artifact* for the same thing (the text, the title, the state, the lane, the parent, a
field, the pin). *Archive* and *Delete* are the first shape's archive and delete for a card: the card of the run is archived or deleted when the run ends, another card (by
its number) at once, through the service that an archive or a delete by hand goes through. *Delete* needs its own switch, ``allow_deleting``. Everything is checked
first, so a value that does not fit changes nothing.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from openartifact.comments.schemas import CommentRead
from openartifact.engine import family_runner
from openartifact.engine.artifact_runner import (
    DELETED,
    ArtifactsGateway,
    CommentsGateway,
    _card_result,
    add_comment,
    checked_text,
    question_result,
    rendered_changes,
    transcript,
)
from openartifact.engine.context import ContextError, RunView
from openartifact.engine.error_kinds import kind_for_application_status
from openartifact.engine.long_values import spill
from openartifact.engine.results import FileLimits, NodeResult, failed
from openartifact.exceptions import ArtifactError
from openartifact.graph import artifact_changes
from openartifact.graph import artifact_operations as ops

#: What *Delete* says when its switch is off: nothing is deleted, and which switch to turn on.
DELETING_OFF = "Deleting is off: switch on Allow deleting to delete a card"

#: The prefix of the file a long text of a card is left in: ``card_body.md``, ``card_value.md`` (the bound is ADR-142's).
FILE_PREFIX = "card_"


def card_ref(config: Mapping[str, Any], view: RunView) -> str | None:
    """The number of the other card the node names (its reference worked out), or ``None`` for the run's own card (and for an operator that
    has no choice of card: what ``which_card`` was left holding is not read)."""
    if not ops.names_another_card(config):
        return None
    number = view.render(str(ops.value(config, "card_number") or "")).strip().lstrip("#")
    if not number:
        raise ArtifactError(422, "Name the other card by its number")
    if not number.isdigit():
        raise ArtifactError(422, f"'{number[:40]}' is not the number of a card")
    return number


def comments_result(found: list[CommentRead], max_chars: int, max_total: int) -> NodeResult:
    """The comments as the transcript and the list the first shape makes of them (the same limits, the same words)."""
    text, data, left_out = transcript(found, max_chars, max_total)
    note = (
        f"({left_out} older comment{'s' if left_out != 1 else ''} left out)\n" if left_out else ""
    )
    return NodeResult(
        "pass",
        output=(note + text) if found else "No comments yet",
        data={"comments": data, "count": len(data), "left_out": left_out},
    )


def _text(value: Any) -> str:
    """A value of a field as text: a switch is true or false, a list its values with a comma, no value nothing."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    return str(value)


def _with_file(
    node_name: str,
    what: str,
    document: dict[str, Any],
    name: str,
    output: str,
    view: RunView,
    files: FileLimits,
) -> NodeResult:
    """``document`` as the data of the node. A text in it that does not fit what a run keeps of data goes to a file of the node, with its marker in
    ``name``; a run that cannot keep files, or a text longer than a file may be, fails and says so (nothing is cut)."""
    kept, left = spill([{"name": name, "type": "text"}], document, prefix=FILE_PREFIX)
    if not left:
        return NodeResult("pass", output=output, data=kept)
    text = left[0].content
    size = len(text.encode("utf-8"))
    if not view.keeps_files:
        return failed(
            f"The {what} is {len(text)} characters, too long to keep in the data of the run, and the files of this node are not kept here "
            "(not in the action of a guard): use the node in an action of a pipeline",
            kind="limit_reached",
        )
    if size > files.max_file_bytes:
        return failed(
            f"The {what} is {size} bytes, longer than the {files.max_file_bytes} bytes a file may have",
            kind="limit_reached",
        )
    path = left[0].path
    result = NodeResult(
        "pass",
        output=output,
        data=kept,
        reason=(
            f"Note: the {what} ({len(text)} characters) is too long for the data of the run, so data.{name} holds a marker and the whole text is "
            f"the file {path} of this node, for later nodes as ${{node:{node_name}.file:{path}}} (${{node.{node_name}.data.{name}}} reads the whole text too)"
        ),
    )
    result.files = list(left)
    return result


def _read_result(
    resource: str,
    config: Mapping[str, Any],
    card: Mapping[str, Any],
    node_name: str,
    view: RunView,
    files: FileLimits,
) -> NodeResult:
    number = card["number"]
    if resource == ops.BODY:
        body = card.get("body") or ""
        return _with_file(
            node_name, "body", {"body": body, "number": number}, "body", body, view, files
        )
    if resource == ops.TITLE:
        return NodeResult(
            "pass", output=card["title"], data={"title": card["title"], "number": number}
        )
    if resource == ops.LABEL:
        names = list(card.get("labels") or [])
        return NodeResult(
            "pass",
            output=", ".join(names) or "No labels",
            data={"labels": names, "count": len(names), "number": number},
        )
    if resource == ops.STATUS:
        status = card.get("status") or ""
        return NodeResult("pass", output=status, data={"status": status, "number": number})
    if resource == ops.LANE:
        lane = card.get("lane") or ""
        return NodeResult("pass", output=lane, data={"lane": lane, "number": number})
    if resource == ops.PARENT:
        parent = card.get("parent")
        if not parent:
            return NodeResult("pass", output="No parent", data={"parent": "", "number": number})
        return NodeResult(
            "pass",
            output=f"#{parent['number']} {parent['title']}",
            data={"parent": str(parent["number"]), "number": number},
        )
    if resource == ops.PIN:
        pinned = bool(card.get("pinned"))
        return NodeResult(
            "pass",
            output="Pinned" if pinned else "Not pinned",
            data={"pinned": pinned, "number": number},
        )
    # an artifact field
    name = view.render(str(ops.value(config, "field_name") or "")).strip()
    if not name:
        raise ArtifactError(422, "Name the artifact field to read")
    fields: Mapping[str, Any] = card.get("fields") or {}
    if name not in fields:
        known = ", ".join(sorted(fields)) or "none"
        raise ArtifactError(422, f"Unknown field '{name[:40]}'. Fields: {known}")
    value = fields[name]
    text = _text(value)
    document: dict[str, Any] = {"field": name, "value": value, "number": number}
    if isinstance(value, str):
        return _with_file(node_name, "field value", document, "value", text, view, files)
    return NodeResult("pass", output=text, data=document)


def label_name(config: Mapping[str, Any], view: RunView) -> str:
    """The name of the label the node puts on or takes off, its references worked out; raises :class:`ContextError` when there is none or it
    is more than one line."""
    name = view.render(str(ops.value(config, "value") or "")).strip()
    if message := ops.label_problem(name):
        raise ContextError(message)
    return name


def new_card_changes(config: Mapping[str, Any], view: RunView) -> list[dict[str, str]]:
    """The list of what a new card gets, its values worked out; raises :class:`ContextError` or ``ValueError`` in plain words when it cannot
    make a card (no title, a change that a new card cannot take)."""
    changes = rendered_changes({"changes": ops.value(config, "new_card")}, view)
    if message := artifact_changes.run_problem(changes, creating=True):
        raise ContextError(message)
    return changes


def update_change(resource: str, config: Mapping[str, Any], view: RunView) -> dict[str, str]:
    """The one change of the first shape's list that an *Update* of ``resource`` is, its values worked out; raises :class:`ContextError` in plain words when
    the value does not fit (a title, a status or a lane without a name, a parent that is no number, a field without a name). No value is a value for a text, a
    field and a parent: an empty text and an empty field are handed on empty, an empty parent is ``no_parent``."""
    if resource == ops.PIN:
        return {"change": "pin" if ops.value(config, "pinned") else "unpin"}
    text = view.render(str(ops.value(config, "value") or ""))
    if resource != ops.BODY:
        text = text.strip()
    if message := ops.update_value_problem(resource, text):
        raise ContextError(message)
    if resource == ops.BODY:
        return {"change": "body", "value": text}
    if resource == ops.PARENT:
        number = text.lstrip("#")
        return {"change": "parent", "value": number} if number else {"change": "no_parent"}
    if resource == ops.FIELD:
        name = view.render(str(ops.value(config, "field_name") or "")).strip()
        if not name:
            raise ContextError("Name the artifact field to update")
        return {"change": "field", "field": name, "value": text}
    return {
        "change": {ops.TITLE: "title", ops.STATUS: "state", ops.LANE: "lane"}[resource],
        "value": text,
    }


def _left_of(card: Mapping[str, Any]) -> dict[str, Any]:
    """What a node leaves of a card that is deleted (or is to be): its number and title, not an address that leads nowhere."""
    return {"number": card["number"], "title": card["title"]}


async def _write(
    operator: str,
    resource: str,
    config: Mapping[str, Any],
    ref: str | None,
    node_name: str,
    node_id: str,
    view: RunView,
    gateway: CommentsGateway,
    artifacts: ArtifactsGateway,
    author_factory: Any,
) -> NodeResult:
    """What *Create*, *Update*, *Remove*, *Archive* and *Delete* do (ADR-155, ADR-156, ADR-157); a refusal raises and nothing was changed."""
    own = view.task_id or ""  # the caller has checked that the run has a card
    if operator == ops.DELETE and not ops.value(config, "allow_deleting"):
        return failed(DELETING_OFF, kind="permission_denied")
    own_gone = artifacts.is_deleted(own)
    if operator == ops.CREATE and resource == ops.CARD:
        changes = new_card_changes(config, view)
        # a retry of this node in this run makes no second card; a later visit of the node, or a new run, makes a new one
        earlier = view.context.data_of(node_id) or {}
        visit = int(earlier.get("visit", 0)) + 1
        key = f"run:{view.execution_id}:{node_id}:{visit}" if view.execution_id else None
        made = await artifacts.create(
            changes, author_factory("run", node_name, view.execution_id), key
        )
        result = _card_result("Created", made)
        return NodeResult(
            "pass", output=result.output, data={**(result.data or {}), "visit": visit}
        )
    if ref is None and own_gone:
        return failed(DELETED, kind="not_found")
    if operator in (ops.ARCHIVE, ops.DELETE):
        author = author_factory("run", node_name, view.execution_id)
        if operator == ops.ARCHIVE:
            archived = await artifacts.archive(ref or own, author, view.execution_id)
            return _card_result("Archived", archived, archived.get("warnings"))
        gone = await artifacts.delete(ref or own, author, view.execution_id or "")
        if ref is None:
            result = _card_result("Deleted when the run ends:", gone)
            return NodeResult("pass", output=result.output, data=_left_of(gone))
        return NodeResult(
            "pass",
            output=_card_result("Deleted", gone).output,
            data=_left_of(gone),
            reason=f"Note: card #{gone['number']} is gone; data.number and data.title are all that is left of it",
        )
    if resource == ops.COMMENT:
        what = ops.what_is_written(config)
        text = checked_text(view, str(ops.value(config, "value") or ""), what)
        if what == "question":
            return question_result(
                node_name, text, free_text=ops.value(config, "write_as") == ops.QUESTION_AS
            )
        return await add_comment(gateway, view, text, node_name, author_factory)
    if operator == ops.UPDATE:
        row = update_change(resource, config, view)
    else:
        change = "add_label" if operator == ops.CREATE else "remove_label"
        row = {"change": change, "value": label_name(config, view)}
    changed = await artifacts.update(
        ref or own,
        [row],
        author_factory("run", node_name, view.execution_id),
        view.execution_id,
    )
    return _card_result("Updated", changed, changed.get("warnings"))


async def run_card_operation(
    config: Mapping[str, Any],
    *,
    node_name: str,
    view: RunView,
    gateway: CommentsGateway | None,
    artifacts: ArtifactsGateway | None,
    files: FileLimits | None = None,
    author_factory: Any = None,
    node_id: str = "",
) -> NodeResult:
    """Do what the second-shape settings of the node say: read one resource of the run's own card or of another one, write a comment, a question or
    a label, make a card, change one thing of a card, take a label off, archive a card or delete it."""
    if artifacts is None or gateway is None or not view.task_id:
        return failed("Artifacts are not available here", kind="unavailable")
    if message := ops.problem(config):
        return failed(message, kind="invalid_input")
    operator = str(ops.value(config, "operator"))
    resource = str(ops.value(config, "object"))
    ref: str | None = None
    try:
        ref = card_ref(config, view)
        if operator in (ops.START, ops.WAKE):  # the family of a card (ADR-182)
            family = artifacts
            if not isinstance(family, family_runner.FamilyGateway):
                return failed("Artifacts are not available here", kind="unavailable")
            if operator == ops.WAKE:
                return await family_runner.wake_result(
                    family, view.task_id, family_runner.place_of(config)
                )
            return await family_runner.start_result(family, ref or "", view.task_id)
        if operator != ops.GET:
            return await _write(
                operator,
                resource,
                config,
                ref,
                node_name,
                node_id,
                view,
                gateway,
                artifacts,
                author_factory,
            )
        if ref is None and artifacts.is_deleted(view.task_id):
            return failed(DELETED, kind="not_found")
        if resource == ops.COMMENT:
            newest = (
                None if ops.value(config, "range") == ops.ALL else int(ops.value(config, "count"))
            )
            found = await gateway.comments(ref or view.task_id, newest)
            return comments_result(
                found, int(ops.value(config, "chars")), int(ops.value(config, "total"))
            )
        if resource == ops.CHILDREN:
            family = artifacts
            if not isinstance(family, family_runner.FamilyGateway):
                return failed("Artifacts are not available here", kind="unavailable")
            return family_runner.children_result(await family.children(ref or view.task_id))
        card = await artifacts.read(ref or view.task_id)
        return _read_result(resource, config, card, node_name, view, files or FileLimits())
    except (ContextError, ValueError) as error:
        return failed(str(error), kind="invalid_input")
    except ArtifactError as error:
        if error.status == 404:
            what = f"There is no card #{ref}" if ref else "The card of this run does not exist"
            return failed(what, kind="not_found")
        return failed(error.message, kind=kind_for_application_status(error.status))
