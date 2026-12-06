"""Run a pipeline example of a handbook page: the nodes it names, wired as the page draws them, started on a card.

A page declares an example with a block ``text example=NAME`` that holds its connections, one ``Node.port -> Node.port`` per line, and gives each
text setting in a block ``text setting=NAME.Node.key``. A test names the kind of every node and the settings that are a choice, not a text
(:data:`Spec`); everything else comes from the page. The blocks ``expected=NAME step=Node`` and ``expected-error=NAME step=Node`` of the page are
compared with the output and the reason of that step (:func:`check_observed`).
"""

from __future__ import annotations

from typing import Any

from tests.handbook_examples import Example, HandbookError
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

#: ``node name -> (kind, the settings that are not text blocks of the page)``.
Spec = dict[str, tuple[str, dict[str, Any]]]


def wiring(text: str) -> list[tuple[str, str, str, str]]:
    """The connections of an example block: ``(source, source port, target, target port)``."""
    found = []
    for line in text.splitlines():
        left, arrow, right = line.partition(" -> ")
        if arrow:
            source, _, source_port = left.strip().rpartition(".")
            target, _, target_port = right.strip().rpartition(".")
            found.append((source, source_port, target, target_port))
    return found


def build_action(client: Any, example: Example, spec: Spec, name: str) -> dict[str, Any]:
    """The action definition the example draws, with the settings of the page."""
    action = post(client, "/api/actions", name=name)
    nodes = {
        "Trigger": kind_of(client, action, "trigger"),
        "Output": kind_of(client, action, "output"),
    }
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    lines = wiring(example.code)
    used = {n for edge in lines for n in (edge[0], edge[2])} - set(nodes)
    if used != set(spec):
        raise HandbookError(
            f"{example.name}: the page connects {sorted(used)}, the test builds {sorted(spec)}"
        )
    written = example.settings()
    for item, (kind, fixed) in spec.items():
        config = {
            **fixed,
            **{
                key.partition(".")[2]: text
                for key, text in written.items()
                if key.startswith(f"{item}.")
            },
        }
        nodes[item] = node(client, action, kind, name=item, config=config)
    for source, source_port, target, target_port in lines:
        connect(client, action, nodes[source], source_port, nodes[target], target_port)
    return action


def run_action(
    client: Any,
    action: dict[str, Any],
    *,
    title: str = "Item",
    status: str = "done",
    input_values: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Place ``action`` in a pipeline with one stage (``input_values`` are what its inputs are mapped to), start it on a new card and return the
    finished run (its ``node_results`` are the steps)."""
    pipeline = build_pipeline(client, stages=1)
    link(client, pipeline, pipeline["stages"][0][1], action)
    if input_values:
        response = client.patch(
            f"{graph_url(pipeline)}/nodes/{pipeline['stages'][0][1]['id']}",
            json={"config": {"input_values": input_values}},
        )
        assert response.status_code == 200, response.text
    task = make_task(client, title)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    return wait_for_run(client, task, status, timeout=30)


def step_of(run: dict[str, Any], name: str) -> dict[str, Any]:
    """The latest step of the node ``name``."""
    found: dict[str, Any] = [s for s in run["node_results"] if s["node_name"] == name][-1]
    return found


def check_observed(example: Example, run: dict[str, Any]) -> int:
    """Compare every ``expected`` and ``expected-error`` block of the example with its step; returns how many there were."""
    seen = 0
    for kind, block in example.observed:
        step = step_of(run, block.attrs["step"])
        want = block.text.rstrip()
        if kind == "expected":
            got = (step["output"] or "").rstrip()
        elif kind == "expected-error":
            got = (step["reason"] or "").rstrip()
        else:
            raise HandbookError(f"{example.name}: no test reads a {kind} block")
        if got != want:
            raise HandbookError(
                f"{example.path.name} line {block.line}: step {block.attrs['step']} has\n{got}\nthe page says\n{want}"
            )
        seen += 1
    return seen
