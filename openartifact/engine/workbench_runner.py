"""The Workbench node (kind ``workbench``, card #241, ADR-123): keeps, removes, lists and reads the text files of the run's own card.

* **Add** keeps the text the setting *Content* renders (a file of another node, ``${node:ID.file:PATH}``, or any text through the usual references)
  as the file *File name*. A name that is taken becomes ``name-1.ext``, ``name-2.ext`` ... unless *Overwrite* is on; the new name is in ``data.path``
  and said in the step's reason, because nothing is renamed without the user being told (the application has no notes of an execution: the step is
  where the note stands).
* **Remove** deletes the file *File name*; a name that is not there fails the node (``not_found``) and lists what is.
* **List** gives ``data.files``, a real list (For Each, Split and Join List and a Code node read it): per file its ``path``, ``size``, ``format``
  (the ending of the name), ``written`` and ``modified`` (UTC, ISO 8601). Never the content.
* **Read** hands the file *File name* back as a file of the node's result (``${node:ID.file:PATH}``, the input files of a Code node), exactly the way
  a Code node's files are, so the carrier of ADR-119 keeps it for the later nodes of the execution. With *Hand over as* (card #249) the file is
  handed over **also** under that fixed name, whatever the file is called (``data.path`` stays the real name): a later node of a loop reads
  ``${node:ID.file:NAME}`` without knowing the name the loop item has.

The files are the card's and not the execution's: a second run finds what the first one kept. No secret is involved: a ``${secret:...}`` in a
setting is refused when the node is saved, and what a reference renders is text of the run.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from openartifact.engine.context import WHOLE_VALUE_LIMIT_BYTES, ContextError, RunView
from openartifact.engine.file_names import SafeName
from openartifact.engine.limits import whole_value_bytes
from openartifact.engine.results import NodeResult, ResultFile, failed
from openartifact.engine.workbench import Workbench, WorkbenchError
from openartifact.runtime import file_paths

ADD = "Add"
REMOVE = "Remove"
LIST = "List"
READ = "Read"
OPERATIONS = (ADD, REMOVE, LIST, READ)
#: The operations that change the Workbench: a dry run skips them (``graph/effects.py``).
WRITING = (ADD, REMOVE)
#: The most a list of files may be as JSON: what a run keeps whole, as every list (``lists.LIST_MAX_BYTES``, ADR-142 second pass; it was 32 KiB, which a few hundred
#: long file names pass). The run context keeps 32 KiB of it and a reference reads the whole list from the step.
#: The value at the default size: the node reads the size of a value kept whole in effect, ``whole_value_bytes()`` (in a run the one the execution froze, ADR-178).
LIST_MAX_BYTES = WHOLE_VALUE_LIMIT_BYTES


def _fail(error: WorkbenchError) -> NodeResult:
    return failed(str(error), kind=error.kind)


async def run_workbench(
    config: Mapping[str, Any],
    *,
    node_name: str,
    node_id: str,
    view: RunView,
    workbench: Workbench | None,
) -> NodeResult:
    """Do what the node's operation says on the Workbench of the run's own card."""
    operation = str(config.get("operation") or LIST)
    if operation not in OPERATIONS:
        return failed(f"Unknown operation '{operation}'", kind="invalid_input")
    if workbench is None or not view.task_id:
        return failed("The Workbench is not available here", kind="unavailable")
    try:
        template = str(config.get("file_name") or "")
        # only a name that is made here is made safe; Remove and Read name a file that is there (a path from List holds its /)
        if operation == ADD:
            there = (
                frozenset(item.path for item in await workbench.listing(view.task_id))
                if "${" in template
                else frozenset()
            )
            safe = SafeName(known=there)
            rendered = view.render(template, value_filter=safe.value).strip()
            return await _add(
                config,
                safe.finish(rendered, template),
                node_name,
                node_id,
                view,
                workbench,
                safe.notes,
            )
        name = view.render(template).strip()
    except ContextError as error:
        return failed(str(error), kind="invalid_input")
    try:
        if operation == LIST:
            return await _list(view, workbench)
        if not name:
            return failed("No file name is set: say which file to use", kind="invalid_input")
        if operation == REMOVE:
            path = await workbench.remove(view.task_id, name)
            return NodeResult("pass", output=f"Removed {path}", data={"path": path})
        return await _read(name, str(config.get("hand_over_as") or "").strip(), view, workbench)
    except WorkbenchError as error:
        return _fail(error)


async def _add(
    config: Mapping[str, Any],
    name: str,
    node_name: str,
    node_id: str,
    view: RunView,
    workbench: Workbench,
    name_notes: list[str],
) -> NodeResult:
    if not name:
        return failed("No file name is set: say which name the file gets", kind="invalid_input")
    source = str(config.get("source") or "")
    if not source.strip():
        return failed("No content is set: say which text to keep", kind="invalid_input")
    if not view.execution_id:
        return failed(
            "The Workbench is not available here: there is no execution", kind="unavailable"
        )
    text = view.render(source)
    try:
        saved = await workbench.add(
            task_id=view.task_id or "",
            execution_id=view.execution_id,
            node_id=node_id,
            node_name=node_name,
            path=name,
            text=text,
            overwrite=bool(config.get("overwrite")),
            limits=view.workbench,
        )
    except WorkbenchError as error:
        return _fail(error)
    notes = list(name_notes)
    if saved.renamed:
        notes.append(
            f"'{saved.requested}' is taken in the Workbench, so the file was kept as '{saved.path}'"
        )
    note = _note(notes)
    verb = "Replaced" if saved.replaced else "Kept"
    return NodeResult(
        "pass",
        output=f"{verb} {saved.path} ({saved.size} bytes)",
        reason=note,
        data={
            "path": saved.path,
            "requested": saved.requested,
            "size": saved.size,
            "renamed": saved.renamed,
            "replaced": saved.replaced,
        },
    )


def _note(notes: list[str]) -> str | None:
    """The notes of a step about its file name, in the one line of the step's reason (never the full value of a reference)."""
    return "Note: " + "; ".join(notes) if notes else None


