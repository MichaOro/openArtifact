"""The Artifact node of the second shape (ADR-154): Operator, Resource and what they need, run on the run's own card or on another one.

Only the operator *Get* is there: it reads, so the dry run runs it for real. The comments are read the way the first shape reads them (the
transcript, its limits); the rest is read with one call of the artifact gateway and told as a short text (``output``) and as data. A body
(or a field value) that does not fit what a run keeps of ``data`` is not cut: it is a text file of the node, ``card_body.md`` /
``card_value.md``, and ``data.body`` holds the marker that says where it went (ADR-142, ADR-146; a reference to it reads the whole text).
A run that cannot keep files (the action a guard runs) fails with that said, instead of losing the text.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from openartifact.comments.schemas import CommentRead
from openartifact.engine.artifact_runner import (
    DELETED,
    ArtifactsGateway,
    CommentsGateway,
    transcript,
)
from openartifact.engine.context import ContextError, RunView
from openartifact.engine.error_kinds import kind_for_application_status
from openartifact.engine.long_values import spill
from openartifact.engine.results import FileLimits, NodeResult, failed
from openartifact.exceptions import ArtifactError
from openartifact.graph import artifact_operations as ops

#: The prefix of the file a long text of a card is left in: ``card_body.md``, ``card_value.md`` (the bound is ADR-142's).
FILE_PREFIX = "card_"


def card_ref(config: Mapping[str, Any], view: RunView) -> str | None:
    """The number of the other card the node names (its reference worked out), or ``None`` for the run's own card."""
    if ops.value(config, "which_card") != ops.ANOTHER:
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


async def run_card_operation(
    config: Mapping[str, Any],
    *,
    node_name: str,
    view: RunView,
    gateway: CommentsGateway | None,
    artifacts: ArtifactsGateway | None,
    files: FileLimits | None = None,
) -> NodeResult:
    """Do what the second-shape settings of the node say: read one resource of the run's own card or of another one."""
    if artifacts is None or gateway is None or not view.task_id:
        return failed("Artifacts are not available here", kind="unavailable")
    if message := ops.problem(config):
        return failed(message, kind="invalid_input")
    resource = str(ops.value(config, "object"))
    ref: str | None = None
    try:
        ref = card_ref(config, view)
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
        card = await artifacts.read(ref or view.task_id)
        return _read_result(resource, config, card, node_name, view, files or FileLimits())
    except ContextError as error:
        return failed(str(error), kind="invalid_input")
    except ArtifactError as error:
        if error.status == 404:
            what = f"There is no card #{ref}" if ref else "The card of this run does not exist"
            return failed(what, kind="not_found")
        return failed(error.message, kind=kind_for_application_status(error.status))
