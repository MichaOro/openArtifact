"""The Artifact node (ADR-055, ADR-111): works on the comments of the run's own artifact, or on artifacts themselves.

The resource *Comment*: "Get comments" turns the newest comments into a readable transcript (the node output, whole by default; a lower
limit of the node cuts with a mark) and into ``data.comments`` (``author``, ``kind``, ``body``, ``at``); "Add comment" writes one under the node's name, marked as
written by a run, with the execution it came from. "Ask the user" (ADR-103, ADR-150) and "Ask yes or no" (ADR-105) only hand the text back here
(``data.approval_text``; ``data.free_text`` for the first): the engine writes the question, a comment of the kind ``question``, with what the answer needs to carry on in this
pipeline and ends the run at the node (``engine/resume.py``). The answer starts a new run from the node. Where the node is no step of a run (the action a guard
runs) the engine writes the question as a plain one and passes on.
Comments are only ever of the run's own artifact.

The resource *Artifact* (ADR-111): "Create artifact" makes a card from the list of changes; "Update artifact" applies the list to this card
or another one, checked first and done together; "Archive artifact" archives this card (when the run ends) or another one; "Delete
artifact" deletes this card when the run ends, only with *Allow deleting* on, and never another card. After that, every operation of the
run on its card but creating is refused. The run of the card may change it although it is locked for everybody else.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol

from openartifact.comments.schemas import BODY_MAX_LENGTH, CommentRead
from openartifact.engine.context import WHOLE_VALUE_LIMIT_BYTES, ContextError, RunView
from openartifact.engine.error_kinds import kind_for_application_status
from openartifact.engine.limits import content_chars, content_too_long, whole_value_bytes
from openartifact.engine.results import FileLimits, NodeResult, failed
from openartifact.exceptions import ArtifactError
from openartifact.graph import artifact_changes, artifact_operations

GET = "Get comments"
ADD = "Add comment"
ASK = "Ask the user"
ASK_YES_NO = "Ask yes or no"
CREATE = "Create artifact"
UPDATE = "Update artifact"
ARCHIVE = "Archive artifact"
DELETE = "Delete artifact"
#: The operations of the resource *Artifact*.
ARTIFACT_OPERATIONS = (CREATE, UPDATE, ARCHIVE, DELETE)
ANOTHER = "Another artifact"
DELETED = "The artifact of this run is deleted: it goes when the run ends"
CUT_MARK = "…[cut]"
#: The longest transcript (bytes of UTF-8): what a run keeps whole of one text beside its context (ADR-142, second pass). It was the 4 KiB the context keeps of an output, which
#: cut a comment of the standard length; a reference reads the whole output (ADR-174). The defaults of the two settings, characters per comment and in total, are the standard
#: length of a comment and this bound, so by default nothing is cut. ``TRANSCRIPT_BYTES`` and ``TRANSCRIPT_CHARS`` are the values at the default size: the node reads the
#: size of a value kept whole in effect (``whole_value_bytes()``, in a run the one the execution froze, ADR-178).
TRANSCRIPT_BYTES = WHOLE_VALUE_LIMIT_BYTES
#: The default and the most of the setting *Characters per comment* at the default sizes: the length of a content text, which the node reads in effect
#: (``content_chars()``, the manifest's ``content``, ADR-178 addendum 3).
COMMENT_CHARS = BODY_MAX_LENGTH
TRANSCRIPT_CHARS = WHOLE_VALUE_LIMIT_BYTES


class CommentsGateway(Protocol):
    """What the node needs of the comment service (a protocol: the service imports the engine)."""

    async def comments(self, ref: str, newest: int | None = None) -> list[CommentRead]: ...

    async def add(
        self,
        ref: str,
        body: str,
        author: Any,
        kind: str = "comment",
        resume: dict[str, Any] | None = None,
    ) -> CommentRead: ...

    async def resume_of(self, ref: str, comment_id: str) -> dict[str, Any] | None: ...


class ArtifactsGateway(Protocol):
    """What the node needs of the artifact service (a protocol: the service imports the engine). A card is answered as ``{number, title,
    url, lane}``; a refusal is an :class:`ArtifactError` with words for people."""

    async def update(
        self, ref: str, changes: list[dict[str, str]], author: Any, run: str | None
    ) -> dict[str, Any]: ...

    async def create(
        self, changes: list[dict[str, str]], author: Any, key: str | None
    ) -> dict[str, Any]: ...

    async def archive(self, ref: str, author: Any, run: str | None) -> dict[str, Any]: ...

    async def delete(self, ref: str, author: Any, run: str) -> dict[str, Any]: ...

    async def read(self, ref: str) -> dict[str, Any]: ...

    def is_deleted(self, task_id: str) -> bool: ...


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: max(limit - len(CUT_MARK), 0)] + CUT_MARK


def _at(comment: CommentRead) -> str:
    return comment.created_at.strftime("%Y-%m-%d %H:%M")


def _who(comment: CommentRead) -> str:
    """``author (author kind)``; a question or an answer says so too (ADR-103): ``You (user, answer)``."""
    extra = f", {comment.kind}" if comment.kind != "comment" else ""
    return f"{comment.author} ({comment.author_kind}{extra})"


def comment_blocks(comments: list[CommentRead]) -> str:
    """All the comments, oldest first, one block each: ``<author> (<kind>), <date time>: <text>`` (an agent's input
    of the part Comments, ADR-064); no limit of its own, the caller refuses a text that is too large."""
    return "\n\n".join(f"{_who(c)}, {_at(c)}: {c.body.strip()}" for c in comments)


def transcript(
    comments: list[CommentRead], max_chars: int, max_total: int
) -> tuple[str, list[dict[str, str]], int]:
    """The newest comments that fit, as text and as data (oldest first), and how many older ones were left out.

    Every body is cut to ``max_chars`` (marked); the transcript (headers included) is at most ``max_total`` characters and
    the size of a value kept whole in bytes (``TRANSCRIPT_BYTES`` at the default size), and the newest comment is kept before an older one. With the defaults (``COMMENT_CHARS``, ``TRANSCRIPT_CHARS``) a
    comment is whole: the cut is what the author asks for with a lower setting.
    """
    most_bytes = whole_value_bytes()
    blocks: list[tuple[str, dict[str, str]]] = []
    used = 0
    used_bytes = 0
    for comment in reversed(comments):
        body = _cut(comment.body.strip(), max_chars)
        block = f"[{_at(comment)}] {_who(comment)}:\n{body}"
        size = len(block) + 2
        size_bytes = len(block.encode()) + 2
        if blocks and (used + size > max_total or used_bytes + size_bytes > most_bytes):
            break
        if not blocks and size > max_total:
            block = _cut(block, max_total)
        blocks.append(
            (
                block,
                {
                    "author": comment.author,
                    "kind": comment.author_kind,
                    "type": comment.kind,
                    "body": body,
                    "at": comment.created_at.isoformat(),
                },
            )
        )
        used += size
        used_bytes += size_bytes
    blocks.reverse()
    text = "\n\n".join(b for b, _ in blocks)
    raw = text.encode()
    if len(raw) > most_bytes:
        text = raw[:most_bytes].decode("utf-8", errors="ignore") + CUT_MARK
    return text, [d for _, d in blocks], len(comments) - len(blocks)


def checked_text(view: RunView, raw: str, what: str) -> str:
    """The text of a comment or a question with its references worked out; an empty one or one that is too long raises :class:`ContextError`
    (``what`` is ``comment`` or ``question``)."""
    text = view.render(raw).strip("\r\n")
    if not text.strip():
        raise ContextError(f"The {what} is empty")
    if too_long := content_too_long(len(text)):
        raise ContextError(f"The {what} is too long: {too_long}")
    return text


def question_result(node_name: str, text: str, *, free_text: bool) -> NodeResult:
    """What a node that asks a question hands to the engine: the text, and ``free_text`` when the answer is a text (not yes or no)."""
    return NodeResult(
        "pass",
        output=f"Question asked as {node_name}: waiting for the answer",
        data={"approval_text": text, **({"free_text": True} if free_text else {})},
    )


async def add_comment(
    gateway: CommentsGateway,
    view: RunView,
    text: str,
    node_name: str,
    author_factory: Any,
    what: str = "comment",
) -> NodeResult:
    """Write ``text`` as a comment of the run's own card, as the run (the node's name, the execution it came from)."""
    author = author_factory("run", node_name, view.execution_id)
    made = await gateway.add(view.task_id or "", text, author)
    return NodeResult(
        "pass", output=f"{what.capitalize()} added as {node_name}", data={"id": made.id}
    )


async def run_artifact(
    config: Mapping[str, Any],
    *,
    node_name: str,
    view: RunView,
    gateway: CommentsGateway | None,
    author_factory: Any,
    artifacts: ArtifactsGateway | None = None,
    node_id: str = "",
    files: FileLimits | None = None,
) -> NodeResult:
    """Do what the node's operation says: on the comments of the run's own artifact, or on an artifact. A node without an ``operation`` has the
    settings of the second shape (ADR-154) and is run by ``artifact_card_runner``."""
    if artifact_operations.is_new_shape(config):
        from openartifact.engine.artifact_card_runner import (
            run_card_operation,
        )  # it imports this module's gateways

        return await run_card_operation(
            config,
            node_name=node_name,
            view=view,
            gateway=gateway,
            artifacts=artifacts,
            files=files,
            author_factory=author_factory,
            node_id=node_id,
        )
    operation = str(config.get("operation") or GET)
    if operation in ARTIFACT_OPERATIONS:
        return await _artifact_operation(
            operation, config, node_name, node_id, view, artifacts, author_factory
        )
    if gateway is None or not view.task_id:
        return failed("Comments are not available here", kind="unavailable")
    if artifacts is not None and artifacts.is_deleted(view.task_id):
        return failed(DELETED, kind="not_found")
    try:
        if operation in (ADD, ASK, ASK_YES_NO):
            asking = operation in (ASK, ASK_YES_NO)
            what = "question" if asking else "comment"
            text = checked_text(view, str(config.get("text") or ""), what)
            if asking:  # the engine writes it (with the block that lets the answer carry on) and ends the run here
                return question_result(node_name, text, free_text=operation == ASK)
            return await add_comment(gateway, view, text, node_name, author_factory, what)
        if operation != GET:
            return failed(f"Unknown operation: {operation[:60]}", kind="invalid_input")
        limit = int(config.get("limit") or 20)
        found = await gateway.comments(view.task_id, limit)
    except ContextError as error:
        return failed(str(error), kind="invalid_input")
    except ArtifactError as error:
        return failed(error.message, kind=kind_for_application_status(error.status))
    text, data, left_out = transcript(
        found,
        int(config.get("max_chars") or content_chars()),
        int(config.get("max_total") or whole_value_bytes()),
    )
    note = (
        f"({left_out} older comment{'s' if left_out != 1 else ''} left out)\n" if left_out else ""
    )
    return NodeResult(
        "pass",
        output=(note + text) if found else "No comments yet",
        data={"comments": data, "count": len(data), "left_out": left_out},
    )


def rendered_changes(config: Mapping[str, Any], view: RunView) -> list[dict[str, str]]:
    """The node's list of changes with its references filled in (a reference that cannot be resolved raises :class:`ContextError`)."""
    stored = artifact_changes.normalise(config.get("changes") or [])
    rendered: list[dict[str, str]] = []
    for row in stored:
        done = dict(row)
        if "value" in done:
            done["value"] = view.render(done["value"])
            if done["change"] != "body":
                done["value"] = done["value"].strip()
        if "field" in done:
            done["field"] = view.render(done["field"]).strip()
        rendered.append(done)
    return rendered


