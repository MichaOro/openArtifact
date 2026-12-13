"""The documents an agent hands over during one run of its node (ADR-080).

A Hand Over Tool checks what the model gives it against the schema of its fields (``graph/field_schema.py``). Every call goes through the
:class:`HandoverSink` of the node run: it counts the calls and keeps the last document that passed. When the node has ended, the engine
stores each document in the run context under the name of the tool node, as the result of that node, so a later node reads it with
``${(Name).data.field}``; the agent's own step shows them in its ``data`` (``handovers``) and every call stays in its tool calls.

A text or a list of a document that does not fit the size of the document (the setting *Size limit* of the tool) is not refused for its size (ADR-142,
second pass): it is a file of the **tool node** (``answer_NAME.md`` / ``answer_NAME.json``, the same as the answer format of an agent does for the agent
node), with a marker in the document that says where it went; ``${(Name).data.field}`` reads the whole text back from the file (ADR-146).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from openartifact.engine.long_values import whole
from openartifact.engine.results import NodeResult, ResultFile

HANDOVER_KIND = "handover_tool"


class HandoverSink:
    """The calls of the Hand Over Tools of one node run, by tool node."""

    def __init__(self) -> None:
        self._nodes: dict[str, dict[str, Any]] = {}
        self._documents: dict[str, dict[str, Any]] = {}
        self._files: dict[str, list[ResultFile]] = {}
        self._calls: dict[str, int] = {}
        self._order: list[str] = []

    def call(
        self,
        node: dict[str, Any],
        document: dict[str, Any] | None,
        files: Sequence[ResultFile] = (),
    ) -> None:
        """One call of the tool of ``node``; ``document`` is what passed the check, ``None`` for a call that was refused; ``files`` are the texts of the
        document that were left in files of the tool node (the document holds a marker for each)."""
        key = str(node["id"]) or str(node["name"])
        self._nodes[key] = node
        self._calls[key] = self._calls.get(key, 0) + 1
        if document is not None:
            self._documents[key] = document  # the last one that passed wins
            # and its files with it: an earlier call's files are gone
            self._files[key] = list(files)
            if key in self._order:
                self._order.remove(key)
            self._order.append(key)

    def documents(self) -> dict[str, dict[str, Any]]:
        """The accepted documents by the name of their tool node, oldest first."""
        return {str(self._nodes[k]["name"]): self._documents[k] for k in self._order}

    def recorded(self) -> list[tuple[dict[str, Any], NodeResult]]:
        """What the engine stores in the run context: for every tool node with an accepted document, its result. The ``output`` is the whole document
        (a marker is written as the text it stands for); ``data`` holds the document as it is kept and ``files`` the texts that are left in files."""
        found: list[tuple[dict[str, Any], NodeResult]] = []
        for key in self._order:
            document, files = self._documents[key], self._files.get(key, [])
            result = NodeResult(
                "pass",
                output=json.dumps(whole(document, files), ensure_ascii=False),
                data=dict(document),
                attempts=self._calls[key],
            )
            result.files = list(files)
            found.append((self._nodes[key], result))
        return found
