"""The loop nodes (cards #238 and #239, ADR-121 and ADR-122): For Each runs a branch of an action definition once for every item of a list,
Repeat runs it round after round until the branch leaves it or a limit is reached.

A loop is **not** a second walk. The graph walk of the engine (``RunEngine._run_definition``) follows one connection after the other and may
visit a node more than once; a For Each is a node that, at each visit, says by which port to leave: ``each`` (the branch, for the next item)
or ``done``. The end of the branch is connected back to the input ``next`` of the For Each, so the walk comes back to it, and the For Each
looks at where the walk came from (:class:`Arrival`) to know whether it starts (``in``) or an item is finished (``next``). A Repeat is the same
shape with another rule: ``round`` (the branch, once more), ``limit`` (a limit is reached), and the same ``in`` and ``next``.

What a loop keeps between its visits lives in the context of the run and nowhere else:

- the **frame** (``RunContext.loop``): ``{"node_id", "kind": "each", "index", "count", "item"}``, what ``${loop.item}``, ``${loop.index}`` and
  ``${loop.count}`` read; for a Repeat ``{"node_id", "kind": "repeat", "round", "max_rounds"}``, what ``${loop.round}`` and
  ``${loop.max_rounds}`` read. It is stored with the context (the item is at most :data:`~openartifact.engine.lists.ITEM_MAX_BYTES`);
- the **state** (``RunContext.loop_state``): the items, where the loop is, what it collected, which items it skipped, when it started (a
  Repeat: the round, the measures, the rounds without progress, when it started). Only in memory: a restart ends the run (there is no way to
  go on in the middle of a loop), so nothing of it is ever stored.

Everything is sequential: one item (or round) after the other, in one walk, with one context. A loop is limited by the number of items (the
operator's ``list_max_items``) or of rounds (the operator's ``loop_max_rounds`` and the setting ``max_rounds``), by ``max_minutes`` (checked
between two items or rounds), by the step limit of the run and by its time limit. Nothing here reads a
reference in an item (the item is data, it is put in, never read again) and nothing is cut without a mark (``engine/lists.py``).
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Final, cast

from openartifact.engine.context import (
    ContextError,
    ItemScope,
    RunContext,
    RunView,
    references_in,
)
from openartifact.engine.error_kinds import ErrorKind, is_kind
from openartifact.engine.lists import (
    CUT_MARK,
    KEPT_IN_CONTEXT_BYTES,
    OVERFLOW_MODES,
    ListError,
    cut_to,
    item_text,
    join_items,
    joined_limits,
    parse_list,
    unescape,
)
from openartifact.engine.results import NodeResult, failed
from openartifact.graph.node_types import Ports
from openartifact.models import NodeKind

#: The kinds that are loops: the walk tells them where it came from.
LOOP_KINDS: Final = frozenset({NodeKind.FOR_EACH, NodeKind.REPEAT})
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
    #: The items that collected nothing because the collect text reads a node (or a variable) that did not run (was not set) for them:
    #: ``{"index", "what"}``. Not a failure, so not in ``skipped``.
    not_reached: list[dict[str, Any]] = field(default_factory=list)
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
    context.item_scopes.pop(str(node["id"]), None)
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
    scope = context.item_scopes.setdefault(node_id, ItemScope())
    scope.next_item()  # what ran in the item before is not what ran in this one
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
    context.item_scopes.pop(node_id, None)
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
    if (what := _unreached(view, str(node["id"]), source)) is not None:
        state.not_reached.append({"index": state.position + 1, "what": what})
        return None
    try:
        text = view.render(source)
        item_limit, size_limit, notes = joined_limits(config, "Longest text")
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
                "; ".join(
                    [
                        f"The collected text is already {state.size + size} bytes after item {number} of {len(state.items)}; "
                        f"the limit is {size_limit} (setting Size limit of the node)",
                        *notes,
                    ]
                ),
                "limit_reached",
            )
        state.full = True  # cut: the rest is left out, the text says so at the end
        state.cut = True
        return None
    state.size += size
    state.collected.append(text)
    state.numbers.append(number)
    return None


def _unreached(view: RunView, node_id: str, source: str) -> str | None:
    """What the collect text reads that did not happen in the item that is finished, spelled for a person; ``None`` when all of it did.

    A node reference is not reached when the node has no result at all, or ran in an earlier item of this loop and not in this one (its
    result is the one of that earlier item). Likewise a variable that was set in an earlier item and not in this one. What ran or was set
    before the loop (and so is no result of an item) is read as it always was; ``${loop...}``, ``${input...}``, ``${card...}`` and ``${now}`` are
    not about a node."""
    context = view.context
    scope = context.item_scopes.get(node_id)
    if scope is None:
        return None
    for _text, ref, _problem in references_in(source):
        if ref is None:
            continue
        if ref.kind == "var":
            if ref.name in scope.seen_vars and ref.name not in scope.vars:
                return f"the variable '{ref.name}' was not set"
        elif ref.kind == "node":
            if ref.node_id:
                entry = context.entry_of(ref.node_id)
                marks = {ref.node_id}
                found = view.index.by_id.get(ref.node_id)
                label = found.name if found is not None else ref.node_id
            else:
                try:
                    view.index.lookup(ref.name)
                except ContextError:
                    continue  # an unknown or ambiguous name: the render fails and says so
                entry = context.nodes.get(ref.name)
                marks = {ref.name}
                label = str(entry["name"]) if entry is not None else ref.name
                if entry is not None and isinstance(entry.get("id"), str):
                    marks = {str(entry["id"])}
            if entry is None:
                if view.index.by_id.get(ref.node_id) is None and ref.node_id:
                    continue  # a node that does not exist: the render fails and says so
                return f"the node {label} did not run"
            if marks & scope.seen_nodes and not marks & scope.nodes:
                return f"the node {label} did not run"
    return None


def _not_reached_reason(state: ForEachState) -> str:
    listed = [f"item {s['index']}: {s['what']}" for s in state.not_reached[:REASON_LISTED]]
    more = len(state.not_reached) - len(listed)
    return f"{len(state.not_reached)} left out ({'; '.join(listed)}{f'; and {more} more' if more > 0 else ''})"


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
    notes: list[str] = []
    try:
        item_limit, size_limit, notes = joined_limits(config, "Longest text")
        on_overflow = str(config.get("on_overflow") or "fail")
        if on_overflow not in OVERFLOW_MODES:
            raise ListError(
                f"'{on_overflow}' is not a way to handle too much text (use: {', '.join(OVERFLOW_MODES)})"
            )
        joined = join_items(
            state.collected,
            separator=unescape(str(config.get("separator", "\\n\\n") or "")),
            item_limit=item_limit,
            size_limit=size_limit,
            on_overflow=on_overflow,
            fence=str(config.get("fence") or "untrusted"),
            numbers=state.numbers,
        )
    except ListError as error:
        return _fail(context, node, "; ".join([str(error), *notes]), error.kind)
    text = joined.text
    if state.full and not as_list:
        # the later texts were left out because the result was full: the text says so with the mark, never silently
        text, _ = cut_to(text + CUT_MARK, size_limit)
    done_count = count - len(state.skipped)
    data: dict[str, Any] = {
        "count": count,
        "collected": len(state.collected),
        "skipped": len(state.skipped),
        "not_reached": len(state.not_reached),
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
    context.item_scopes.pop(node_id, None)
    context.drop_frame(node_id)
    reason = None
    if state.skipped:
        reason = f"{done_count} of {count} items done, {len(state.skipped)} skipped: {_skipped_reason(state)}"
        if state.not_reached:
            reason += f"; {_not_reached_reason(state)}"
    elif state.not_reached:
        reason = f"{count} items, {len(state.collected)} collected, {_not_reached_reason(state)}"
        if data["cut"]:
            reason += (
                f"; the collected text was cut (marked {CUT_MARK})"
                if not as_list
                else "; the result is full"
            )
    elif data["cut"] and as_list:
        reason = "The result is full: the texts of later items are left out of data.results"
    elif data["cut"]:
        reason = f"The collected text was cut (marked {CUT_MARK})"
    if notes:  # a size setting larger than a value kept whole now: the size in effect counted (ADR-178 addendum 1)
        reason = "; ".join([reason, *notes] if reason else notes)
    return NodeResult(
        "pass",
        port=Ports.DONE,
        output=f"{len(state.collected)} of {count} items" if as_list else text,
        data=data,
        reason=reason,
        keep_bytes=None if as_list else min(size_limit, KEPT_IN_CONTEXT_BYTES),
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


# ── Repeat (card #239, ADR-122) ──────────────────────────────────────

DEFAULT_MAX_ROUNDS: Final = 5
MAX_ROUNDS_SETTING_LIMIT: Final = 100
DEFAULT_PATIENCE: Final = 2
MAX_PATIENCE: Final = 10
#: Why a Repeat leaves by ``limit`` (``data.stop_reason``).
STOP_MAX_ROUNDS: Final = "max_rounds"
STOP_NO_PROGRESS: Final = "no_progress"
STOP_TIME: Final = "time"
#: A measure is a plain number written the way a person writes it; nothing else (no ``nan``, no ``1_000``, no hex) and nothing that large.
_MEASURE: Final = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d{1,3})?")
MEASURE_MAX_CHARS: Final = 40
MEASURE_LIMIT: Final = Decimal("1e15")
#: The most characters of a text that is not a number the failure quotes.
QUOTED_CHARS: Final = 80


@dataclass
class RepeatState:
    """What a Repeat knows between two visits (``RunContext.loop_state``)."""

    #: The most rounds this run allows: the smaller of the setting of the node and the operator's ``loop_max_rounds``.
    max_rounds: int
    #: What the node itself allows (the setting, 1 to 100); more than ``max_rounds`` when the operator's limit is the lower one.
    configured: int
    #: The round that runs now, counted from 1.
    round: int = 1
    #: The measure at the end of every round so far (empty without a ``metric``).
    metrics: list[Decimal] = field(default_factory=list)
    #: How many rounds in a row did not improve by ``min_improvement`` (the first measure is only the baseline).
    stalled: int = 0
    started: float = 0.0


@dataclass(frozen=True)
class _Rule:
    """The progress rule of a Repeat: what it measures and how much better a round has to be."""

    metric: str
    lower_is_better: bool
    min_improvement: Decimal
    patience: int


def _plain(value: Decimal) -> int | float:
    """A measure as it is written to the result: a whole number as an int, else a float."""
    return int(value) if value == value.to_integral_value() else float(value)


def _rule(config: Mapping[str, Any]) -> _Rule:
    """The progress rule of the settings; :class:`ListError` for a setting that makes no sense (said in the first round, not at the last)."""
    direction = str(config.get("direction") or "lower")
    if direction not in ("lower", "higher"):
        raise ListError(f"'{direction}' is not a direction (use: lower, higher)")
    raw = config.get("min_improvement")
    try:
        improvement = Decimal("1") if raw in (None, "") else Decimal(str(raw).strip())
    except InvalidOperation:
        raise ListError("the setting 'min_improvement' is not a number") from None
    if not improvement.is_finite() or improvement < 0:
        raise ListError("the setting 'min_improvement' is not a number of 0 or more")
    patience = _whole_number(config, "patience", DEFAULT_PATIENCE)
    return _Rule(
        str(config.get("metric") or ""),
        direction == "lower",
        improvement,
        max(1, min(patience, MAX_PATIENCE)),
    )


def _measure(view: RunView, node: Mapping[str, Any], source: str) -> Decimal:
    """The measure the setting ``metric`` stands for now, as a number; :class:`ContextError` or :class:`ListError` when it is none."""
    try:
        text = view.render(source).strip()
    except ContextError as error:
        raise ListError(f"Field 'metric': {error}") from error
    if len(text) > MEASURE_MAX_CHARS or not _MEASURE.fullmatch(text):
        shown = text if len(text) <= QUOTED_CHARS else text[:QUOTED_CHARS] + "…"
        raise ListError(f"Field 'metric' is not a number: '{shown}' (it must give a plain number)")
    value = Decimal(text)
    if abs(value) > MEASURE_LIMIT:
        raise ListError(f"Field 'metric' is not a usable number: '{text}'")
    return value


def _round_data(state: RepeatState, stop_reason: str | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "round": state.round,
        "max_rounds": state.max_rounds,
        "metrics": [_plain(m) for m in state.metrics],
        "stalled": state.stalled,
    }
    if stop_reason is not None:
        data["stop_reason"] = stop_reason
    return data


def _put_round_frame(context: RunContext, node_id: str, state: RepeatState) -> None:
    """The frame of the Repeat for the round it runs now: replaced where it is, else the innermost."""
    frame = {
        "node_id": node_id,
        "kind": "repeat",
        "round": state.round,
        "max_rounds": state.max_rounds,
    }
    for place, existing in enumerate(context.loop):
        if existing.get("node_id") == node_id:
            context.loop[place] = frame
            return
    context.loop.append(frame)


def _round(context: RunContext, node: Mapping[str, Any], state: RepeatState) -> NodeResult:
    """Leave by ``round`` for the round at ``state.round``."""
    _put_round_frame(context, str(node["id"]), state)
    return NodeResult("pass", port=Ports.ROUND, data=_round_data(state))


def _repeat_start(
    node: Mapping[str, Any], view: RunView, arrival: Arrival, config: Mapping[str, Any]
) -> NodeResult:
    """The arrival at ``in``: the first round (what an earlier start of this node kept is dropped)."""
    context = view.context
    node_id = str(node["id"])
    context.loop_state.pop(node_id, None)
    context.drop_frame(node_id)
    if arrival.connected is not None and Ports.ROUND not in arrival.connected:
        return _fail(
            context,
            node,
            f"The Repeat '{node['name']}' has nothing connected to its output 'Run round'",
            "invalid_input",
        )
    try:
        _rule(config)  # a setting that makes no sense is said now, not after the last round
        configured = max(
            1,
            min(_whole_number(config, "max_rounds", DEFAULT_MAX_ROUNDS), MAX_ROUNDS_SETTING_LIMIT),
        )
    except ListError as error:
        return _fail(context, node, str(error), error.kind)
    state = RepeatState(
        max_rounds=max(1, min(configured, view.loop_max_rounds)),
        configured=configured,
        started=monotonic(),
    )
    context.loop_state[str(node["id"])] = state
    return _round(context, node, state)


def _stop_text(state: RepeatState, rule: _Rule, reason: str, minutes: int) -> str:
    if reason == STOP_NO_PROGRESS:
        shown = ", ".join(str(_plain(m)) for m in state.metrics[-(rule.patience + 1) :])
        direction = "down" if rule.lower_is_better else "up"
        return (
            f"the measure did not go {direction} by {_plain(rule.min_improvement)} in {rule.patience} rounds in a row "
            f"(last values: {shown})"
        )
    if reason == STOP_TIME:
        return f"the time of {minutes} minutes is used up"
    text = f"the limit of {state.max_rounds} rounds is reached"
    if state.configured > state.max_rounds:
        text += f" (the operator's limit; the node allows {state.configured})"
    return text


def _leave_by_limit(
    context: RunContext,
    node: Mapping[str, Any],
    arrival: Arrival,
    state: RepeatState,
    rule: _Rule,
    reason: str,
    minutes: int,
) -> NodeResult:
    """A limit is reached: leave by ``limit`` when something is connected there, else fail with a message that says why and what to do."""
    data = _round_data(state, reason)
    why = _stop_text(state, rule, reason, minutes)
    name = str(node["name"])
    if arrival.connected is None or Ports.LIMIT not in arrival.connected:
        return _fail(
            context,
            node,
            f"Repeat '{name}' stopped after {state.round} rounds without leaving through its condition "
            f"(stop reason: {reason}): {why}. Connect its output 'Limit reached' to go on from here",
            "limit_reached",
            data,
        )
    context.loop_state.pop(str(node["id"]), None)
    context.drop_frame(str(node["id"]))
    return NodeResult(
        "pass",
        port=Ports.LIMIT,
        data=data,
        reason=f"Repeat '{name}' stopped after {state.round} rounds (stop reason: {reason}): {why}",
    )


def _repeat_next(
    node: Mapping[str, Any], view: RunView, arrival: Arrival, config: Mapping[str, Any]
) -> NodeResult:
    """The arrival at ``next``: a round is over. In this order: measure it, apply the progress rule, the limit of rounds, the time, then the next round."""
    context = view.context
    state = context.loop_state.get(str(node["id"]))
    if not isinstance(state, RepeatState):
        return _fail(
            context,
            node,
            f"Repeat '{node['name']}' was not started: its Next round input is reached before its Start input",
            "invalid_input",
        )
    try:
        rule = _rule(config)
        if rule.metric.strip():
            state.metrics.append(_measure(view, node, rule.metric))
    except ListError as error:
        return _fail(context, node, str(error), error.kind)
    if rule.metric.strip() and len(state.metrics) >= 2:
        previous, now = state.metrics[-2], state.metrics[-1]
        gain = previous - now if rule.lower_is_better else now - previous
        state.stalled = 0 if gain >= rule.min_improvement else state.stalled + 1
        if state.stalled >= rule.patience:
            return _leave_by_limit(context, node, arrival, state, rule, STOP_NO_PROGRESS, 0)
    if state.round >= state.max_rounds:
        return _leave_by_limit(context, node, arrival, state, rule, STOP_MAX_ROUNDS, 0)
    minutes = min(
        max(_whole_number_or(config, "max_minutes", DEFAULT_MAX_MINUTES), 1), MAX_MINUTES_LIMIT
    )
    if monotonic() - state.started > minutes * 60:
        return _leave_by_limit(context, node, arrival, state, rule, STOP_TIME, minutes)
    state.round += 1
    return _round(context, node, state)


def run_repeat(node: Mapping[str, Any], view: RunView) -> NodeResult:
    """One visit of a Repeat node: by ``view.arrival`` the loop starts (``in``) or a round is over (``next``)."""
    arrival = view.arrival
    if arrival is None:
        return _fail(
            view.context,
            node,
            "Repeat was run without a connection that leads to it",
            "invalid_input",
        )
    config = node.get("config") or {}
    if arrival.target_port == Ports.NEXT:
        return _repeat_next(node, view, arrival, config)
    return _repeat_start(node, view, arrival, config)