def target_of(config: Mapping[str, Any], view: RunView) -> str | None:
    """The card an *Update* or *Archive* works on: the number of another card (rendered), or ``None`` for the run's own card."""
    if config.get("target") != ANOTHER:
        return None
    number = view.render(str(config.get("target_card") or "")).strip().lstrip("#")
    if not number:
        raise ArtifactError(422, "Name the other card by its number")
    if not number.isdigit():
        raise ArtifactError(422, f"'{number[:40]}' is not the number of a card")
    return number


def _card_result(
    verb: str, card: Mapping[str, Any], warnings: list[str] | None = None
) -> NodeResult:
    note = f" ({'; '.join(warnings)})" if warnings else ""
    return NodeResult(
        "pass",
        output=f"{verb} #{card['number']} {card['title']}{note}",
        data={k: card[k] for k in ("number", "title", "url", "lane") if k in card},
    )


async def _artifact_operation(
    operation: str,
    config: Mapping[str, Any],
    node_name: str,
    node_id: str,
    view: RunView,
    artifacts: ArtifactsGateway | None,
    author_factory: Any,
) -> NodeResult:
    """Create, update, archive or delete an artifact (ADR-111); a refusal fails the node with its reason and changes nothing."""
    if artifacts is None or not view.task_id:
        return failed("Artifacts are not available here", kind="unavailable")
    author = author_factory("run", node_name, view.execution_id)
    try:
        if operation == CREATE:
            changes = rendered_changes(config, view)
            if problem := artifact_changes.run_problem(changes, creating=True):
                return failed(problem, kind="invalid_input")
            # a retry of this node in this run makes no second card; a later visit of the node, or a new run, makes a new one
            earlier = view.context.data_of(node_id) or {}
            visit = int(earlier.get("visit", 0)) + 1
            key = f"run:{view.execution_id}:{node_id}:{visit}" if view.execution_id else None
            made = await artifacts.create(changes, author, key)
            result = _card_result("Created", made)
            return NodeResult(
                "pass", output=result.output, data={**(result.data or {}), "visit": visit}
            )
        own_deleted = artifacts.is_deleted(view.task_id)
        if operation == DELETE:
            if own_deleted:
                return failed(DELETED, kind="not_found")
            if not config.get("allow_delete"):
                return failed(
                    "Deleting is off: switch on Allow deleting to delete the card of this run",
                    kind="permission_denied",
                )
            gone = await artifacts.delete(view.task_id, author, view.execution_id or "")
            return _card_result("Deleted when the run ends:", gone)
        ref = target_of(config, view)
        if ref is None and own_deleted:
            return failed(DELETED, kind="not_found")
        if operation == ARCHIVE:
            archived = await artifacts.archive(ref or view.task_id, author, view.execution_id)
            return _card_result("Archived", archived, archived.get("warnings"))
        changes = rendered_changes(config, view)
        if problem := artifact_changes.run_problem(changes, creating=False):
            return failed(problem, kind="invalid_input")
        changed = await artifacts.update(ref or view.task_id, changes, author, view.execution_id)
        return _card_result("Updated", changed, changed.get("warnings"))
    except ContextError as error:
        return failed(str(error), kind="invalid_input")
    except ValueError as error:
        return failed(str(error), kind="invalid_input")
    except ArtifactError as error:
        return failed(error.message, kind=kind_for_application_status(error.status))
