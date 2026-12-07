"""The recipe ``docs/handbook/recipes-several-agents.md``: the page is the configuration. Three agents run for real in three stages (the first with a Hand
Over tool, the third with an answer format); the model is the fake of the agent tests and answers from a script, so nothing reaches a real model or the
network. The test builds the agents, the three definitions and the pipeline from the blocks of the page, runs it on a card and compares the prompts the
models got and the comment with the page; the messages the page quotes are the ones of the application."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from tests.agent_support import FakeLlm, completion
from tests.handbook_examples import Block
from tests.handbook_flow_example import Flow, check_flows, step_named
from tests.handbook_recipe_agents import api, llm, make_agent, provider, script
from tests.handbook_recipe_support import (
    Spec,
    Stage,
    build_definition,
    build_recipe_pipeline,
    check_front,
    page,
    same,
    start_and_wait,
)
from tests.helpers import graph_url
from tests.test_agent_tools_run import tool_answer

__all__ = ["api", "llm"]  # fixtures, used by name

STEM = "recipes-several-agents"
PATH, TEXT, EXAMPLES = page(STEM)
TITLE = "Sorting photos by date"
NOTES = json.loads(EXAMPLES["team-notes"].code)
TEXT_OF_DRAFT = EXAMPLES["team-text"].code
VERDICT = json.loads(EXAMPLES["team-verdict"].code)


def _block(name: str) -> Block:
    return Block("text", {}, EXAMPLES[name].code, EXAMPLES[name].line)


def _build(client: TestClient, model: FakeLlm) -> tuple[list[Flow], dict[str, Any]]:
    provider(client, model)
    research = build_definition(
        client,
        EXAMPLES["team-research"],
        {
            "Collect": (
                "agent",
                {"agent_id": make_agent(client, EXAMPLES["team-research"], "Researcher")["id"]},
            ),
            "Notes": ("handover_tool", {}),
        },
        name="Research",
    )
    draft = build_definition(
        client,
        EXAMPLES["team-draft"],
        {
            "Write": (
                "agent",
                {"agent_id": make_agent(client, EXAMPLES["team-draft"], "Writer")["id"]},
            )
        },
        name="Draft",
    )
    check_spec: Spec = {
        "Judge": (
            "agent",
            {"agent_id": make_agent(client, EXAMPLES["team-check"], "Checker")["id"]},
        ),
        "Note": ("artifact", {"resource": "Comment"}),
    }
    check = build_definition(client, EXAMPLES["team-check"], check_spec, name="Check")
    flows = [research, draft, check]
    pipeline = build_recipe_pipeline(
        client,
        EXAMPLES["team"],
        [Stage("Gather", research), Stage("Compose", draft), Stage("Verify", check)],
        {},
    )
    return flows, pipeline


def _script(model: FakeLlm) -> None:
    script(
        model,
        (200, tool_answer(("n1", "Notes", NOTES))),
        (200, completion("The facts are handed over.")),
        (200, completion(TEXT_OF_DRAFT)),
        (200, tool_answer(("v1", "report_result", VERDICT))),
    )


def test_the_front_matter_follows_the_contract() -> None:
    check_front(STEM, 2380, "0.1.0")


def test_each_agent_gets_what_the_one_before_handed_over_and_the_comment_is_the_result(
    api: TestClient, tmp_path: Path, llm: FakeLlm
) -> None:
    _, pipeline = _build(api, llm)
    _script(llm)
    made = start_and_wait(api, tmp_path, pipeline, title=TITLE)
    first = llm.completions()[0]["json"]
    prompts = [c["json"]["messages"][-1]["content"] for c in llm.completions()]
    assert (
        prompts[0]
        == f"Collect three short, true facts about this topic and hand them over with the tool Notes: {TITLE}"
    )
    same(prompts[2], _block("team-prompt"), "prompt of the writer", PATH.name)
    assert TEXT_OF_DRAFT in prompts[3]
    offered = [t["function"]["name"] for t in llm.completions()[3]["json"]["tools"]]
    assert offered == ["report_result"]
    assert [t["function"]["name"] for t in first["tools"]] == ["Notes"]
    assert step_named(made.run, "Note")["outcome"] == "pass"
    assert check_flows(api, [Flow(EXAMPLES["team"], pipeline, {})], made) == 1


# ── the messages the page quotes ─────────────────────────────────────


def _values(
    client: TestClient, pipeline: dict[str, Any], stage: int, values: dict[str, str]
) -> None:
    action = pipeline["stages"][stage][1]
    patched = client.patch(
        f"{graph_url(pipeline)}/nodes/{action['id']}", json={"config": {"input_values": values}}
    )
    assert patched.status_code == 200, patched.text


def _fails(
    client: TestClient, tmp_path: Path, pipeline: dict[str, Any], note: str
) -> dict[str, Any]:
    made = start_and_wait(client, tmp_path, pipeline, title=TITLE, status="failed")
    assert made.run["note"] == note
    return made.run


def test_a_missing_value_between_two_actions_fails_the_action_that_needs_it(
    api: TestClient, llm: FakeLlm, tmp_path: Path
) -> None:
    _, pipeline = _build(api, llm)
    _values(api, pipeline, 0, {})
    _fails(
        api,
        tmp_path,
        pipeline,
        "\"Research\" failed: Research: input 'topic' is required and has no value",
    )
    assert llm.completions() == [], "no model was asked"
    assert "`Research: input 'topic' is required and has no value`" in TEXT


def test_a_reference_to_a_value_the_first_action_did_not_hand_over(
    api: TestClient, llm: FakeLlm, tmp_path: Path
) -> None:
    _, pipeline = _build(api, llm)
    _values(api, pipeline, 1, {"points": "${node:Research.data.pointz}"})
    _script(llm)
    made = start_and_wait(api, tmp_path, pipeline, title=TITLE, status="failed")
    tail = "the data of node \"Action\" has no 'pointz'"
    assert made.run["note"].startswith("\"Draft\" failed: Draft: input 'points': ${node:")
    assert made.run["note"].endswith(tail) and f"{tail}`" in TEXT


def test_the_tool_refuses_a_document_without_its_field_and_a_wrong_verdict_fails_the_third(
    api: TestClient, llm: FakeLlm, tmp_path: Path
) -> None:
    _, pipeline = _build(api, llm)
    script(
        llm,
        (200, tool_answer(("n1", "Notes", {}))),
        (200, tool_answer(("n2", "Notes", NOTES))),
        (200, completion("done")),
        (200, completion(TEXT_OF_DRAFT)),
        (200, tool_answer(("v1", "report_result", {"ok": "maybe"}))),
        (200, tool_answer(("v2", "report_result", {"ok": "maybe"}))),
    )
    made = start_and_wait(api, tmp_path, pipeline, title=TITLE, status="failed")
    refused = (
        "Error: the document was not accepted: 'points' is required. "
        "Call the tool again with a corrected document."
    )
    step = step_named(made.run, "Collect")
    url = f"/api/tasks/{made.task['id']}/executions/{made.run['execution_id']}/steps/{step['id']}"
    calls = [c for t in api.get(url).json()["detail"]["turns"] for c in t["tool_calls"]]
    assert [c["result"] for c in calls] == [refused, "handed over"] and f"`{refused}`" in TEXT
    reason = (
        "The answer did not fit the answer format, also after one correction: "
        "'ok' must be true or false"
    )
    assert made.run["note"] == f'"Check" failed: {reason}' and f"`{reason}`" in TEXT
    assert step_named(made.run, "Judge")["error_kind"] == "result_invalid"
    assert step_named(made.run, "Write")["outcome"] == "pass", "the earlier agents had passed"


def test_the_three_agents_in_one_action_give_the_same_comment(
    api: TestClient, llm: FakeLlm, tmp_path: Path
) -> None:
    provider(api, llm)
    ids = {
        name: make_agent(api, EXAMPLES[example], name)["id"]
        for name, example in (
            ("Researcher", "team-research"),
            ("Writer", "team-draft"),
            ("Checker", "team-check"),
        )
    }
    inherited = {
        key: text
        for example, prefixes in (
            ("team-research", ("Trigger.", "Collect.", "Notes.")),
            ("team-check", ("Note.operation",)),
        )
        for key, text in EXAMPLES[example].settings().items()
        if key.startswith(prefixes)
    }
    own = EXAMPLES["team-one"]
    merged = replace(own, _settings={**inherited, **own.settings()})
    spec: Spec = {
        "Collect": ("agent", {"agent_id": ids["Researcher"]}),
        "Notes": ("handover_tool", {}),
        "Write": ("agent", {"agent_id": ids["Writer"]}),
        "Judge": ("agent", {"agent_id": ids["Checker"]}),
        "Note": ("artifact", {"resource": "Comment"}),
    }
    flow = build_definition(api, merged, spec, name="Team")
    pipeline = build_recipe_pipeline(
        api, EXAMPLES["team-one-pipeline"], [Stage("Gather", flow)], {}
    )
    _script(llm)
    made = start_and_wait(api, tmp_path, pipeline, title=TITLE)
    assert check_flows(api, [Flow(EXAMPLES["team"], pipeline, {})], made) == 1
