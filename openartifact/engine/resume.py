"""The small block that lets the answer to a question carry on in the SAME pipeline, after the node that asked (ADR-105, ADR-150).

No run is suspended. The question node (*Ask yes or no* or *Ask the user* of the Artifact node) ends its run and keeps, in the question comment, **where** it was asked
(pipeline, stage, action, definition, node) and **the results of the earlier nodes that later nodes refer to** (the "references"), found by reading the
references of the nodes that can run after it. When the question is answered, a NEW run starts at that action, behaves as if everything up to the asking node had
already run (the references are put back into its context, marked ``restored``), puts the answer in as the node's own result and goes on from the node's
*On Pass* connection. The answer to *Ask yes or no* is ``true`` or ``false`` (``data.approved`` and ``data.text``); the answer to *Ask the user* (the block says
``answer: "text"``) is the text itself (``output`` and ``data.text``, no ``approved``).

A **guard's handover** (ADR-110) uses the same block with ``kind: "after"``: the guard stopped the run and asked whether to go on; an approval starts a new run that
goes on after the last *completed* node (or with the next action or stage, or from the trigger of the action when no node of it had completed), with the results that
later nodes refer to put back; no node gets an answer as its result. A rejection starts nothing.

Only references that are spelled out are found: ``${node.NAME...}``, ``${(Name)...}``, ``${node:ID...}`` and ``${var.name}`` in the configuration of a node
(also the inputs a pipeline maps for its actions). What a node reads without saying so (the earlier results an agent is given as context), a name built at
run time and the state of a script are not carried over. Pure: no database, no engine; tests/test_resume.py.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from typing import Any

from openartifact.engine.context import (
    TRUNCATED_MARK,
    NodeIndex,
    RunContext,
    node_key,
    references_in,
)

#: The shape of the block (``v``).
VERSION = 1
#: The block of a guard's handover (``kind``); the block of a yes/no node has no ``kind``.
AFTER = "after"
#: The value of ``answer`` in the block of an *Ask the user* node: the answer is a text, not a decision.
TEXT = "text"
#: One carried result is at most this many characters as JSON; a larger one loses its ``data`` and part of its ``output`` and says it is ``truncated``.
ENTRY_MAX_CHARS = 20_000
#: The whole block is at most this many bytes; a question that would need more is refused when it is asked, never cut.
TOTAL_MAX_BYTES = 100 * 1024
#: What of a result is carried.
ENTRY_KEYS = (
    "id",
    "name",
    "kind",
    "success",
    "outcome",
    "port",
    "exit_code",
    "output",
    "reason",
    "data",
    "attempts",
    "duration_ms",
    "error_kind",
    "at",
    "truncated",
)


class ResumeError(ValueError):
    """The block cannot be made or does not fit the pipeline any more; the message is for the person."""


def _strings(value: Any) -> Iterator[str]:
    """Every text in a configuration (nested lists and objects included)."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def _reachable(definition: Mapping[str, Any], start_id: str) -> set[str]:
    """The nodes of a definition that can run after ``start_id`` (the connections are followed, loops included)."""
    after: dict[str, list[str]] = {}
    for edge in definition["edges"]:
        after.setdefault(edge["source_id"], []).append(edge["target_id"])
    seen: set[str] = set()
    todo = list(after.get(start_id, []))
    while todo:
        node_id = todo.pop()
        if node_id in seen:
            continue
        seen.add(node_id)
        todo.extend(after.get(node_id, []))
    return seen


def references_needed(
    snapshot: Mapping[str, Any], definition_id: str, ask_id: str
) -> tuple[set[str], set[str]]:
    """``(node ids, variable names)`` that nodes which can run after the asking node refer to.

    These nodes are read: those of the asking node's own definition that come after it, all the nodes of the other action definitions (a later action
    may be the one that needs a result) and all the nodes of the pipelines (what a pipeline maps into the inputs of an action). The asking node
    itself is not in the answer: its result is the answer.
    """
    index = NodeIndex.of_snapshot(snapshot)
    definitions: Mapping[str, Any] = snapshot.get("definitions", {})
    nodes: list[Mapping[str, Any]] = []
    for key, definition in definitions.items():
        if key == definition_id:
            after = _reachable(definition, ask_id)
            nodes.extend(n for n in definition["nodes"] if n["id"] in after)
        else:
            nodes.extend(definition["nodes"])
    for pipeline in [snapshot, *snapshot.get("pipelines", {}).values()]:
        nodes.extend(pipeline["nodes"])
    ids: set[str] = set()
    names: set[str] = set()
    for node in nodes:
        for text in _strings(node.get("config") or {}):
            for _, ref, _problem in references_in(text):
                if ref is None:
                    continue
                if ref.kind == "var":
                    names.add(ref.name)
                elif ref.kind == "node":
                    if ref.node_id:
                        ids.add(ref.node_id)
                    else:
                        ids.update(found.node_id for found in index.by_key.get(ref.name, []))
    ids.discard(ask_id)
    return ids, names


