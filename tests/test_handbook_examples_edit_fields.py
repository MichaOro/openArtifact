"""The chapter ``docs/handbook/edit-fields.md``: its front matter follows the contract, and every pipeline example in it runs and gives the output the
page states. A pipeline example is declared by a block ``text example=NAME`` with its connections (``Node.port -> Node.port``); the settings that
are text are the ``setting=NAME.Node.key`` blocks of the page, the ones that are a choice are given here and must stand on the page."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from tests.handbook_examples import check_page, examples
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

ROOT = Path(__file__).parent.parent
PAGE = ROOT / "docs" / "handbook" / "edit-fields.md"
TEXT = PAGE.read_text(encoding="utf-8")
EXAMPLES = examples(PAGE)
MANIFEST = yaml.safe_load(
    (ROOT / "openartifact" / "graph" / "nodes" / "set.yaml").read_text(encoding="utf-8")
)

#: The nodes of a pipeline example: ``name: (kind, settings that are not text blocks of the page)``; all of them are Edit Fields nodes.
JSON: dict[str, Any] = {"mode": "json"}
MARKDOWN: dict[str, Any] = {"mode": "markdown"}
SPECS: dict[str, dict[str, dict[str, Any]]] = {
    "json-vars": {"Fill": JSON, "Use": {}},
    "json-refs": {"Name": {}, "Pack": JSON},
    "markdown-text": {"Write": MARKDOWN},
    "typed-fields": {"Fill": {}},
}


def _lines(text: str) -> list[tuple[str, str, str, str]]:
    found = []
    for line in text.splitlines():
        left, arrow, right = line.partition(" -> ")
        if arrow:
            source, _, source_port = left.strip().rpartition(".")
            target, _, target_port = right.strip().rpartition(".")
            found.append((source, source_port, target, target_port))
    return found


def test_the_front_matter_follows_the_contract_of_the_handbook() -> None:
    meta = check_page(PAGE)
    assert (meta["id"], meta["order"], meta["since"]) == ("edit-fields", 40, "0.5.0")
    assert {"variables", "json", "markdown"} <= set(meta["tags"])


def test_every_pipeline_example_of_the_page_is_built_by_this_test() -> None:
    assert set(EXAMPLES) == set(SPECS)


def test_the_choices_the_test_gives_stand_on_the_page_with_the_labels_of_the_manifest() -> None:
    mode = next(s for s in MANIFEST["settings"] if s.get("key") == "mode")
    assert f"**{mode['label']}**" in TEXT
    for value in ("json", "markdown"):
        assert f"`{mode['option_labels'][value]}`" in TEXT, value
    for key in ("markdown_name",):
        label = next(s["label"] for s in MANIFEST["settings"] if s.get("key") == key)
        assert f"**{label}**" in TEXT, key


@pytest.mark.parametrize("name", sorted(SPECS))
def test_a_pipeline_example_gives_the_output_the_page_states(name: str, client: TestClient) -> None:
    action = post(client, "/api/actions", name=name)
    nodes = {
        "Trigger": kind_of(client, action, "trigger"),
        "Output": kind_of(client, action, "output"),
    }
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    wiring = _lines(EXAMPLES[name].code)
    used = {n for edge in wiring for n in (edge[0], edge[2])} - set(nodes)
    assert used == set(SPECS[name]), f"{name}: the page connects {sorted(used)}"
    written = EXAMPLES[name].settings()
    for item, fixed in SPECS[name].items():
        config = {
            **fixed,
            **{
                key.partition(".")[2]: text
                for key, text in written.items()
                if key.startswith(f"{item}.")
            },
        }
        nodes[item] = node(client, action, "set", name=item, config=config)
    for source, source_port, target, target_port in wiring:
        connect(client, action, nodes[source], source_port, nodes[target], target_port)
    pipeline = build_pipeline(client, stages=1)
    link(client, pipeline, pipeline["stages"][0][1], action)
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(client, task, "done", timeout=30)
    seen = 0
    for _, block in EXAMPLES[name].observed:
        seen += 1
        step = [s for s in run["node_results"] if s["node_name"] == block.attrs["step"]][-1]
        assert step["output"].rstrip() == block.text.rstrip(), f"{name}: page line {block.line}"
    assert seen, f"{name} states no expected output"
