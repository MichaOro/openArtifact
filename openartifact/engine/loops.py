"""The loop nodes (card #238, ADR-121): For Each runs a branch of an action definition once for every item of a list.

A loop is **not** a second walk. The graph walk of the engine (``RunEngine._run_definition``) follows one connection after the other and may
visit a node more than once; a For Each is a node that, at each visit, says by which port to leave: ``each`` (the branch, for the next item)
or ``done``. The end of the branch is connected back to the input ``next`` of the For Each, so the walk comes back to it, and the For Each
looks at where the walk came from (:class:`Arrival`) to know whether it starts (``in``) or an item is finished (``next``).

What a loop keeps between its visits lives in the context of the run and nowhere else:

- the **frame** (``RunContext.loop``): ``{"node_id", "kind": "each", "index", "count", "item"}``, what ``${loop.item}``, ``${loop.index}`` and
  ``${loop.count}`` read. It is stored with the context (the item is at most :data:`~openartifact.engine.lists.ITEM_MAX_BYTES`);
- the **state** (``RunContext.loop_state``): the items, where the loop is, what it collected, which items it skipped, when it started. Only in
  memory: a restart ends the run (there is no way to go on in the middle of a loop), so nothing of it is ever stored.

Everything is sequential: one item after the other, in one walk, with one context. A loop is limited by the number of items (the operator's
``list_max_items``), by ``max_minutes`` (checked between two items), by the step limit of the run and by its time limit. Nothing here reads a
reference in an item (the item is data, it is put in, never read again) and nothing is cut without a mark (``engine/lists.py``).
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final, cast

from openartifact.engine.context import ContextError, RunContext, RunView
from openartifact.engine.error_kinds import ErrorKind, is_kind
from openartifact.engine.lists import (
    CUT_MARK,
    OVERFLOW_MODES,
    ListError,
    cut_to,
    item_text,
    join_items,
    parse_list,
    unescape,
)
from openartifact.engine.results import NodeResult, failed
from openartifact.graph.node_types import Ports
from openartifact.models import NodeKind

#: The kinds that are loops: the walk tells them where it came from.
LOOP_KINDS: Final = frozenset({NodeKind.FOR_EACH})
#: The most skipped items a result names (the rest is counted).
MAX_FAILED_LISTED: Final = 20
#: The most characters of an item the step shows (``item_preview``).
PREVIEW_CHARS: Final = 200
#: The most skipped items a ``reason`` spells out.
REASON_LISTED: Final = 3
DEFAULT_MAX_MINUTES: Final = 60
MAX_MINUTES_LIMIT: Final = 1440


def monotonic() -> float:
    """The clock a loop measures its time by; a test moves it."""
    return time.monotonic()


@dataclass(frozen=True)
class Arrival:
    """How the walk came to a loop node: which input it reached and from what."""

    #: ``in`` (the loop starts) or ``next`` (an item is finished).
    target_port: str
    #: The port of the node before by which the walk left it (``fail`` for a node that failed and led to ``next``).
    source_port: str
    #: The reason of the step before.
    reason: str = ""
    #: The outputs of the loop node that have a connection; ``None``: not known (then nothing is checked).
    connected: frozenset[str] | None = None
    #: The error kind of the failure before (set when the step before failed).
    error_kind: str = ""


@dataclass
class ForEachState:
    """What a For Each knows between two visits (``RunContext.loop_state``)."""

    items: list[Any]
    #: The place of the item the branch runs for now, counted from 0.
    position: int = 0
    #: The collected texts (each cut to ``item_limit``) and the number (from 1) of the item each belongs to.
    collected: list[str] = field(default_factory=list)
    numbers: list[int] = field(default_factory=list)
    #: The items that were skipped: ``{"index", "reason", "error_kind"}``.
    skipped: list[dict[str, Any]] = field(default_factory=list)
    started: float = 0.0
    #: The bytes the collected texts take so far (a text as it is, a list as its JSON): the guard against a result that is too large.
    size: int = 0
    #: A collected text was cut, or the later ones were left out because the result is full (``on_overflow: cut``).
    cut: bool = False
    full: bool = False


def _fail(
    context: RunContext,
    node: Mapping[str, Any],
    reason: str,
    kind: ErrorKind,
    data: dict[str, Any] | None = None,
) -> NodeResult:
    """The node fails: what it kept is forgotten (the frame stays readable for what handles the failure)."""
    context.loop_state.pop(str(node["id"]), None)
    return failed(reason, kind=kind, port=Ports.FAIL, data=data)


def _whole_number(config: Mapping[str, Any], key: str, default: int) -> int:
    value = config.get(key)
    if value in (None, ""):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ListError(f"the setting '{key}' is not a whole number") from None


def _preview(item: Any) -> str:
    text = item_text(item)
    return text if len(text) <= PREVIEW_CHARS else text[:PREVIEW_CHARS] + "…"


def _put_frame(context: RunContext, node_id: str, state: ForEachState) -> None:
    """The frame of the loop node for the item it runs for now: replaced where it is, else the innermost."""
    frame = {
        "node_id": node_id,
        "kind": "each",
        "index": state.position + 1,
        "count": len(state.items),
        "item": state.items[state.position],
    }
    for place, existing in enumerate(context.loop):
        if existing.get("node_id") == node_id:
            context.loop[place] = frame
            return
    context.loop.append(frame)


def _each(context: RunContext, node: Mapping[str, Any], state: ForEachState) -> NodeResult:
    """Leave by ``each`` for the item at ``state.position``."""
    node_id = str(node["id"])
    _put_frame(context, node_id, state)
    data = {
        "index": state.position + 1,
        "count": len(state.items),
        "item_preview": _preview(state.items[state.position]),
    }
    return NodeResult("pass", port=Ports.EACH, data=data)


def _start(
    node: Mapping[str, Any], view: RunView, arrival: Arrival, config: Mapping[str, Any]
) -> NodeResult:
    """The arrival at ``in``: read the list and run the branch for its first item (or leave by ``done`` for an empty list)."""
    context = view.context
    node_id = str(node["id"])
    context.loop_state.pop(node_id, None)  # a state of an earlier start of this node is dropped
    context.drop_frame(node_id)
    if arrival.connected is not None and Ports.EACH not in arrival.connected:
        return _fail(
            context,
            node,
            f"The For Each '{node['name']}' has nothing connected to its output 'Each item'",
            "invalid_input",
        )
    source = str(config.get("list") or "")
    if not source.strip():
        return _fail(context, node, "No list is set: say which list to go through", "invalid_input")
    try:
        text = view.render(source)
        items = parse_list(text, "auto", max_items=view.list_max_items)
    except ContextError as error:
        return _fail(context, node, f"Field 'list': {error}", "invalid_input")
    except ListError as error:
        return _fail(context, node, str(error), error.kind)
    state = ForEachState(items=items, started=monotonic())
    if not items:
        return _done(context, node, state, config)
    context.loop_state[node_id] = state
    return _each(context, node, state)


def _collect(
    view: RunView, node: Mapping[str, Any], state: ForEachState, config: Mapping[str, Any]
) -> NodeResult | None:
    """The text ``collect`` makes of the item that is finished, kept for the end; a failed result when the node cannot go on."""
    source = str(config.get("collect") or "")
    if not source.strip() or state.full:
        return None
    context = view.context
    try:
        text = view.render(source)
        item_limit = _whole_number(config, "item_limit", 8 * 1024)
        size_limit = _whole_number(config, "size_limit", 16 * 1024)
        as_list = str(config.get("result") or "text") == "list"
    except ContextError as error:
        return _fail(context, node, f"Field 'collect': {error}", "invalid_input")
    except ListError as error:
        return _fail(context, node, str(error), error.kind)
    text, was_cut = cut_to(text, item_limit)
    state.cut = state.cut or was_cut
    size = len(text.encode("utf-8")) if not as_list else len(_json_text(text).encode("utf-8")) + 1
    number = state.position + 1
    if state.size + size > size_limit:
        if str(config.get("on_overflow") or "fail") == "fail":
            return _fail(
                context,
                node,
                f"The collected text is already {state.size + size} bytes after item {number} of {len(state.items)}; "
                f"the limit is {size_limit} (setting Size limit of the node)",
                "limit_reached",
            )
        state.full = True  # cut: the rest is left out, the text says so at the end
        state.cut = True
        return None
    state.size += size
    state.collected.append(text)
    state.numbers.append(number)
    return None


def _json_text(text: str) -> str:
    return json.dumps(text, ensure_ascii=False, separators=(",", ":"))


def _skipped_reason(state: ForEachState) -> str:
    listed = [f"item {s['index']}: {s['reason']}" for s in state.skipped[:REASON_LISTED]]
    more = len(state.skipped) - len(listed)
    return "; ".join(listed) + (f"; and {more} more" if more > 0 else "")


def _done(
    context: RunContext, node: Mapping[str, Any], state: ForEachState, config: Mapping[str, Any]
) -> NodeResult:
    """Leave by ``done``: the collected texts as the output (or ``data.results``), and the report of the skipped items."""
    node_id = str(node["id"])
    count = len(state.items)
    as_list = str(config.get("result") or "text") == "list"
    try:
        size_limit = _whole_number(config, "size_limit", 16 * 1024)
        on_overflow = str(config.get("on_overflow") or "fail")
        if on_overflow not in OVERFLOW_MODES:
            raise ListError(
                f"'{on_overflow}' is not a way to handle too much text (use: {', '.join(OVERFLOW_MODES)})"
            )
        joined = join_items(
            state.collected,
            separator=unescape(str(config.get("separator", "\\n\\n") or "")),
            item_limit=_whole_number(config, "item_limit", 8 * 1024),
            size_limit=size_limit,
            on_overflow=on_overflow,
            fence=str(config.get("fence") or "untrusted"),
            numbers=state.numbers,
        )
    except ListError as error:
        return _fail(context, node, str(error), error.kind)
    text = joined.text
    if state.full and not as_list:
        # the later texts were left out because the result was full: the text says so with the mark, never silently
        text, _ = cut_to(text + CUT_MARK, size_limit)
    done_count = count - len(state.skipped)
    data: dict[str, Any] = {
        "count": count,
        "collected": len(state.collected),
        "skipped": len(state.skipped),
        "failed": state.skipped[:MAX_FAILED_LISTED],
        "cut": state.cut or joined.cut,
        "size_bytes": len(text.encode("utf-8")) if not as_list else state.size,
    }
    if as_list:
        data["results"] = list(state.collected)
    if state.skipped and str(config.get("if_skipped") or "continue") == "fail":
        first = state.skipped[0]
        kind = str(first.get("error_kind") or "unknown")
        return _fail(
            context,
            node,
            f"{len(state.skipped)} of {count} items were skipped, {_skipped_reason(state)}",
            cast(ErrorKind, kind if is_kind(kind) else "unknown"),
            data,
        )
    context.loop_state.pop(node_id, None)
    context.drop_frame(node_id)
    reason = None
    if state.skipped:
        reason = f"{done_count} of {count} items done, {len(state.skipped)} skipped: {_skipped_reason(state)}"
    elif data["cut"] and as_list:
        reason = "The result is full: the texts of later items are left out of data.results"
    elif data["cut"]:
        reason = f"The collected text was cut (marked {CUT_MARK})"
    return NodeResult(
        "pass",
        port=Ports.DONE,
        output=f"{len(state.collected)} of {count} items" if as_list else text,
        data=data,
        reason=reason,
        keep_bytes=None if as_list else size_limit,
    )


def _next(
    node: Mapping[str, Any], view: RunView, arrival: Arrival, config: Mapping[str, Any]
) -> NodeResult:
    """The arrival at ``next``: the item is finished (collected, or skipped when the node before failed); the next one, or ``done``."""
    context = view.context
    state = context.loop_state.get(str(node["id"]))
    if not isinstance(state, ForEachState):
        return _fail(
            context,
            node,
            f"For Each '{node['name']}' was not started: its Next item input is reached before its Start input",
            "invalid_input",
        )
    if arrival.source_port == Ports.FAIL:
        state.skipped.append(
            {
                "index": state.position + 1,
                "reason": (arrival.reason or "The node failed")[:300],
                "error_kind": arrival.error_kind or "unknown",
            }
        )
    elif (problem := _collect(view, node, state, config)) is not None:
        return problem
    count = len(state.items)
    if state.position + 1 >= count:
        return _done(context, node, state, config)
    limit = max(_whole_number_or(config, "max_minutes", DEFAULT_MAX_MINUTES), 1)
    if monotonic() - state.started > min(limit, MAX_MINUTES_LIMIT) * 60:
        return _fail(
            context,
            node,
            f"For Each '{node['name']}' ran longer than its limit of {limit} minutes: {state.position + 1} of {count} items are finished",
            "timeout",
        )
    state.position += 1
    return _each(context, node, state)


def _whole_number_or(config: Mapping[str, Any], key: str, default: int) -> int:
    try:
        return _whole_number(config, key, default)
    except ListError:
        return default


def run_for_each(node: Mapping[str, Any], view: RunView) -> NodeResult:
    """One visit of a For Each node: by ``view.arrival`` the loop starts (``in``) or an item is finished (``next``)."""
    arrival = view.arrival
    if arrival is None:
        return _fail(
            view.context,
            node,
            "For Each was run without a connection that leads to it",
            "invalid_input",
        )
    config = node.get("config") or {}
    if arrival.target_port == Ports.NEXT:
        return _next(node, view, arrival, config)
    return _start(node, view, arrival, config)
