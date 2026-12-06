"""The chapter ``docs/handbook/variables-and-references.md``: its front matter follows the contract, every pipeline example in it gives the output the
page states, and every message it quotes is the one a step shows."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.handbook_examples import Example, check_page, examples
from tests.handbook_pipeline_example import (
    Spec,
    build_action,
    check_observed,
    run_action,
    step_of,
)
from tests.helpers import graph_url, kind_of, post

ROOT = Path(__file__).parent.parent
PAGE = ROOT / "docs" / "handbook" / "variables-and-references.md"
TEXT = PAGE.read_text(encoding="utf-8")
EXAMPLES = examples(PAGE)

SET: tuple[str, dict[str, Any]] = ("set", {})
JSON: tuple[str, dict[str, Any]] = ("set", {"mode": "json"})
#: The pipeline examples of the page: ``name: (nodes, the title of the card)``.
SPECS: dict[str, tuple[Spec, str]] = {
    "card-refs": ({"Use": SET}, "Write the release notes"),
    "result-fields": ({"Fill": SET, "Use": SET}, "Item"),
    "json-travel": ({"Fill": JSON, "Use": SET}, "Item"),
}

#: The mistakes of the table "Errors and what they say": the lines of an Edit Fields node ``Use`` (and the nodes around it), and the reason the
#: step shows. The table of the page holds each reason as it is.
ERRORS: list[tuple[str, str, str]] = [
    ("a = ${var.token}", "Use", "Field 'a': ${var.token}: variable 'token' is not set"),
    (
        "a = ${card.priority}",
        "Use",
        "Field 'a': ${card.priority}: the artifact has no field \"priority\" (it has: title, body, text, number, id)",
    ),
    ("a = ${(Nope).output}", "Use", "Field 'a': ${(Nope).output}: no node is named \"Nope\""),
    (
        "a = ${(Later).output}",
        "Use",
        "Field 'a': ${(Later).output}: node \"Later\" has not run yet",
    ),
    (
        "a = ${loop.item}",
        "Use",
        "Field 'a': ${loop.item}: there is no For Each here: ${loop.item} works only in the branch of a For Each node",
    ),
    (
        "a = ${input.who}",
        "Use",
        "Field 'a': ${input.who}: there is no input 'who' here (the inputs are: none)",
    ),
]


def _example(name: str) -> Example:
    return EXAMPLES[name]


def test_the_front_matter_follows_the_contract_of_the_handbook() -> None:
    meta = check_page(PAGE)
    assert (meta["id"], meta["since"]) == ("variables-and-references", "0.1.0")


def test_every_pipeline_example_of_the_page_is_built_by_this_test() -> None:
    assert set(EXAMPLES) == set(SPECS) | {"inputs"}


@pytest.mark.parametrize("name", sorted(SPECS))
def test_a_pipeline_example_gives_the_output_the_page_states(name: str, client: TestClient) -> None:
    spec, title = SPECS[name]
    action = build_action(client, _example(name), spec, name)
    run = run_action(client, action, title=title)
    assert check_observed(_example(name), run) == 1
    assert title in TEXT


def test_an_input_declared_on_the_trigger_is_read_inside_the_action(client: TestClient) -> None:
    action = build_action(client, _example("inputs"), {"Say": SET}, "Greet")
    trigger = kind_of(client, action, "trigger")
    declared = [{"name": "who", "type": "text", "required": True}]
    response = client.patch(
        f"{graph_url(action)}/nodes/{trigger['id']}", json={"config": {"inputs": declared}}
    )
    assert response.status_code == 200, response.text
    run = run_action(client, action, input_values={"who": "${card.title}"})
    assert check_observed(_example("inputs"), run) == 1
    assert "`${card.title}`" in TEXT


@pytest.mark.parametrize(("line", "node", "reason"), ERRORS)
def test_an_error_message_of_the_page_is_the_one_the_step_shows(
    line: str, node: str, reason: str, client: TestClient
) -> None:
    after = line == "a = ${(Later).output}"
    code = "Trigger.out -> Use.in\nUse.pass -> Later.in\nLater.pass -> Output.pass"
    spec: Spec = {"Use": SET, "Later": SET}
    settings = {"Use.fields": line, "Later.fields": "b = 1"}
    if not after:
        code = "Trigger.out -> Use.in\nUse.pass -> Output.pass"
        spec = {"Use": SET}
    shown = Example("error", PAGE, code, 1)
    shown._settings.update(settings)
    action = build_action(client, shown, spec, "Errors")
    run = run_action(client, action, status="failed")
    assert step_of(run, node)["reason"] == reason
    assert f"`{reason}`" in TEXT


def test_a_secret_is_refused_in_an_edit_fields_line_with_the_message_of_the_page(
    client: TestClient,
) -> None:
    action = post(client, "/api/actions", name="Secret")
    answer = client.post(
        f"{graph_url(action)}/nodes",
        json={"kind": "set", "name": "Use", "config": {"fields": "a = ${secret:TOKEN}"}},
    )
    assert answer.status_code == 422
    assert (
        answer.json()["detail"]
        == "${secret:NAME} cannot be a field: a variable is plain data that later nodes and the history show"
    )
    assert (
        "`${secret:NAME} cannot be a field: a variable is plain data that later nodes and the history show`"
        in TEXT
    )


def test_a_malformed_reference_stays_as_it_is(client: TestClient) -> None:
    shown = Example("malformed", PAGE, "Trigger.out -> Use.in\nUse.pass -> Output.pass", 1)
    shown._settings["Use.fields"] = "a = ${card/title}"
    action = build_action(client, shown, {"Use": SET}, "Malformed")
    run = run_action(client, action)
    assert step_of(run, "Use")["output"] == '{"a":"${card/title}"}'
    assert "`${card/title}` is not a reference" in TEXT
