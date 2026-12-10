"""The prompts of an agent step as files of its node (ADR-139): ``system_prompt.md`` and ``user_prompt.md``.

A later node reads them as ``${node:NAME.file:user_prompt.md}`` (a Code node through its Input files, an agent through an input of its own, then
the text is marked as data, ADR-119). So a checking agent can be given "this is the output of agent X, this was its prompt". The rules, each one a
test (``tests/test_agent_prompt_files.py``):

* **The text is what the step stored**: the prompt after the references were filled in and the secrets masked (``detail["system_prompt"]``,
  ``detail["user_prompt"]``), cut at the user's *step output* limit with the note the step uses for any long text of its detail
  (``[truncated: n characters left out]``).
* **Only a prompt that is read.** A file is made when a setting of another node of the pipeline refers to it: a step nobody reads keeps its data and
  puts nothing into the carrier of the execution.
* **No file for what is not there**: a node without a system prompt makes no ``system_prompt.md``; the reference then says which files it did return.
* **Only a passing step** (ADR-119) and **only the internal runtime**: Claude Code and OpenCode leave none of these files.
* **Not in the run context.** The files live in the carrier of the execution (``engine/run_files.py``), not in the 64 KiB of the context, and a node
  that runs again replaces them. The step shows name, size and checksum (``data["files"]``, ``detail["files"]``), never the text.
"""

from __future__ import annotations

import hashlib
from collections.abc import Collection, Mapping
from typing import Any

from openartifact.agents.runtimes import is_external
from openartifact.engine.results import AGENT_PROMPT_FILES, NodeResult, ResultFile
from openartifact.engine.storage import cut_detail

SYSTEM_PROMPT_FILE, USER_PROMPT_FILE = AGENT_PROMPT_FILES
#: The file of each prompt, by the key of ``detail`` that holds its text.
PROMPT_FILES = {"system_prompt": SYSTEM_PROMPT_FILE, "user_prompt": USER_PROMPT_FILE}


def prompt_files_wanted(node: Mapping[str, Any], read: Mapping[str, set[str]]) -> set[str]:
    """The prompt files of ``node`` that a setting of the pipeline refers to (``read``: node id -> paths, ``run_files.paths_read``); none for a node that
    is not an agent of the internal runtime."""
    if node.get("kind") != "agent":
        return set()
    frozen = node.get("agent")
    if isinstance(frozen, Mapping) and is_external(frozen.get("runtime")):
        return set()
    return read.get(str(node.get("id")), set()) & set(PROMPT_FILES.values())


def prompt_files_of(detail: Mapping[str, Any] | None) -> list[dict[str, str]]:
    """The prompts a stored step kept, as ``{path, content}`` files: what a mock takes from the last run of an agent (ADR-172), where the files
    of the run are gone with its execution."""
    return [
        {"path": path, "content": detail[key]}
        for key, path in PROMPT_FILES.items()
        if detail and isinstance(detail.get(key), str) and detail[key]
    ]


def attach_prompt_files(result: NodeResult, wanted: Collection[str], step_chars: int) -> NodeResult:
    """``result`` with the prompt files in ``wanted`` (see the module text); ``step_chars`` is the longest text the step keeps."""
    if result.outcome != "pass" or not wanted or not result.detail:
        return result
    made: list[ResultFile] = []
    for key, path in PROMPT_FILES.items():
        text = result.detail.get(key)
        if path in wanted and isinstance(text, str) and text:
            made.append(ResultFile(path, cut_detail(text, step_chars)[0]))
    if not made:
        return result
    listed: list[dict[str, Any]] = []
    for item in made:
        raw = item.content.encode("utf-8")
        listed.append(
            {"path": item.path, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
        )
    data = dict(result.data or {})
    earlier = data.get("files")
    if result.files and isinstance(
        earlier, list
    ):  # the file of the answer is listed already: the prompts come after it
        data["files"] = [*earlier, *listed]
    else:  # a field of the answer format that is called files stays what the model reported
        data.setdefault("files", listed)
    result.data = data
    result.detail = {**result.detail, "files": [*(result.detail.get("files") or []), *listed]}
    result.files = [*result.files, *made]
    return result
