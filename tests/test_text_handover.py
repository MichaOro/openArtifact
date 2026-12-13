"""A text of any length up to the standard (100,000 characters) is handed from the Output of one action to the Trigger of another one as text (ADR-146).

What the run context cannot keep is a file of the node (ADR-142); the system turns it back into the text where a reference reads it, so the one
notation ``${node:ID.data.field}`` is right for a short and for a long text. Three actions in a row (A -> B -> C) hand the same fields on; a Code
node reads what each Trigger received, and its checksums are compared with the texts that were put in.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine.context import ContextError, NodeIndex, RunContext, RunView
from tests.agent_support import FakeLlm, completion, make_agent, make_provider
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    if_config,
    kind_of,
    link,
    make_task,
    node,
    post,
    run_of,
    wait_for_run,
)
from tests.test_agent_tools_run import api, llm, tool_answer
from tests.test_handover_tool import run

__all__ = ["api", "llm"]  # the fixtures of the agent tool tests, used by name

#: The texts of the case: a review of about 2 KB, a user prompt of about 12 KB and a system prompt of about 13 KB, with characters of
#: more than one byte so that the size in bytes and the length in characters differ.
REVIEW = ("Review line äö€ \n" * 200)[:2_000]
USER_PROMPT = ("User prompt line ß€ \n" * 700)[:12_000]
SYSTEM_PROMPT = ("System prompt line ü€ \n" * 700)[:13_000]
THREE = {"review": REVIEW, "user_prompt": USER_PROMPT, "system_prompt": SYSTEM_PROMPT}

#: A Code node that reports the length and the checksum of every input its action received (it reads the run context as a file).
DIGEST = (
    "python3 -c \"import json,hashlib;i=json.load(open('context.json'))['inputs'];"
    "print(json.dumps({'ok':True,'data':{k:[len(v),hashlib.sha256(v.encode()).hexdigest()] for k,v in i.items()}}))\""
)


@pytest.fixture
def hand_client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(
        update={"http_allow_private_networks": True, "code_nodes_without_token": True}
    )
    with TestClient(_create_app(settings)) as client:
        yield client


def _sum(text: str) -> list[Any]:
    return [len(text), hashlib.sha256(text.encode()).hexdigest()]


def _action(
    client: TestClient,
    name: str,
    fields: list[str],
    values: dict[str, str],
    digest: str | None = None,
) -> dict[str, Any]:
    """An action that takes ``fields`` as required text inputs and hands each back as the output of the same name (``values``: what the
    Output says for it); with ``digest`` a Code node of that name sits between Trigger and Output."""
    action = post(client, "/api/actions", name=name)
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    last, port = trigger, "out"
    if digest is not None:
        code = node(client, action, "code", name=digest, config={"language": "sh", "code": DIGEST})
        connect(client, action, trigger, "out", code, "in")
        last, port = code, "pass"
    connect(client, action, last, port, output, "pass")
    declared = {
        "trigger": ("inputs", [{"name": f, "type": "text", "required": True} for f in fields]),
        "output": (
            "outputs",
            [{"name": f, "type": "text", "value": values[f]} for f in fields],
        ),
    }
    for kind, (key, value) in declared.items():
        found = kind_of(client, action, kind)
        response = client.patch(
            f"{graph_url(action)}/nodes/{found['id']}", json={"config": {key: value}}
        )
        assert response.status_code == 200, response.text
    return action


def _pipeline(
    client: TestClient, placements: list[tuple[dict[str, Any], dict[str, str]]]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """One stage that places the actions in a row; in the input values of a placement ``{0}``, ``{1}`` stand for ``node:<id>`` of the
    placements before it."""
    pipeline = post(client, "/api/pipelines", name="Hand over")
    trigger, complete = kind_of(client, pipeline, "trigger"), kind_of(client, pipeline, "complete")
    stage = node(client, pipeline, "stage", name="Stage")
    connect(client, pipeline, trigger, "out", stage, "start")
    connect(client, pipeline, stage, "end", complete, "in")
    placed: list[dict[str, Any]] = []
    previous, port = stage, "start"
    for definition, values in placements:
        action = node(client, pipeline, "action", stage_id=stage["id"], x=24, y=48)
        connect(client, pipeline, previous, port, action, "in")
        previous, port = action, "pass"
        mapped = {k: v.format(*[f"node:{p['id']}" for p in placed]) for k, v in values.items()}
        response = client.patch(
            f"{graph_url(pipeline)}/nodes/{action['id']}",
            json={"definition_id": definition["id"], "config": {"input_values": mapped}},
        )
        assert response.status_code == 200, response.text
        placed.append(action)
    connect(client, pipeline, previous, port, stage, "end")
    return pipeline, placed


def _run(client: TestClient, pipeline: dict[str, Any], status: str = "done") -> dict[str, Any]:
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, status)
    execution_id = run_of(client, task)["execution_id"]
    detail = client.get(f"/api/tasks/{task['id']}/executions/{execution_id}").json()
    assert isinstance(detail, dict)
    return detail


def _chain(
    client: TestClient, texts: dict[str, str], hand_on: dict[str, str] | None = None
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """A -> B -> C: A is given the texts and hands them out, B takes them from A (``.data.``), checks them with a Code node and hands them on,
    C takes them from B and checks them. ``hand_on`` changes what A's Output says for a field (default: the input as it is)."""
    fields = list(texts)
    out_a = {f: "${input." + f + "}" for f in fields} | (hand_on or {})
    a = _action(client, "A", fields, out_a)
    own = {f: "${input." + f + "}" for f in fields}
    b = _action(client, "B", fields, own, digest="Digest B")
    c = _action(client, "C", fields, own, digest="Digest C")
    return _pipeline(
        client,
        [
            (a, dict(texts)),
            (b, {f: "${{{0}.data." + f + "}}" for f in fields}),
            (c, {f: "${{{1}.data." + f + "}}" for f in fields}),
        ],
    )


