"""The Artifact node (ADR-055): reads or writes the comments of the artifact the run belongs to, and of no other.

"Get comments" turns the newest comments into a readable transcript (the node output, at most the node's own limits) and
into ``data.comments`` (``author``, ``kind``, ``body``, ``at``); "Add comment" writes one under the node's name, marked as
written by a run, with the execution it came from. "Ask the user" writes the same, as a comment of the kind ``question`` (ADR-103): nothing waits,
the run goes on as wired, and the question stays open on the card until someone answers it. "Ask yes or no" (ADR-105) only hands the text back here
(``data.approval_text``): the engine writes the question with what the answer needs to carry on in this pipeline and ends the run at the node (``engine/resume.py``).
The artifact is never a setting: a node cannot reach another card.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol

from openartifact.comments.schemas import BODY_MAX_LENGTH, CommentRead
from openartifact.engine.context import NODE_OUTPUT_LIMIT_BYTES, ContextError, RunView
from openartifact.engine.error_kinds import kind_for_application_status
from openartifact.engine.results import NodeResult, failed
from openartifact.exceptions import ArtifactError

GET = "Get comments"
ADD = "Add comment"
ASK = "Ask the user"
ASK_YES_NO = "Ask yes or no"
CUT_MARK = "…[cut]"
#: The transcript stays under the node's output limit (4 KiB) with room for the cut mark.
TRANSCRIPT_BYTES = NODE_OUTPUT_LIMIT_BYTES - 96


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

    Every body is cut to ``max_chars``; the transcript (headers included) is at most ``max_total`` characters and
    ``TRANSCRIPT_BYTES`` bytes, and the newest comment is kept before an older one.
    """
    blocks: list[tuple[str, dict[str, str]]] = []
    used = 0
    for comment in reversed(comments):
        body = _cut(comment.body.strip(), max_chars)
        block = f"[{_at(comment)}] {_who(comment)}:\n{body}"
        size = len(block) + 2
        if blocks and (used + size > max_total or len((block).encode()) + used > TRANSCRIPT_BYTES):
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
    blocks.reverse()
    text = "\n\n".join(b for b, _ in blocks)
    raw = text.encode()
    if len(raw) > TRANSCRIPT_BYTES:
        text = raw[:TRANSCRIPT_BYTES].decode("utf-8", errors="ignore") + CUT_MARK
    return text, [d for _, d in blocks], len(comments) - len(blocks)


async def run_artifact(
    config: Mapping[str, Any],
    *,
    node_name: str,
    view: RunView,
    gateway: CommentsGateway | None,
    author_factory: Any,
) -> NodeResult:
    """Do what the node's operation says on the comments of the run's own artifact."""
    if gateway is None or not view.task_id:
        return failed("Comments are not available here", kind="unavailable")
    operation = str(config.get("operation") or GET)
    try:
        if operation in (ADD, ASK, ASK_YES_NO):
            asking = operation in (ASK, ASK_YES_NO)
            what = "question" if asking else "comment"
            text = view.render(str(config.get("text") or "")).strip("\r\n")
            if not text.strip():
                return failed(f"The {what} is empty", kind="invalid_input")
            if len(text) > BODY_MAX_LENGTH:
                return failed(
                    f"The {what} is too long (at most {BODY_MAX_LENGTH} characters)",
                    kind="invalid_input",
                )
            if (
                operation == ASK_YES_NO
            ):  # the engine writes it (with the block that lets the answer carry on) and ends the run here
                return NodeResult(
                    "pass",
                    output=f"Question asked as {node_name}: waiting for the answer",
                    data={"approval_text": text},
                )
            author = author_factory("run", node_name, view.execution_id)
            if asking:
                made = await gateway.add(view.task_id, text, author, kind="question")
            else:
                made = await gateway.add(view.task_id, text, author)
            return NodeResult(
                "pass",
                output=f"{what.capitalize()} added as {node_name}",
                data={"id": made.id},
            )
        if operation != GET:
            return failed(f"Unknown operation: {operation[:60]}", kind="invalid_input")
        limit = int(config.get("limit") or 20)
        found = await gateway.comments(view.task_id, limit)
    except ContextError as error:
        return failed(str(error), kind="invalid_input")
    except ArtifactError as error:
        return failed(error.message, kind=kind_for_application_status(error.status))
    text, data, left_out = transcript(
        found, int(config.get("max_chars") or 800), int(config.get("max_total") or 3500)
    )
    note = (
        f"({left_out} older comment{'s' if left_out != 1 else ''} left out)\n" if left_out else ""
    )
    return NodeResult(
        "pass",
        output=(note + text) if found else "No comments yet",
        data={"comments": data, "count": len(data), "left_out": left_out},
    )