def _trim(entry: Mapping[str, Any], output: Any = None, data: Any = None) -> dict[str, Any]:
    """The part of a result that is carried, with its whole ``output`` and its ``data`` when the caller has them (ADR-174: a context that shed the
    data to fit its limit still holds it beside itself); a result that is too large loses its data and part of its output and says so."""
    kept = {key: entry[key] for key in ENTRY_KEYS if key in entry}
    if data is not None and kept.get("data") is None:
        kept["data"] = data
    if isinstance(output, str) and output != entry.get("output"):
        kept["output"] = output
        kept.pop("truncated", None)  # what is carried is the whole output, unless it is cut below
    if len(json.dumps(kept, default=str)) > ENTRY_MAX_CHARS:
        kept["data"] = None
        kept["output"] = (
            f"{str(kept.get('output') or '')[: ENTRY_MAX_CHARS // 4]}\n{TRUNCATED_MARK}"
        )
        kept["truncated"] = True
    return kept


def build(
    context: RunContext,
    snapshot: Mapping[str, Any],
    *,
    pipeline_id: str,
    stage_id: str,
    action_id: str,
    definition_id: str,
    node: Mapping[str, Any],
    rerun: bool = False,
    answer: str | None = None,
) -> dict[str, Any]:
    """The block for a question asked by ``node`` now: where, and the results of the earlier nodes (and variables) that later nodes refer to.

    ``answer`` is :data:`TEXT` for *Ask the user* (the answer is a text); ``None`` for a yes/no question.

    ``rerun`` (an agent asked through its board tools, ADR-111): the answer runs the asking node itself again instead of going on after it, so
    the references of the node itself are carried too.

    A node that did not run in this run has nothing to carry (a later node that needs it fails as in any run). :class:`ResumeError` when the block would be
    larger than :data:`TOTAL_MAX_BYTES`.
    """
    ids, names = references_needed(snapshot, definition_id, node["id"])
    if rerun:  # what the asking node reads itself is needed too when it runs again
        index = NodeIndex.of_snapshot(snapshot)
        for text in _strings(node.get("config") or {}):
            for _, ref, _problem in references_in(text):
                if ref is None:
                    continue
                if ref.kind == "var":
                    names.add(ref.name)
                elif ref.kind == "node":
                    if ref.node_id:
                        ids.add(ref.node_id)
                    else:
                        ids.update(found.node_id for found in index.by_key.get(ref.name, []))
    references: dict[str, Any] = {}
    for node_id in sorted(ids):
        entry = context.entry_of(node_id)
        if entry is not None:
            references[node_id] = _trim(
                entry, context.whole_output(entry), context.whole_data(entry)
            )
    resume = {
        "v": VERSION,
        "pipeline_id": pipeline_id,
        "stage_id": stage_id,
        "action_id": action_id,
        "definition_id": definition_id,
        "node_id": node["id"],
        "node_name": node["name"],
        **({"rerun": True} if rerun else {}),
        **({"answer": answer} if answer else {}),
        "references": references,
        "vars": {name: context.vars[name] for name in sorted(names) if name in context.vars},
    }
    size = len(json.dumps(resume, default=str).encode())
    if size > TOTAL_MAX_BYTES:
        raise ResumeError(
            f"The question would have to keep {size // 1024} KiB of earlier results for the answer (at most {TOTAL_MAX_BYTES // 1024} KiB): "
            "let the later nodes read less of the earlier ones"
        )
    return resume


def build_after(
    context: RunContext,
    snapshot: Mapping[str, Any],
    *,
    pipeline_id: str,
    stage_id: str | None,
    action_id: str | None,
    definition_id: str | None = None,
    node: Mapping[str, Any] | None = None,
    port: str | None = None,
) -> dict[str, Any]:
    """The block of a guard's handover (ADR-110): where the run goes on after an approval and the results of the earlier nodes (and variables) that later nodes
    refer to. With ``node`` (a completed node of the definition of the action) the new run goes on after it, leaving by ``port``; without it the run starts at
    ``stage_id`` and ``action_id`` as an ordinary start does. The completed node's own result is carried too. :class:`ResumeError` when the block would be
    larger than :data:`TOTAL_MAX_BYTES`."""
    ids, names = references_needed(
        snapshot, definition_id or "", str(node["id"]) if node is not None else ""
    )
    if node is not None:
        ids.add(str(node["id"]))
    references: dict[str, Any] = {}
    for node_id in sorted(ids):
        entry = context.entry_of(node_id)
        if entry is not None:
            references[node_id] = _trim(
                entry, context.whole_output(entry), context.whole_data(entry)
            )
    block: dict[str, Any] = {
        "v": VERSION,
        "kind": AFTER,
        "pipeline_id": pipeline_id,
        "stage_id": stage_id,
        "action_id": action_id,
        "definition_id": definition_id if node is not None else None,
        "node_id": str(node["id"]) if node is not None else None,
        "node_name": str(node["name"]) if node is not None else None,
        "port": port if node is not None else None,
        "references": references,
        "vars": {name: context.vars[name] for name in sorted(names) if name in context.vars},
    }
    size = len(json.dumps(block, default=str).encode())
    if size > TOTAL_MAX_BYTES:
        raise ResumeError(
            f"The run would have to keep {size // 1024} KiB of earlier results to go on (at most {TOTAL_MAX_BYTES // 1024} KiB): "
            "let the later nodes read less of the earlier ones"
        )
    return block


