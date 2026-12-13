"""The small block that lets the answer to a question carry on in the SAME pipeline, after the node that asked (ADR-105, ADR-150).

No run is suspended. The question node (*Ask yes or no* or *Ask the user* of the Artifact node) ends its run and keeps, in the question comment, **where** it was asked
(pipeline, stage, action, definition, node) and **the results of the earlier nodes that later nodes refer to** (the "references"), found by reading the
references of the nodes that can run after it. When the question is answered, a NEW run starts at that action, behaves as if everything up to the asking node had
already run (the references are put back into its context, marked ``restored``), puts the answer in as the node's own result and goes on from the node's
*On Pass* connection. The answer to *Ask yes or no* is ``true`` or ``false`` (``data.approved`` and ``data.text``); the answer to *Ask the user* (the block says
``answer: "text"``) is the text itself (``output`` and ``data.text``, no ``approved``).

A **wake** (ADR-182, the node *Wait for children*) uses the same block with ``answer: "wake"``: the waiting node ended its run and parked the card; a child that is done
(or any change of the children) starts a NEW run at that action, which puts the node's own result in (``waited``, ``woken_by``, ``wakes``, ``done``, ``total``,
:func:`wake_result`) and goes on from its *On Pass* connection. There is no decision and no text.

A **guard's handover** (ADR-110) uses the same block with ``kind: "after"``: the guard stopped the run and asked whether to go on; an approval starts a new run that
goes on after the last *completed* node (or with the next action or stage, or from the trigger of the action when no node of it had completed), with the results that
later nodes refer to put back; no node gets an answer as its result. A rejection starts nothing.

Only references that are spelled out are found: ``${node.NAME...}``, ``${(Name)...}``, ``${node:ID...}`` and ``${var.name}`` in the configuration of a node
(also the inputs a pipeline maps for its actions). What a node reads without saying so (the earlier results an agent is given as context), a name built at
run time and the state of a script are not carried over. Pure: no database, no engine; tests/test_resume_block.py.

**A result is never cut by the carrying (the standard length of a content string is ``BODY_MAX_LENGTH``, ADR-142).** The block records the execution it was made in
(``execution_id``) and every carried result is whole in it while it fits ``ENTRY_MAX_CHARS``. A larger one, or the largest ones when the block as a whole would pass
``TOTAL_MAX_BYTES``, are carried **by reference**: the block holds the head of the output and says (``held_in``) which execution keeps the whole result in its steps; the
new run puts the whole output and the whole data back from those steps (``engine/runner.py``, ``_restore_whole_outputs``). When that execution has been deleted
meanwhile, the result stays as the block holds it and says so (``data_left_out``): a reference to its data fails with the reason, a failing Code node says it in its reason.

**A variable that holds the marker of a long value** (Edit Fields, ADR-142 third pass) is carried with the file it names: the files of an execution end with it, so the
block holds the text of the file of every carried variable (``files``: ``node_id``, ``path``, ``content``), and the engine keeps them again as files of the same nodes in
the execution that goes on (:func:`carried_files`). ``${var.NAME}`` is then the whole value after a question as it was before it.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Iterator, Mapping
from typing import Any

from openartifact.engine.context import (
    LEFT_OUT,
    NODE_OUTPUT_LIMIT_BYTES,
    TRUNCATED_MARK,
    NodeIndex,
    RunContext,
    node_key,
    references_in,
)
from openartifact.engine.limits import CONTENT_MAX_CHARS_MAX
from openartifact.engine.long_values import spilled_owner, spilled_path
from openartifact.engine.results import ResultFile

#: The shape of the block (``v``).
VERSION = 1
#: The block of a guard's handover (``kind``); the block of a yes/no node has no ``kind``.
AFTER = "after"
#: The value of ``answer`` in the block of an *Ask the user* node: the answer is a text, not a decision.
TEXT = "text"
#: The value of ``answer`` in the block of a *Wait for children* node: the run goes on because a child woke the card (ADR-182).
WAKE = "wake"
#: The kind of the result a woken run puts in for the node that waited.
WAKE_KIND = "wait_children"
#: One carried result is whole in the block up to this many characters as JSON: the output a node stores (up to 256 Ki characters) and its data, both
#: content strings that may be ``BODY_MAX_LENGTH`` long. A larger one is carried by reference (the module text), never cut.
ENTRY_MAX_CHARS = 512 * 1024
# an output and a data of the longest content length a user may set fit together (rule R6 of ADR-178)
assert ENTRY_MAX_CHARS >= 2 * CONTENT_MAX_CHARS_MAX
#: The whole block is at most this many bytes (as the JSON it is stored in): the stored output of a run is 1 MiB at most, so the block holds several results of that
#: size. Above it the largest results go by reference; only a block that has no execution to point to (or that does not fit even so) is refused, never cut.
TOTAL_MAX_BYTES = 4 * 1024 * 1024
#: The key of the execution that keeps the whole result of a carried result (``held_in``), and what a carried result says when its data could not be carried.
HELD_IN = "held_in"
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
    HELD_IN,
    LEFT_OUT,
)


class ResumeError(ValueError):
    """The block cannot be made or does not fit the pipeline any more; the message is for the person."""


#: The code of the refusal of a continuation (a start with a resume block) whose pipeline, stage or action is no longer there or cannot be started: for good, a
#: new try does not help (the sibling of 409 ``resume_gone``, where the node is gone from a pipeline that is there). A start that is no continuation has no code.
PLACE_GONE_CODE = "place_gone"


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
    snapshot: Mapping[str, Any],
    definition_id: str,
    ask_id: str,
    fields: Collection[str] | None = None,
) -> tuple[set[str], set[str]]:
    """``(node ids, variable names)`` that nodes which can run after the asking node refer to.

    These nodes are read: those of the asking node's own definition that come after it, all the nodes of the other action definitions (a later action
    may be the one that needs a result) and all the nodes of the pipelines (what a pipeline maps into the inputs of an action). The mappings of the
    frozen guards are read too (``input_values`` of ``snapshot["guards"]``, ADR-177): a guard that fires in the new run gives its action the results
    they name. The asking node itself is not in the answer: its result is the answer.

    ``fields`` (``("output",)``) counts only the node references that read one of these fields. With a ``definition_id`` no definition has (``""``)
    every node of the snapshot is read: what the store of an execution keeps whole (``RunEngine._trim_outputs``, card #645).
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
    nodes.extend(
        {"config": guard.get("input_values") or {}}
        for guard in snapshot.get("guards", [])
        if isinstance(guard, Mapping)
    )
    ids: set[str] = set()
    names: set[str] = set()
    for node in nodes:
        for text in _strings(node.get("config") or {}):
            for _, ref, _problem in references_in(text):
                if ref is None:
                    continue
                if ref.kind == "var":
                    names.add(ref.name)
                elif ref.kind == "node" and (fields is None or ref.field in fields):
                    if ref.node_id:
                        ids.add(ref.node_id)
                    else:
                        ids.update(found.node_id for found in index.by_key.get(ref.name, []))
    ids.discard(ask_id)
    return ids, names


def _chars(entry: Mapping[str, Any]) -> int:
    """How long a carried result is as JSON, in characters."""
    return len(json.dumps(entry, default=str, ensure_ascii=False))


def _by_reference(entry: dict[str, Any], held_in: str) -> dict[str, Any]:
    """``entry`` carried by reference: the head of its output (as much as a context holds of an output) with the mark, no data, and ``held_in``, the execution whose
    steps keep the whole result. Never silent: ``truncated`` says the output is cut here and ``data_left_out`` says the data is not here."""
    kept = dict(entry)
    text = str(kept.get("output") or "")
    if not (kept.get("truncated") and text.endswith(TRUNCATED_MARK)):
        kept["output"] = f"{text[:NODE_OUTPUT_LIMIT_BYTES]}\n{TRUNCATED_MARK}"
        kept["truncated"] = True
    if kept.get("data") is not None:
        kept["data"] = None
        kept[LEFT_OUT] = True
    kept[HELD_IN] = held_in
    return kept


def _trim(
    entry: Mapping[str, Any], output: Any = None, data: Any = None, held_in: str | None = None
) -> dict[str, Any]:
    """The part of a result that is carried, with its whole ``output`` and its ``data`` when the caller has them (ADR-174: a context that shed the
    data to fit its limit still holds it beside itself). A result over :data:`ENTRY_MAX_CHARS` is carried by reference when ``held_in`` (the
    execution that keeps it whole) is known (:func:`_by_reference`); without one it is carried whole, however large."""
    kept = {key: entry[key] for key in ENTRY_KEYS if key in entry}
    if data is not None and kept.get("data") is None:
        kept["data"] = data
    if isinstance(output, str) and output != entry.get("output"):
        kept["output"] = output
        kept.pop("truncated", None)  # what is carried is the whole output
    if held_in is not None and _chars(kept) > ENTRY_MAX_CHARS:
        kept = _by_reference(kept, held_in)
    return kept


def _held_in(entry: Mapping[str, Any], execution_id: str | None) -> str | None:
    """The execution whose steps keep this result whole: the one a carried result came from, else the one that ran it (``execution_id``); ``None`` for a
    carried result of a block that did not say, which nothing keeps."""
    held = entry.get(HELD_IN)
    if isinstance(held, str) and held:
        return held
    return None if entry.get("restored") else execution_id


def _references(
    context: RunContext, ids: Iterable[str], execution_id: str | None
) -> tuple[dict[str, Any], dict[str, str]]:
    """``(the carried results by node id, the execution that keeps each whole)``: the results of ``ids`` that ran, each by reference when it is over
    :data:`ENTRY_MAX_CHARS`."""
    references: dict[str, Any] = {}
    held: dict[str, str] = {}
    for node_id in sorted(ids):
        entry = context.entry_of(node_id)
        if entry is None:
            continue
        source = _held_in(entry, execution_id)
        references[node_id] = _trim(
            entry, context.whole_output(entry), context.whole_data(entry), source
        )
        if source is not None:
            held[node_id] = source
    return references, held


def _var_files(
    context: RunContext, names: Iterable[str], files: Mapping[tuple[str, str], str] | None
) -> list[dict[str, str]]:
    """The files of the variables ``names`` that hold the marker of a long value (``files``: ``(node id, path)`` -> text, as the execution keeps them), for the
    block. A variable whose file is not in ``files`` is carried as it is: a reference to it says where the value was left."""
    carried: list[dict[str, str]] = []
    for name in sorted(names):
        value = context.vars.get(name)
        owner, path = spilled_owner(value), spilled_path(value)
        text = files.get((owner, path)) if files and owner and path else None
        if text is not None and owner and path:
            item = {"node_id": owner, "path": path, "content": text}
            if item not in carried:
                carried.append(item)
    return carried


def carried_files(block: Mapping[str, Any]) -> dict[str, list[ResultFile]]:
    """The files a block carries for its variables, by the node that owns them: what the engine keeps in the execution that goes on, so that the variables
    that hold a marker read their value there (:func:`_var_files`)."""
    found: dict[str, list[ResultFile]] = {}
    for item in block.get("files") or []:
        if isinstance(item, Mapping) and all(
            isinstance(item.get(key), str) for key in ("node_id", "path", "content")
        ):
            found.setdefault(item["node_id"], []).append(ResultFile(item["path"], item["content"]))
    return found


def _within_total(block: dict[str, Any], held: Mapping[str, str], refusal: str) -> dict[str, Any]:
    """``block`` within :data:`TOTAL_MAX_BYTES`: when it is larger the largest results are carried by reference until it fits. A result nothing keeps
    whole cannot be, so :class:`ResumeError` (``refusal`` with the size) when the block is still too large; nothing is ever cut."""

    def size() -> int:
        return len(json.dumps(block, default=str).encode())

    references: dict[str, Any] = block["references"]
    if size() > TOTAL_MAX_BYTES:
        for node_id in sorted(references, key=lambda n: _chars(references[n]), reverse=True):
            if node_id in held:
                references[node_id] = _by_reference(references[node_id], held[node_id])
                if size() <= TOTAL_MAX_BYTES:
                    break
    if (found := size()) > TOTAL_MAX_BYTES:
        raise ResumeError(refusal.format(size=found // 1024, limit=TOTAL_MAX_BYTES // 1024))
    return block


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
    execution_id: str | None = None,
    files: Mapping[tuple[str, str], str] | None = None,
) -> dict[str, Any]:
    """The block for a question asked by ``node`` now: where, and the results of the earlier nodes (and variables) that later nodes refer to.
    ``execution_id`` is the execution the question is asked in: its steps keep the whole results that are carried by reference. ``files`` are the files of
    that execution that the variables of the run name (``(node id, path)`` -> text), carried with them (see the module text).

    ``answer`` is :data:`TEXT` for *Ask the user* (the answer is a text); ``None`` for a yes/no question.

    ``rerun`` (an agent asked through its board tools, ADR-111): the answer runs the asking node itself again instead of going on after it, so
    the references of the node itself are carried too.

    A node that did not run in this run has nothing to carry (a later node that needs it fails as in any run). :class:`ResumeError` only when the block would be
    larger than :data:`TOTAL_MAX_BYTES` although the results that an execution keeps whole are carried by reference (or there is no execution).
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
    references, held = _references(context, ids, execution_id)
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
        **({"execution_id": execution_id} if execution_id else {}),
        "references": references,
        "vars": {name: context.vars[name] for name in sorted(names) if name in context.vars},
        **({"files": carried} if (carried := _var_files(context, names, files)) else {}),
    }
    return _within_total(
        resume,
        held,
        "The question would have to keep {size} KiB of earlier results for the answer (at most {limit} KiB): "
        "let the later nodes read less of the earlier ones",
    )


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
    execution_id: str | None = None,
    files: Mapping[tuple[str, str], str] | None = None,
) -> dict[str, Any]:
    """The block of a guard's handover (ADR-110): where the run goes on after an approval and the results of the earlier nodes (and variables) that later nodes
    refer to. With ``node`` (a completed node of the definition of the action) the new run goes on after it, leaving by ``port``; without it the run starts at
    ``stage_id`` and ``action_id`` as an ordinary start does. The completed node's own result is carried too. ``execution_id`` is the execution that was
    stopped: its steps keep the whole results that are carried by reference. :class:`ResumeError` only when the block would be larger than
    :data:`TOTAL_MAX_BYTES` although those are carried by reference (or there is no execution)."""
    ids, names = references_needed(
        snapshot, definition_id or "", str(node["id"]) if node is not None else ""
    )
    if node is not None:
        ids.add(str(node["id"]))
    references, held = _references(context, ids, execution_id)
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
        **({"execution_id": execution_id} if execution_id else {}),
        "references": references,
        "vars": {name: context.vars[name] for name in sorted(names) if name in context.vars},
        **({"files": carried} if (carried := _var_files(context, names, files)) else {}),
    }
    return _within_total(
        block,
        held,
        "The run would have to keep {size} KiB of earlier results to go on (at most {limit} KiB): "
        "let the later nodes read less of the earlier ones",
    )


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


def _carry_in(context: RunContext, resume: Mapping[str, Any]) -> None:
    """Put the carried results and variables of a block into the context of the new run. A result is marked ``restored`` and says (``held_in``) which execution
    keeps it whole: the one it was carried from before, else the one the block was made in; the engine puts the whole output and data back from its steps."""
    made_in = resume.get("execution_id")
    for entry in resume.get("references", {}).values():
        carried = {**entry, "restored": True}
        if held := entry.get(HELD_IN) or made_in:
            carried[HELD_IN] = held
        _put(context, carried)
    if resume.get("vars"):
        context.set_vars(resume["vars"])


def seed_after(context: RunContext, resume: Mapping[str, Any]) -> None:
    """Put the carried results and variables of a guard's handover into the context of the new run (marked ``restored``); no node gets an answer."""
    _carry_in(context, resume)


def _put(context: RunContext, entry: dict[str, Any]) -> None:
    """Store a carried result under its key (the key of its name; another node of the same name gets its id appended, as when a node runs)."""
    key = node_key(str(entry["name"]))
    earlier = context.nodes.get(key)
    if earlier is not None and earlier.get("id") not in (None, entry.get("id")):
        key = f"{key}~{str(entry.get('id'))[:8]}"
    context.nodes.pop(key, None)
    context.nodes[key] = entry
    context.cap_restored(key)


def decision_of(resume: Mapping[str, Any]) -> bool | None:
    """The decision a start with ``resume`` (``{"block", "approved", "text"}``) carries: ``None`` for the answer to *Ask the user* and for a wake, where there is
    none (:data:`TEXT`, :data:`WAKE`), else whether the question was approved."""
    if resume["block"].get("answer") in (TEXT, WAKE):
        return None
    return bool(resume["approved"])


def summary(done: int, total: int) -> str:
    """How far the children are, in a few words: ``2 of 3 done`` (``no children yet`` for none)."""
    return f"{done} of {total} done" if total else "no children yet"


def wake_result(wake: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    """``(output, data)`` of a *Wait for children* node that was woken: the output says how far the children are; ``data`` has ``waited`` (true: the run
    ended there and was woken), ``woken_by`` (the number of the card that woke it first, or nothing), ``wakes`` (how many wakes were collapsed into this
    one), ``done`` and ``total`` (the children when the wake was delivered)."""
    done, total = int(wake.get("done") or 0), int(wake.get("total") or 0)
    count = wake.get("count")
    return summary(done, total), {
        "waited": True,
        "woken_by": wake.get("from"),
        "wakes": 1
        if count is None
        else int(count),  # 0: no wake at all, every child was done (the pass of the service)
        "done": done,
        "total": total,
    }


def answer_result(
    approved: bool | None, text: str, wake: Mapping[str, Any] | None = None
) -> tuple[str, dict[str, Any]]:
    """``(output, data)`` of the asking node: ``true`` or ``false`` with ``data.approved`` and ``data.text`` for a decision, the text itself with
    ``data.text`` for the answer to *Ask the user* (``approved`` is ``None``: there is no ``approved``); with ``wake`` the result of a woken *Wait for
    children* node (:func:`wake_result`)."""
    if wake is not None:
        return wake_result(wake)
    if approved is None:
        return text, {"text": text}
    return ("true" if approved else "false"), {"approved": approved, "text": text}


def seed(
    context: RunContext,
    resume: Mapping[str, Any],
    *,
    approved: bool | None,
    text: str,
    now: str,
    wake: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Put the carried results and variables into the context of the new run and the asking node's own result (:func:`answer_result`); returns that result
    entry. The carried ones are marked ``restored``: they were not run again. ``wake``: the node is a *Wait for children* node that was woken."""
    _carry_in(context, resume)
    output, data = answer_result(approved, text, wake)
    answer = {
        "id": resume["node_id"],
        "name": resume["node_name"],
        "kind": "artifact" if wake is None else WAKE_KIND,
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
