"""A node card never shows an id (ADR-082 addendum 3): the line under the name of an If node whose condition refers to an earlier node by its
id reads the node's NAME, in the editor (the definition) and in the execution view (the frozen graph of a run)."""

from __future__ import annotations

import re
from typing import Any

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.helpers import execution_of, flow_url, run_started
from tests.helpers import (
    build_definition,
    build_pipeline,
    connect,
    if_config,
    kind_of,
    link,
    node,
)

UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}")


def _pipeline_with_a_condition_by_id(api: httpx.Client) -> tuple[dict[str, Any], dict[str, Any]]:
    pipeline = build_pipeline(api, stages=1, name="Names flow")
    definition = build_definition(api, "Decide on it", output=None, fail_enabled=True)
    trigger, output = kind_of(api, definition, "trigger"), kind_of(api, definition, "output")
    fetch = node(
        api,
        definition,
        "code",
        name="Summarise",
        config={"language": "python", "code": "print('x')"},
    )
    decide = node(
        api,
        definition,
        "if",
        name="Is it there",
        config=if_config(f"${{node:{fetch['id']}.output}}", "is not empty"),
    )
    connect(api, definition, trigger, "out", fetch, "in")
    connect(api, definition, fetch, "pass", decide, "in")
    connect(api, definition, decide, "pass", output, "pass")
    connect(api, definition, decide, "not_pass", output, "pass")
    connect(api, definition, decide, "fail", output, "fail")
    link(api, pipeline, pipeline["stages"][0][1], definition)
    return pipeline, definition


def test_the_if_node_names_the_node_it_refers_to_in_the_editor_and_in_a_run(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, definition = _pipeline_with_a_condition_by_id(api)
    # the editor: the definition of the action
    page.goto(f"{base_url}/actions/{definition['slug']}")
    card = page.locator(".ge-node[aria-label^='If: Is it there']")
    expect(card).to_be_visible()
    expect(card.locator(".ge-node__kind")).to_have_text("${node:Summarise.output} is not empty")
    assert not UUID.search(card.inner_text())
    # the execution view: the frozen graph of a run (the names of that run's snapshot)
    task: dict[str, Any] = api.post("/api/tasks", json={"title": "Item"}).json()
    run_started(api, task, pipeline)
    page.goto(flow_url(base_url, task, execution_of(api, task)))
    page.locator(".ge-node[aria-label^='Action: Decide on it']").dblclick()
    frozen = page.locator(".ge-node[aria-label^='If: Is it there']")
    expect(frozen).to_be_visible()
    expect(frozen.locator(".ge-node__kind")).to_have_text("${node:Summarise.output} is not empty")
    assert not UUID.search(frozen.inner_text())
