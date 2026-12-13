"""The recipe ``docs/handbook/recipes-first-pipeline.md``: the page is the configuration. The test builds the two definitions and the pipeline from its
blocks, starts it on a card, and compares the steps, the comment and the card field with what the page states; the failure messages the page
quotes are the ones the application gives."""

from __future__ import annotations

from pathlib import Path
from typing import Any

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

STEM = "recipes-first-pipeline"
PATH, TEXT, EXAMPLES = page(STEM)
TITLE = "Printer on floor 2 is broken"
HEADLINE = "[normal] Printer on floor 2 is broken"
SET: Spec = {"Build": ("set", {})}
REPORT: Spec = {"Comment": ("artifact", {}), "Mark": ("artifact", {})}


def _fields(client: TestClient) -> None:
    response = client.put(
        "/api/artifact-fields",
        json={"fields": [{"name": "headline", "label": "Headline", "kind": "text"}]},
    )
    assert response.status_code == 200, response.text


def _build(client: TestClient) -> tuple[Any, Any, dict[str, Any]]:
    _fields(client)
    summarise = build_definition(client, EXAMPLES["summarise"], SET, name="Summarise")
    report = build_definition(client, EXAMPLES["report"], REPORT, name="Report")
    pipeline = build_recipe_pipeline(
        client,
        EXAMPLES["headline"],
        [Stage("Prepare", summarise), Stage("Publish", report)],
        {},
    )
    return summarise, report, pipeline


def test_the_front_matter_follows_the_contract() -> None:
    check_front(STEM, 2310, "0.1.0")


def test_the_pipeline_of_the_page_runs_and_gives_what_the_page_states(
    client: TestClient, tmp_path: Path
) -> None:
    *_, pipeline = _build(client)
    made = start_and_wait(client, tmp_path, pipeline, title=TITLE)
    step_output(made, EXAMPLES["summarise"], "Build", PATH.name)
    assert check_flows(client, [Flow(EXAMPLES["headline"], pipeline, {})], made) == 1
    card = client.get(f"/api/tasks/{made.task['id']}").json()
    assert card["fields"] == {"headline": HEADLINE}
    for name in ("Build", "Comment", "Mark"):
        assert step_named(made.run, name)["outcome"] == "pass"
    assert HEADLINE in TEXT and "${card.headline}" in TEXT


# ── the failures the page quotes ─────────────────────────────────────


def _set_input_values(
    client: TestClient, pipeline: dict[str, Any], stage: int, values: dict[str, str]
) -> None:
    action = pipeline["stages"][stage][1]
    patched = client.patch(
        f"{graph_url(pipeline)}/nodes/{action['id']}", json={"config": {"input_values": values}}
    )
    assert patched.status_code == 200, patched.text


def _misspell(client: TestClient, summarise: Flow) -> None:
    build = summarise.nodes["Build"]
    patched = client.patch(
        f"{graph_url(summarise.action)}/nodes/{build['id']}",
        json={"config": {"fields": "headline = ${input.topc}"}},
    )
    assert patched.status_code == 200, patched.text


def test_every_failure_the_page_quotes_is_the_message_of_the_application(
    client: TestClient, tmp_path: Path
) -> None:
    summarise, *_, pipeline = _build(client)
    _set_input_values(client, pipeline, 0, {"topic": ""})
    assert _fails(client, tmp_path, pipeline) == (
        "\"Summarise\" failed: Summarise: input 'topic' is required and has no value"
    )
    _set_input_values(client, pipeline, 0, {"topic": "${card.title}"})
    _misspell(client, summarise)
    assert _fails(client, tmp_path, pipeline) == (
        "\"Summarise\" failed: Field 'headline': ${input.topc}: "
        "there is no input 'topc' here (the inputs are: topic, priority)"
    )


def test_a_missing_value_of_the_second_action_and_a_missing_card_field(
    client: TestClient, tmp_path: Path
) -> None:
    *_, pipeline = _build(client)
    _set_input_values(client, pipeline, 1, {})
    assert _fails(client, tmp_path, pipeline) == (
        "\"Report\" failed: Report: input 'headline' is required and has no value"
    )


def test_without_the_card_field_the_comment_is_written_and_the_run_fails(
    client: TestClient, tmp_path: Path
) -> None:
    summarise = build_definition(client, EXAMPLES["summarise"], SET, name="Summarise")
    report = build_definition(client, EXAMPLES["report"], REPORT, name="Report")
    pipeline = build_recipe_pipeline(
        client, EXAMPLES["headline"], [Stage("Prepare", summarise), Stage("Publish", report)], {}
    )
    made = start_and_wait(client, tmp_path, pipeline, title=TITLE, status="failed")
    assert made.run["note"] == "\"Report\" failed: Unknown field 'headline'. Fields: none"
    assert step_named(made.run, "Mark")["reason"] == "Unknown field 'headline'. Fields: none"
    comments = client.get(f"/api/tasks/{made.task['id']}/comments").json()
    assert [c["body"] for c in comments] == [f"Summary: {HEADLINE}"], "the comment stays"
    assert "Unknown field 'headline'. Fields: none" in TEXT
    assert "has already written its comment" in TEXT


def _fails(client: TestClient, tmp_path: Path, pipeline: dict[str, Any]) -> str:
    made = start_and_wait(client, tmp_path, pipeline, title=TITLE, status="failed")
    note = str(made.run["note"])
    assert f"| `{note}` |" in TEXT or f"`{note}`" in TEXT, note
    return note


# ── the other way: a Code node instead of Edit Fields ────────────────

LONG = "Printer on floor 2 is broken and the toner is empty"


def test_a_code_node_makes_the_headline_the_other_way_round(
    client: TestClient, tmp_path: Path
) -> None:
    _fields(client)
    summarise = build_definition(
        client,
        EXAMPLES["summarise-code"],
        {"Pick": ("set", {}), "Build": ("script", {})},
        scripts={"Build": EXAMPLES["headline-code"].code},
        name="Summarise",
    )
    report = build_definition(client, EXAMPLES["report"], REPORT, name="Report")
    pipeline = build_recipe_pipeline(
        client, EXAMPLES["headline"], [Stage("Prepare", summarise), Stage("Publish", report)], {}
    )
    made = start_and_wait(client, tmp_path, pipeline, title=LONG)
    step_data(made, EXAMPLES["summarise-code"], "Build", PATH.name)
    comments = client.get(f"/api/tasks/{made.task['id']}/comments").json()
    assert [c["body"] for c in comments] == ["Summary: [NORMAL] Printer on floor 2 is broken..."]