def _data(detail: dict[str, Any], name: str) -> dict[str, Any]:
    return detail["context"]["nodes"][name.replace(" ", "_")]["data"]  # type: ignore[no-any-return]


def test_three_texts_of_two_to_thirteen_kilobytes_pass_a_to_b_to_c_as_texts(
    hand_client: TestClient,
) -> None:
    pipeline, placed = _chain(hand_client, THREE)
    detail = _run(hand_client, pipeline)
    by_id = {e["id"]: e for e in detail["context"]["nodes"].values() if "id" in e}
    first = by_id[placed[0]["id"]]["data"]
    assert first["review"] == REVIEW  # what fits stays the text itself
    assert first["system_prompt"] == {
        "spilled_to_file": "output_system_prompt.md",
        "characters": len(SYSTEM_PROMPT),
    }  # the system keeps the long one as a file: the user does not see it
    expected = {name: _sum(text) for name, text in THREE.items()}
    assert _data(detail, "Digest B") == expected  # the Trigger of B received the full texts
    assert (
        _data(detail, "Digest C") == expected
    )  # B handed them on, they spilled again and resolved again
    assert by_id[placed[2]["id"]]["data"]["review"] == REVIEW


def test_a_text_of_a_hundred_thousand_characters_passes_end_to_end(
    hand_client: TestClient,
) -> None:
    text = ("0123456789 ä€\n" * 10_000)[:100_000]
    pipeline, _ = _chain(hand_client, {"big": text})
    detail = _run(hand_client, pipeline)
    assert len(text) == 100_000
    assert _data(detail, "Digest B") == {"big": _sum(text)}
    assert _data(detail, "Digest C") == {"big": _sum(text)}


def test_a_text_of_a_hundred_thousand_and_one_characters_is_refused_with_the_limit(
    hand_client: TestClient,
) -> None:
    pipeline, _ = _chain(hand_client, {"big": "x" * 100_000}, hand_on={"big": "${input.big}!"})
    detail = _run(hand_client, pipeline, "failed")
    assert (
        str(detail["note"]).split(": ", 1)[1]
        == "output 'big': 'big' is longer than 100000 characters "
        "(the content length, Settings > Personal > Execution, Content length)"
    ), detail["note"]
    assert (
        "Digest B" not in detail["context"]["nodes"]
    )  # B did not start with a text that is refused


def test_an_edit_fields_node_a_condition_and_an_agent_prompt_read_a_long_answer_as_text(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    long_text = ("An answer of an agent ä€ \n" * 1_000)[:24_000] + "the needle"
    action = post(api, "/api/actions", name="Review")
    trigger, output = kind_of(api, action, "trigger"), kind_of(api, action, "output")
    for edge in api.get(graph_url(action)).json()["edges"]:
        api.delete(f"{graph_url(action)}/edges/{edge['id']}")
    agent_id = make_agent(api)["id"]
    ask = node(
        api,
        action,
        "agent",
        name="Ask",
        config={
            "agent_id": agent_id,
            "inputs": "ticket = T-1",
            "answer_format": [{"name": "report", "type": "text", "required": True}],
        },
    )
    use = node(api, action, "set", name="Use", config={"fields": "copy = ${(Ask).data.report}"})
    decide = node(
        api,
        action,
        "if",
        name="Decide",
        config=if_config("${(Ask).data.report}", "ends with", "the needle"),
    )
    second = node(
        api,
        action,
        "agent",
        name="Second",
        config={"agent_id": agent_id, "inputs": "ticket = ${(Ask).data.report}"},
    )
    connect(api, action, trigger, "out", ask, "in")
    connect(api, action, ask, "pass", use, "in")
    connect(api, action, use, "pass", decide, "in")
    connect(api, action, decide, "pass", second, "in")
    connect(api, action, second, "pass", output, "pass")
    pipeline = build_pipeline(api, stages=1)
    link(api, pipeline, pipeline["stages"][0][1], action)
    llm.script = [
        (200, tool_answer(("c1", "report_result", {"report": long_text}))),
        (200, completion("done")),
    ]
    found = run(api, pipeline)
    nodes = found["context"]["nodes"]
    assert nodes["Ask"]["data"]["report"] == {
        "spilled_to_file": "answer_report.md",
        "characters": len(long_text),
    }  # the answer is a file of the node, as ADR-142 says
    assert found["context"]["vars"]["copy"] == long_text  # Edit Fields
    assert nodes["Decide"]["port"] == "pass"  # the condition read the text
    prompt = json.dumps(llm.completions()[-1]["json"]["messages"], ensure_ascii=False)
    assert (
        json.dumps(long_text, ensure_ascii=False)[1:-1] in prompt
    )  # the prompt of the second agent


def test_a_reference_to_a_long_text_whose_file_was_not_loaded_fails_and_never_passes_the_marker_on() -> (
    None
):
    context = RunContext.initial({"title": "t"})
    context.nodes["Action"] = {
        "id": "n1",
        "name": "Action",
        "data": {"text": {"spilled_to_file": "output_text.md", "characters": 20_000}},
    }
    index = NodeIndex.of_graphs(
        [{"name": "Review", "nodes": [{"id": "n1", "name": "Action", "kind": "code"}]}]
    )
    view = RunView(context, index)
    with pytest.raises(
        ContextError,
        match=r"the text of node \"Action\" \(20000 characters, too long to keep in the data of the run\) is kept in the file "
        r"output_text.md of the run, which could not be read here",
    ):
        view.render("${node.Action.data.text}")
