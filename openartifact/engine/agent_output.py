"""The long answer of an agent as a file of its node (card #434, ADR-119 addendum 1).

The run context keeps the first 4 KiB of every output (``NODE_OUTPUT_LIMIT_BYTES``), the step keeps the answer up to its own limit. A report longer than that would
reach a later node cut, so an answer over the limit is **also** the file ``output.md`` of the node: a Workbench node (Add, content
``${node:Agent.file:output.md}``) or a Code node (Input files) reads the whole text through the carrier of the execution (``engine/run_files.py``).

The rules, each one a test (``tests/test_agent_output_file.py``):

* **Only above the limit.** An answer the context holds whole makes no file: ``${(Agent).output}`` already is the whole text, and a file in
  every step would fill the carrier with copies and make every Agent node "a node with unused files".
* **The output is not changed.** The context still holds the beginning; the file is an addition.
* **Never cut silently.** A text over the size of one file (``FileLimits.max_file_bytes``, 1 MiB) is cut at that size with :data:`CUT_MARK` as its last
  line and the note of the step says so (the step itself keeps the answer up to its own limit, ADR-084).
* **Only a passing step.** A node that fails has no files (ADR-119); an answer written after a reached limit passes with its note
  "may be incomplete", and the note of the file is added to it, never replaces it.
* **The step shows** name, size and checksum of the file (``data["files"]`` and ``detail["files"]``), never the text.
"""

from __future__ import annotations

import hashlib
from typing import Any

from openartifact.engine.context import NODE_OUTPUT_LIMIT_BYTES
from openartifact.engine.results import AGENT_OUTPUT_FILE, FileLimits, NodeResult, ResultFile

OUTPUT_FILE = AGENT_OUTPUT_FILE

#: The last line of a file that had to be cut to the size of a file.
CUT_MARK = "\n[cut: the answer is longer than the size of a file]"


def _shown(limit: int) -> str:
    return f"{limit // 1024} KiB" if limit % 1024 == 0 else f"{limit} bytes"


def attach_output_file(result: NodeResult, name: str, limits: FileLimits) -> NodeResult:
    """``result`` with the file ``output.md`` when it passed with an answer longer than the context keeps (see the module text)."""
    raw = result.output.encode("utf-8")
    if result.outcome != "pass" or len(raw) <= NODE_OUTPUT_LIMIT_BYTES:
        return result
    text = result.output
    note = (
        f"the whole answer is also the file {OUTPUT_FILE} of this node, for later nodes as "
        f"${{node:{name}.file:{OUTPUT_FILE}}}"
    )
    if len(raw) > limits.max_file_bytes:
        room = limits.max_file_bytes - len(CUT_MARK.encode("utf-8"))
        text = raw[:room].decode("utf-8", errors="ignore") + CUT_MARK
        note = (
            f"the answer is longer than the {_shown(limits.max_file_bytes)} a file may have: the file {OUTPUT_FILE} "
            f"(${{node:{name}.file:{OUTPUT_FILE}}}) is cut there and marked as cut"
        )
    kept = text.encode("utf-8")
    listed: list[dict[str, Any]] = [
        {
            "path": made.path,
            "size": len(made.content.encode("utf-8")),
            "sha256": hashlib.sha256(made.content.encode("utf-8")).hexdigest(),
        }
        for made in result.files  # the texts an answer format left in files (ADR-142) stay in the list
    ]
    earlier = list(listed)
    listed.append(
        {"path": OUTPUT_FILE, "size": len(kept), "sha256": hashlib.sha256(kept).hexdigest()}
    )
    result.files = [*result.files, ResultFile(OUTPUT_FILE, text)]
    data = dict(result.data or {})
    if earlier and data.get("files") == earlier:
        data["files"] = listed
    data.setdefault(
        "files", listed
    )  # a field of the answer format that is called files stays what the model reported
    result.data = data
    result.detail = {**(result.detail or {}), "files": listed}
    notes = result.reason or ""
    result.reason = f"{notes}; {note}" if notes.startswith("Note: ") else f"Note: {note}"
    return result
