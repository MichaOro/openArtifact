"""What the model reads of the conversation of an agent node, as pure functions over the list of messages.

The node keeps the whole conversation (the prompts, what the model answered, every tool result up to the limit the step keeps,
16 KiB). Each request is made from a *view* of it, so the prompt does not grow from turn to turn by everything every tool ever
returned: a result is cut at ``result_chars`` for the model, and the results of the rounds before the last ``keep_rounds`` are
shortened to ``older_chars``. The step (the history of the run) always shows the full result, so nobody has to guess what the model
saw: the view is what it read, the step is what the tool returned.

A *round* is one answer of the model that called tools, with the results that followed it.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

#: The rounds whose results the model still reads in full (up to the result limit); older ones are shortened.
KEEP_ROUNDS = 2
#: What remains of a result of an older round.
OLDER_RESULT_CHARS = 1500
#: The view for the final answer after a limit or a failed request: small, so the request can be answered at all.
WRAP_UP_RESULT_CHARS = 3000
WRAP_UP_OLDER_CHARS = 600
#: The estimate of a size in tokens: one token is about this many characters (the same everywhere the trace shows an estimate).
CHARS_PER_TOKEN = 4
#: The notes a cut result ends with: they tell the split how many results the model read shortened.
CUT_NOTE = (
    "cut for the model: {rest} more characters; the step keeps the result as far as it is kept"
)
SHORTENED_NOTE = "shortened: an earlier result of {total} characters"
_CUT_MARKERS = ("\n[cut for the model:", "\n[shortened:")


def _cut(content: str, keep: int, note: str) -> str:
    if len(content) <= keep:
        return content
    return (
        f"{content[:keep].rstrip()}\n[{note.format(rest=len(content) - keep, total=len(content))}]"
    )


def as_read(content: str, result_chars: int) -> str:
    """A tool result as the model reads it in the round it came in: cut at ``result_chars`` with the note it got (:data:`CUT_NOTE`)."""
    return _cut(content, result_chars, CUT_NOTE)


#: What starts the line of the system after a tool result (``hints`` of :func:`shape_messages`); :func:`request_split` counts it apart.
HINT_OPEN = "\n[System note: "


def shape_messages(
    messages: list[dict[str, Any]],
    *,
    result_chars: int,
    older_chars: int = OLDER_RESULT_CHARS,
    keep_rounds: int = KEEP_ROUNDS,
    hints: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """The messages as the model reads them: tool results cut, older rounds shortened, a hint added to the results it is for
    (``hints`` by tool call id). Returns a new list; ``messages`` itself is not changed."""
    hints = hints or {}
    round_of: dict[int, int] = {}  # index of a tool message -> number of its round
    rounds = 0
    for index, message in enumerate(messages):
        if message.get("role") == "assistant" and message.get("tool_calls"):
            rounds += 1
        elif message.get("role") == "tool":
            round_of[index] = rounds
    shaped: list[dict[str, Any]] = []
    for index, message in enumerate(messages):
        if message.get("role") != "tool":
            shaped.append(message)
            continue
        content = str(message.get("content") or "")
        if rounds - round_of[index] >= keep_rounds:
            content = _cut(
                content,
                min(older_chars, result_chars),
                SHORTENED_NOTE,
            )
        else:
            content = _cut(
                content,
                result_chars,
                CUT_NOTE,
            )
        if hint := hints.get(str(message.get("tool_call_id"))):
            content = f"{content}{HINT_OPEN}{hint}]"
        shaped.append({**message, "content": content})
    return shaped


def fingerprint(name: str, arguments: str) -> str:
    """What makes two calls the same: the tool and its arguments (the keys in any order, spaces ignored)."""
    import json

    try:
        parsed = json.loads(arguments) if arguments.strip() else {}
        return f"{name}:{json.dumps(parsed, sort_keys=True, separators=(',', ':'), ensure_ascii=False)}"
    except ValueError:
        return f"{name}:{arguments.strip()}"


def estimate_tokens(chars: int) -> int:
    """About how many tokens ``chars`` characters are (an estimate: characters / :data:`CHARS_PER_TOKEN`, rounded up)."""
    return -(-chars // CHARS_PER_TOKEN)


def _chars(message: Mapping[str, Any]) -> int:
    """The characters one message adds to a request: its content, and the tool calls it carries (name and arguments)."""
    content = message.get("content")
    if content is None:
        size = 0  # an answer that only calls tools has no text
    elif isinstance(content, str):
        size = len(content)
    else:  # content in parts
        size = len(json.dumps(content, ensure_ascii=False, separators=(",", ":")))
    for call in message.get("tool_calls") or []:
        size += len(json.dumps(call, ensure_ascii=False, separators=(",", ":")))
    return size


def request_split(
    view: list[dict[str, Any]], tools: list[dict[str, Any]] | None
) -> dict[str, dict[str, int]]:
    """What one request consists of, in characters and estimated tokens (numbers only, never a text): ``fixed`` (the system prompt and
    the first user message, the same in every request), ``tools`` (the descriptions of the tools offered), ``history`` (what the model
    and the loop said since: answers, tool calls, notes) and ``results`` (what the tools returned, as the model reads it, with ``cut``:
    how many of those results were cut or shortened for it)."""
    chars = {"fixed": 0, "tools": 0, "history": 0, "results": 0}
    cut = 0
    first_user_seen = False
    for message in view:
        role = message.get("role")
        size = _chars(message)
        if role == "system":
            chars["fixed"] += size
        elif role == "user" and not first_user_seen:
            first_user_seen = True
            chars["fixed"] += size
        elif role == "tool":
            content = str(message.get("content") or "")
            note = content.rfind(HINT_OPEN) if content.endswith("]") else -1
            if note >= 0:  # the line of the system is not a result: the result is the tool's own
                chars["history"] += len(content) - note
                size -= len(content) - note
            chars["results"] += size
            if any(marker in str(message.get("content") or "") for marker in _CUT_MARKERS):
                cut += 1
        else:
            chars["history"] += size
    if tools:
        chars["tools"] = len(json.dumps(tools, ensure_ascii=False, separators=(",", ":")))
    split = {part: {"chars": n, "tokens": estimate_tokens(n)} for part, n in chars.items()}
    split["results"]["cut"] = cut
    return split
