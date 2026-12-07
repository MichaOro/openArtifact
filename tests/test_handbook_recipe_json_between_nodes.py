"""The recipe ``docs/handbook/recipes-json-between-nodes.md``: the page is the configuration. The test builds the two definitions and the pipeline from its
blocks, runs it (the Code node on the real host of the script), and compares each step and the comment with the page; the failures the page
quotes are the messages of the application."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.handbook_flow_example import Flow, check_flows, step_named
from tests.handbook_recipe_support import (
    Spec,
    Stage,
    build_definition,
    build_recipe_pipeline,
    check_front,
    page,
    start_and_wait,
    step_data,
    step_output,
)
from tests.helpers import graph_url

STEM = "recipes-json-between-nodes"
PATH, TEXT, EXAMPLES = page(STEM)
TITLE = "Ada Lovelace"
MAKE: Spec = {
    "Order": ("set", {}),
    "Price": ("script", {}),
    "Keep": ("set", {}),
}
READ: Spec = {
    "Take": ("set", {}),
    "Facts": ("set", {}),
    "Note": ("artifact", {"resource": "Comment"}),
}


def _build(client: TestClient) -> tuple[Flow, Flow, dict[str, Any]]:
    make = build_definition(
        client, EXAMPLES["make"], MAKE, scripts={"Price": EXAMPLES["price"].code}, name="MakeOrder"
    )
    read = build_definition(client, EXAMPLES["read"], READ, name="ReadOrder")
    pipeline = build_recipe_pipeline(
        client,
        EXAMPLES["order-pipeline"],
        [Stage("Build", make), Stage("Read", read)],
        {},
    )
    return make, read, pipeline


def _set(client: TestClient, flow: Flow, node: str, **config: Any) -> None:
    patched = client.patch(
        f"{graph_url(flow.action)}/nodes/{flow.nodes[node]['id']}", json={"config": config}
    )
    assert patched.status_code == 200, patched.text


def test_the_front_matter_follows_the_contract() -> None:
    check_front(STEM, 2330, "0.5.0")


def test_the_object_travels_through_the_nodes_and_the_actions_as_the_page_states(
    client: TestClient, tmp_path: Path
) -> None:
    *_, pipeline = _build(client)
    made = start_and_wait(client, tmp_path, pipeline, title=TITLE)
    step_output(made, EXAMPLES["make"], "Order", PATH.name)
    step_data(made, EXAMPLES["make"], "Price", PATH.name)
    step_output(made, EXAMPLES["read"], "Facts", PATH.name)
    assert check_flows(client, [Flow(EXAMPLES["order-pipeline"], pipeline, {})], made) == 1
    first = step_named(made.run, "Keep")
    assert first["data"]["order"]["status"] == "priced", "the variable now holds the changed copy"


# ── the failures the page quotes ─────────────────────────────────────

BIG = '{"order": {"text": "' + "x" * 40000 + '"}}'
CASES = {
    "text": (
        "read",
        "Take",
        {"fields": "order = ${input.order}"},
        "\"ReadOrder\" failed: Field 'id': ${var.order.id}: the variable 'order' has no 'id'",
        "",
    ),
    "phone": (
        "read",
        "Facts",
        {"fields": "phone = ${var.order.customer.phone}"},
        "\"ReadOrder\" failed: Field 'phone': ${var.order.customer.phone}: the variable 'order' has no 'phone'",
        "",
    ),
    "index": (
        "read",
        "Facts",
        {"fields": "x = ${var.order.items.5.sku}"},
        "\"ReadOrder\" failed: Field 'x': ${var.order.items.5.sku}: the variable 'order' has no '5'",
        "",
    ),
    "script": (
        "make",
        "Price",
        {"code": 'order = context["vars"]["orders"]\nresult = {}'},
        "\"MakeOrder\" failed: The script raised KeyError: 'orders' (line 1)",
        "script_failed",
    ),
    "deep": (
        "make",
        "Order",
        {"json": '{"order": {"a": {"b": {"c": {"d": 1}}}}}'},
        "\"MakeOrder\" failed: Invalid fields: variable 'order': lists and objects may be nested at most 3 levels",
        "invalid_input",
    ),
    "big": (
        "make",
        "Order",
        {"json": BIG},
        "\"MakeOrder\" failed: The script raised KeyError: 'order' (line 1)",
        "script_failed",
    ),
}


@pytest.mark.parametrize("name", list(CASES))
def test_the_failures_the_page_quotes_are_the_messages_of_the_application(
    name: str, client: TestClient, tmp_path: Path
) -> None:
    which, node, config, note, kind = CASES[name]
    make, read, pipeline = _build(client)
    _set(client, make if which == "make" else read, node, **config)
    made = start_and_wait(client, tmp_path, pipeline, title=TITLE, status="failed")
    assert made.run["note"] == note
    reason = note.split(" failed: ", 1)[1]
    assert f"`{reason}`" in TEXT or f"`{reason.replace(' (line 1)', '')}" in TEXT, reason
    if kind:
        failed = [s["error_kind"] for s in made.run["node_results"] if s["outcome"] == "fail"]
        assert failed == [kind]


def test_a_mistake_in_the_json_and_a_key_that_is_no_variable_name_are_refused_at_save(
    client: TestClient,
) -> None:
    make, *_ = _build(client)
    node = make.nodes["Order"]
    url = f"{graph_url(make.action)}/nodes/{node['id']}"
    broken = client.patch(url, json={"config": {"json": '{"order": {"id": 1042,\n "customer": }}'}})
    assert broken.status_code == 422
    assert broken.json()["detail"] == "The JSON is not valid (line 2, column 14): Expecting value"
    key = client.patch(url, json={"config": {"json": '{"Order": 1}'}})
    assert key.status_code == 422
    assert key.json()["detail"] == (
        "The key 'Order' at $.Order is not a variable name (lowercase letters, digits and "
        "underscores, starting with a letter, at most 64 characters)"
    )
    for text in (broken.json()["detail"], key.json()["detail"]):
        assert f"`{text}`" in TEXT


# ── the other way: the object in a file ──────────────────────────────


def test_the_object_can_travel_as_a_file_to_a_second_code_node(
    client: TestClient, tmp_path: Path
) -> None:
    own = EXAMPLES["filed"]
    merged = replace(
        own,
        _settings={
            **{k: v for k, v in EXAMPLES["make"].settings().items() if k.startswith("Order.")},
            **own.settings(),
        },
    )
    spec: Spec = {"Order": ("set", {}), "Price": ("script", {}), "Report": ("script", {})}
    flow = build_definition(
        client,
        merged,
        spec,
        scripts={"Price": EXAMPLES["filed-price"].code, "Report": EXAMPLES["filed-report"].code},
        name="OrderFile",
    )
    pipeline = build_recipe_pipeline(client, EXAMPLES["filed-pipeline"], [Stage("Build", flow)], {})
    made = start_and_wait(client, tmp_path, pipeline, title=TITLE)
    step_output(made, own, "Report", PATH.name)
