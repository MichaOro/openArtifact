"""Long texts of the board, read in parts by the assistant (card #429, ADR-125 addendum).

A card body and a comment can hold 100,000 characters (``BODY_MAX_LENGTH``), but the answer of every tool is cut at 16 KiB
(``TOOL_RESULT_LIMIT_BYTES``) and the frame of ``assistant/frame.py`` sits inside that. A cut at the end of the answer says that something
is missing but not how to get it. In the assistant channel a long text is therefore cut BY THE TOOL, at a place the tool chooses, with the
marks ``length`` and ``truncated`` and a ``notice`` that names the way to the rest (``get_comment``, or ``get_artifact`` with ``offset``):

* :func:`fit_part` finds the longest part of a text whose whole answer still fits in :data:`FRAME_ROOM` bytes (UTF-8 and the escapes of
  JSON take more than one byte a character, so ``max_chars`` is an upper bound, never a promise);
* :func:`mark_comments` and :func:`mark_artifact` wrap the runners of the board tools ``list_comments`` and ``get_artifact`` in
  ``build_toolbox``. They only ADD fields (and, for ``get_artifact``, the arguments ``offset`` and ``max_chars``): ``api/board_tools.py`` is
  not touched, so the channels ``mcp`` and ``run`` answer as before.

The tool results of this module are text of others and are framed like every card text (``frame_board_tools`` runs after these wrappers).
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from typing import Any

from openartifact.agents.schemas import TOOL_RESULT_DEFAULT, TOOL_RESULT_MAX, TOOL_RESULT_MIN
from openartifact.agents.tools import TOOL_RESULT_LIMIT_BYTES, Tool
from openartifact.assistant.frame import Run
from openartifact.assistant.tool import AssistantToolError

#: What the JSON of an answer may take so that the frame (two lines, about 130 bytes) and the masking of a credential still fit in the 16 KiB.
FRAME_ROOM = TOOL_RESULT_LIMIT_BYTES - 512
#: ``list_comments``: how many characters of one comment it shows at most, and how many of all comments of one answer.
COMMENT_SHOWN_MAX = 4000
COMMENT_SHOWN_MIN = 100
COMMENTS_SHOWN_TOTAL = 12000
ARGUMENT_ERROR = "invalid_arguments"
OFFSET_ERROR = "offset must be a whole number of 0 or more"
#: The two arguments ``get_artifact`` gets in the assistant channel, for its body.
PAGE_PROPERTIES: dict[str, Any] = {
    "offset": {
        "type": "integer",
        "minimum": 0,
        "description": "The characters of the body to skip (default 0): read the rest of a long body with the offset its body_notice names.",
    },
    "max_chars": {
        "type": "integer",
        "minimum": TOOL_RESULT_MIN,
        "maximum": TOOL_RESULT_MAX,
        "description": f"At most this many characters of the body ({TOOL_RESULT_MIN} to {TOOL_RESULT_MAX}, default {TOOL_RESULT_DEFAULT}); the answer holds fewer when it would be longer than 16 KiB.",
    },
}
PAGE_NOTE = (
    "\nIn the assistant a long body is shown in parts: body_length and body_truncated say whether it is whole, and offset and max_chars "
    "read the rest (body_resolved is left out of a part)."
)


def size(data: Any) -> int:
    """The bytes of the answer as the tool sends it (``json.dumps`` of ``assistant/tool.py`` and of the board tools)."""
    return len(json.dumps(data, ensure_ascii=False, default=str).encode())


def whole_number(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def read_page_arguments(args: dict[str, Any]) -> tuple[int, int]:
    """``(offset, max_chars)`` of a call, or the refusal that tells what is wrong."""
    offset = args.get("offset", 0)
    max_chars = args.get("max_chars", TOOL_RESULT_DEFAULT)
    if not whole_number(max_chars) or not TOOL_RESULT_MIN <= max_chars <= TOOL_RESULT_MAX:
        raise AssistantToolError(
            f"max_chars must be between {TOOL_RESULT_MIN} and {TOOL_RESULT_MAX}", ARGUMENT_ERROR
        )
    if not whole_number(offset) or offset < 0:
        raise AssistantToolError(OFFSET_ERROR, ARGUMENT_ERROR)
    return int(offset), int(max_chars)


def fit_part(
    text: str, offset: int, max_chars: int, answer: Callable[[str], dict[str, Any]]
) -> str:
    """The longest ``text[offset : offset + max_chars]`` (cut at the end) whose ``answer(part)`` is at most :data:`FRAME_ROOM` bytes."""
    wanted = text[offset : offset + max_chars]
    if size(answer(wanted)) <= FRAME_ROOM:
        return wanted
    low, high = (
        0,
        len(wanted),
    )  # the part of `low` characters fits (an empty one always does), the one of `high` does not
    while high - low > 1:
        middle = (low + high) // 2
        if size(answer(wanted[:middle])) <= FRAME_ROOM:
            low = middle
        else:
            high = middle
    return wanted[:low]


def way_on(end: int, what: str) -> str:
    return f" The rest is not shown: {what} offset={end}."


def mark_comments(run: Run) -> Run:
    """``list_comments`` with ``length`` and ``truncated`` on every comment; a long one shows its beginning and a ``notice`` with the way to
    the rest. The shape (a list of comments, every field as before) stays; the answer as a whole fits in the room of one answer."""

    async def wrapped(arguments: dict[str, Any]) -> str:
        result = await run(arguments)
        if result.startswith("Error:"):
            return result
        try:
            rows = json.loads(result)
        except ValueError:
            return result
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            return result
        each = max(
            COMMENT_SHOWN_MIN, min(COMMENT_SHOWN_MAX, COMMENTS_SHOWN_TOTAL // max(len(rows), 1))
        )
        while True:
            marked = [_marked_comment(row, each) for row in rows]
            if size(marked) <= FRAME_ROOM or each <= COMMENT_SHOWN_MIN:
                return json.dumps(marked, ensure_ascii=False, default=str)
            each = max(COMMENT_SHOWN_MIN, each * 4 // 5)

    return wrapped


def _marked_comment(row: dict[str, Any], shown: int) -> dict[str, Any]:
    body = row.get("body")
    if not isinstance(body, str):
        return row
    out = dict(row)
    out["length"] = len(body)
    out["truncated"] = len(body) > shown
    if out["truncated"]:
        out["body"] = body[:shown]
        out["notice"] = f"Characters 0 to {shown} of {len(body)} are shown." + way_on(
            shown, f"call get_comment with comment_id {row.get('id')} and"
        )
    return out


def mark_artifact(run: Run) -> Run:
    """``get_artifact`` with its body read in parts: ``offset`` and ``max_chars`` choose the part, ``body_length`` and ``body_truncated`` mark
    it and ``body_notice`` names the way to the rest. ``body_resolved`` (the body with its references filled in, which can be as long again)
    is kept when the whole answer fits and otherwise left out, with ``body_resolved_omitted``."""

    async def wrapped(arguments: dict[str, Any]) -> str:
        offset, max_chars = read_page_arguments(arguments)
        result = await run({k: v for k, v in arguments.items() if k not in PAGE_PROPERTIES})
        if result.startswith("Error:"):
            return result
        try:
            data = json.loads(result)
        except ValueError:
            return result
        if not isinstance(data, dict) or not isinstance(data.get("body"), str):
            return result
        return json.dumps(page_of(data, offset, max_chars), ensure_ascii=False, default=str)

    return wrapped


def page_of(data: dict[str, Any], offset: int, max_chars: int) -> dict[str, Any]:
    """The card with the part of its body from ``offset``, marked (see :func:`mark_artifact`)."""
    full = str(data["body"])
    if offset and offset >= len(full):
        raise AssistantToolError(
            f"offset {offset} is behind the end of the body ({len(full)} characters)",
            ARGUMENT_ERROR,
        )
    resolved = data.get("body_resolved")

    def answer(part: str, keep_resolved: bool) -> dict[str, Any]:
        end = offset + len(part)
        out = dict(data)
        out["body"] = part
        out["body_length"] = len(full)
        out["body_truncated"] = end < len(full)
        if not keep_resolved and resolved is not None:
            del out["body_resolved"]
            out["body_resolved_omitted"] = True
        if out["body_truncated"] or offset:
            out["body_notice"] = f"Characters {offset} to {end} of {len(full)} are shown." + (
                way_on(end, "call get_artifact again with") if out["body_truncated"] else ""
            )
        return out

    whole = offset == 0 and len(full) <= max_chars
    if whole and size(answer(full, True)) <= FRAME_ROOM:
        return answer(full, True)
    part = fit_part(full, offset, max_chars, lambda p: answer(p, False))
    return answer(part, False)


def mark_board_tools(tools: list[Tool]) -> None:
    """Apply :func:`mark_comments` and :func:`mark_artifact`, in place, to the board tools of the assistant channel."""
    for tool in tools:
        if tool.name == "list_comments":
            tool.run = mark_comments(tool.run)
        elif tool.name == "get_artifact":
            tool.run = _refusing(mark_artifact(tool.run))
            tool.parameters = _with_page(tool.parameters)
            tool.description += PAGE_NOTE


def _with_page(parameters: dict[str, Any]) -> dict[str, Any]:
    found = copy.deepcopy(parameters)
    found.setdefault("properties", {}).update(copy.deepcopy(PAGE_PROPERTIES))
    return found


def _refusing(run: Run) -> Run:
    """A refusal of the page arguments is the tool's error text, like every other refusal of a tool."""

    async def wrapped(arguments: dict[str, Any]) -> str:
        try:
            return await run(arguments)
        except AssistantToolError as error:
            return f"Error: {error}"

    return wrapped


__all__ = [
    "FRAME_ROOM",
    "fit_part",
    "mark_artifact",
    "mark_board_tools",
    "mark_comments",
    "page_of",
    "read_page_arguments",
    "size",
]