def check(snapshot: Mapping[str, Any], resume: Mapping[str, Any]) -> None:
    """Whether the block still fits the pipeline that would run now (the published one): the same pipeline, the action in the stage, the node in its
    definition. :class:`ResumeError` says what changed."""
    if resume.get("v") != VERSION:
        raise ResumeError(
            "The question was asked by a version of the application that this one cannot continue"
        )
    if resume.get("pipeline_id") != snapshot.get("id"):
        raise ResumeError("The pipeline of the question is not the pipeline that runs now")
    if resume.get("kind") == AFTER and resume.get("node_id") is None:
        # a guard's handover that starts at a stage or an action as an ordinary start (``engine/targets.pick_start`` checks the place)
        action_id = resume.get("action_id")
        if action_id and not any(n["id"] == action_id for n in snapshot["nodes"]):
            raise ResumeError("The pipeline no longer has the action the run was stopped at")
        return
    action = next((n for n in snapshot["nodes"] if n["id"] == resume.get("action_id")), None)
    if action is None or action.get("definition_id") != resume.get("definition_id"):
        raise ResumeError("The pipeline no longer has the action that asked the question")
    definition = snapshot.get("definitions", {}).get(str(resume.get("definition_id")))
    node = next(
        (n for n in (definition or {}).get("nodes", []) if n["id"] == resume.get("node_id")), None
    )
    if node is None:
        raise ResumeError(
            f'The published version of the pipeline no longer has the node "{resume.get("node_name")}" that asked the question'
        )


def seed_after(context: RunContext, resume: Mapping[str, Any]) -> None:
    """Put the carried results and variables of a guard's handover into the context of the new run (marked ``restored``); no node gets an answer."""
    for entry in resume.get("references", {}).values():
        _put(context, {**entry, "restored": True})
    if resume.get("vars"):
        context.set_vars(resume["vars"])


def _put(context: RunContext, entry: dict[str, Any]) -> None:
    """Store a carried result under its key (the key of its name; another node of the same name gets its id appended, as when a node runs)."""
    key = node_key(str(entry["name"]))
    earlier = context.nodes.get(key)
    if earlier is not None and earlier.get("id") not in (None, entry.get("id")):
        key = f"{key}~{str(entry.get('id'))[:8]}"
    context.nodes.pop(key, None)
    context.nodes[key] = entry
    context.cap_restored(key)


def answer_result(approved: bool | None, text: str) -> tuple[str, dict[str, Any]]:
    """``(output, data)`` of the asking node: ``true`` or ``false`` with ``data.approved`` and ``data.text`` for a decision, the text itself with
    ``data.text`` for the answer to *Ask the user* (``approved`` is ``None``: there is no ``approved``)."""
    if approved is None:
        return text, {"text": text}
    return ("true" if approved else "false"), {"approved": approved, "text": text}


def seed(
    context: RunContext, resume: Mapping[str, Any], *, approved: bool | None, text: str, now: str
) -> dict[str, Any]:
    """Put the carried results and variables into the context of the new run and the asking node's own result (:func:`answer_result`); returns that result
    entry. The carried ones are marked ``restored``: they were not run again."""
    for entry in resume.get("references", {}).values():
        _put(context, {**entry, "restored": True})
    if resume.get("vars"):
        context.set_vars(resume["vars"])
    output, data = answer_result(approved, text)
    answer = {
        "id": resume["node_id"],
        "name": resume["node_name"],
        "kind": "artifact",
        "success": True,
        "outcome": "pass",
        "port": "pass",
        "exit_code": None,
        "output": output,
        "reason": None,
        "data": data,
        "attempts": 1,
        "duration_ms": 0,
        "error_kind": "",
        "at": now,
    }
    _put(context, answer)
    return answer