async def _list(view: RunView, workbench: Workbench) -> NodeResult:
    files = [item.to_data() for item in await workbench.listing(view.task_id or "")]
    if len(files) > view.list_max_items:
        return failed(
            f"The Workbench has {len(files)} files; a list may have at most {view.list_max_items} items "
            "(Settings > Personal > Execution). Remove files or raise the limit",
            kind="limit_reached",
        )
    most = whole_value_bytes()
    if len(json.dumps(files, ensure_ascii=False).encode("utf-8")) > most:
        return failed(
            f"The list of the {len(files)} files is longer than {most // 1024} KiB: remove files from the Workbench",
            kind="limit_reached",
        )
    return NodeResult(
        "pass",
        output=f"{len(files)} file" + ("" if len(files) == 1 else "s"),
        data={"files": files, "count": len(files)},
    )


def _alias(alias: str, path: str) -> str | None:
    """The fixed name *Hand over as* gives a Read file (card #249), checked with the rules of every file name; ``None`` when there is none to add
    (not set, or the file's own name). :class:`WorkbenchError` for a name that is not allowed or that only differs from the file's name in case."""
    if not alias:
        return None
    if "${" in alias:
        raise WorkbenchError(
            "'Hand over as' is a fixed name: write it out, without a ${...} reference"
        )
    try:
        file_paths.check_path(alias)
        if alias != path:
            file_paths.check_distinct([path, alias])
    except file_paths.FilePathError as error:
        raise WorkbenchError(f"'Hand over as': {error}") from None
    return None if alias == path else alias


async def _read(name: str, alias: str, view: RunView, workbench: Workbench) -> NodeResult:
    path, text = await workbench.read(view.task_id or "", name)
    handed = _alias(alias, path)
    raw = text.encode("utf-8")
    result = NodeResult(
        "pass",
        output=f"Read {path} ({len(raw)} bytes)" + (f", handed over as {handed}" if handed else ""),
        data={
            "path": path,
            "size": len(raw),
            "files": [{"path": path, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}],
        },
    )
    result.files = [ResultFile(path, text)]
    if handed:
        result.files.append(ResultFile(handed, text))
    return result
