"""Build and run the pipeline examples of the handbook chapters 14 and 15 (references, the run context, data between nodes).

A page declares an example with a block ``text example=NAME`` that holds its connections (``Node.port -> Node.port``, one per line; ``Trigger`` and
``Output`` are the two fixed nodes). The settings of the nodes are the blocks ``setting=NAME.Node.key`` of the page; a Code node's script is a block
``python example=OTHER app`` (named in ``scripts``). A test names the kind of every node and the settings that are a choice, not a text
(:data:`Spec`). Several examples of one page may be placed one after the other in the stages of one pipeline (:func:`run_flows`), the first one in
stage 1 and so on; what the blocks ``expected=NAME step=Node``, ``expected-data``, ``expected-error``, ``comments``, ``files`` and ``note`` say is
compared with what the run made (:func:`check_flows`). A block with ``match`` is a regular expression for the whole text.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from tests.handbook_examples import Block, Example, HandbookError
from tests.handbook_pipeline_example import Spec, wiring
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    kind_of,
    link,
    make_task,
    node,
    post,
    wait_for_run,
)
from tests.script_support import HostRuntime, use_runtime
from tests.test_script_input_files import _comments
from tests.test_workbench_runs import _files


@dataclass
class Flow:
    """One action definition built from an example, and the nodes of it by name."""

    example: Example
    action: dict[str, Any]
    nodes: dict[str, dict[str, Any]] = field(default_factory=dict)

    def findings(self, client: TestClient) -> list[str]:
        """The errors and warnings the check before publishing gives for the definition, as ``level: message``."""
        found = client.get(f"/api/actions/{self.action['id']}/check").json()["findings"]
        return [f"{item['level']}: {item['message']}" for item in found]


@dataclass
class Made:
    """What a run of one or more flows left behind."""

    task: dict[str, Any]
    run: dict[str, Any]
    pipeline: dict[str, Any]


def build_flow(
    client: TestClient,
    example: Example,
    spec: Spec,
    *,
    scripts: dict[str, str] | None = None,
    inputs: list[dict[str, Any]] | None = None,
    outputs: list[dict[str, Any]] | None = None,
    name: str | None = None,
) -> Flow:
    """The action definition the example draws. ``scripts`` gives the code of a Code node (node name to the script); ``inputs`` and ``outputs``
    are the contract of the definition (its Trigger and its Output)."""
    action = post(client, "/api/actions", name=name or example.name)
    nodes = {
        "Trigger": kind_of(client, action, "trigger"),
        "Output": kind_of(client, action, "output"),
    }
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    for item, key, value in (("Trigger", "inputs", inputs), ("Output", "outputs", outputs)):
        if value is not None:
            patched = client.patch(
                f"{graph_url(action)}/nodes/{nodes[item]['id']}", json={"config": {key: value}}
            )
            assert patched.status_code == 200, patched.text
    lines = wiring(example.code)
    used = {n for edge in lines for n in (edge[0], edge[2])} - set(nodes)
    if used != set(spec):
        raise HandbookError(
            f"{example.name}: the page connects {sorted(used)}, the test builds {sorted(spec)}"
        )
    written = example.settings()
    for item, (kind, fixed) in spec.items():
        config: dict[str, Any] = {
            **fixed,
            **{
                key.partition(".")[2]: text
                for key, text in written.items()
                if key.startswith(f"{item}.")
            },
        }
        if scripts and item in scripts:
            config["code"] = scripts[item]
        nodes[item] = node(client, action, kind, name=item, config=config)
    for source, source_port, target, target_port in lines:
        connect(client, action, nodes[source], source_port, nodes[target], target_port)
    return Flow(example, action, nodes)


def run_flows(
    client: TestClient,
    tmp_path: Path,
    flows: list[Flow],
    *,
    mapping: dict[int, dict[str, str]] | None = None,
    status: str = "done",
    title: str = "Item",
) -> Made:
    """Place the flows one after the other, one stage each, and run the pipeline on a new card. ``mapping`` gives the inputs of the action
    in stage ``n`` (counted from 0). Code nodes run on the real host of the script."""
    use_runtime(client, HostRuntime(tmp_path))
    pipeline = build_pipeline(client, stages=len(flows))
    for (_, action), flow in zip(pipeline["stages"], flows, strict=True):
        link(client, pipeline, action, flow.action)
    for index, values in (mapping or {}).items():
        patched = client.patch(
            f"{graph_url(pipeline)}/nodes/{pipeline['stages'][index][1]['id']}",
            json={"config": {"input_values": values}},
        )
        assert patched.status_code == 200, patched.text
    task = make_task(client, title)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    return Made(task, wait_for_run(client, task, status, timeout=60), pipeline)


def step_named(run: dict[str, Any], name: str) -> dict[str, Any]:
    """The latest step of the node ``name``."""
    found = [s for s in run["node_results"] if s["node_name"] == name]
    if not found:
        raise HandbookError(f"the run has no step of a node named '{name}'")
    last: dict[str, Any] = found[-1]
    return last


def _same(actual: str, block: Block, what: str, page: str) -> None:
    got = actual.rstrip()
    if "match" in block.attrs:
        if not re.fullmatch(block.text.strip(), got):
            raise HandbookError(
                f"{page} line {block.line}: the {what} is not matched by /{block.text.strip()}/:\n{got}"
            )
    elif got != block.text.rstrip():
        raise HandbookError(
            f"{page} line {block.line}: the {what} is\n{got}\nthe page says\n{block.text.rstrip()}"
        )


def check_flows(client: TestClient, flows: list[Flow], made: Made) -> int:
    """Compare every expected block of the flows with what the run made; returns how many there were. A block is about the output of a step
    (``step=Node``), the data of a step (``expected-data``), its reason (``expected-error``), the comments of the card (``comments``), the files
    of the Workbench (``files``) or the note of the run (``note``)."""
    seen = 0
    for flow in flows:
        page = flow.example.path.name
        for kind, block in flow.example.observed:
            seen += 1
            what = block.attrs.get("step", "run")
            if "comments" in block.attrs:
                _same("\n".join(_comments(client, made.task)), block, "comments", page)
            elif "files" in block.attrs:
                text = "\n".join(f"{path}: {body}" for path, body in _files(client))
                _same(text, block, "files of the Workbench", page)
            elif "note" in block.attrs:
                _same(made.run["note"] or "", block, "note of the run", page)
            else:
                step = step_named(made.run, what)
                if kind == "expected-error":
                    if step["outcome"] != "fail":
                        raise HandbookError(f"{page} line {block.line}: step {what} did not fail")
                    _same(step["reason"] or "", block, f"reason of {what}", page)
                elif kind == "expected-data":
                    data = {k: v for k, v in (step["data"] or {}).items() if k != "files"}
                    if data != json.loads(block.text):
                        raise HandbookError(
                            f"{page} line {block.line}: the data of {what} is {data!r}, the page says {block.text.strip()}"
                        )
                else:
                    _same(step["output"] or "", block, f"output of {what}", page)
    return seen
