"""A pipeline that branches on the error kind of a failed node (ADR-112): the reference in an If node, the context, the step and the API.

The owner's wish (card #188): not an output "result missing" on every node, but one On Fail output and a keyword that an If or a Switch compares."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.agent_support import FakeLlm, completion, make_agent, make_provider
from tests.helpers import build_pipeline, connect, graph_url, kind_of, link, node, post
from tests.test_agent_tools_run import api, llm, tool_answer
from tests.test_answer_format_run import FORMAT
from tests.test_handover_tool import run

__all__ = ["api", "llm"]  # the fixtures of the agent tool tests, used by name


def branching_flow(client: TestClient, kind: str, *, on_limit: str | None = None) -> dict[str, Any]:
    """trigger -> agent "Ask" (answer format) -> On Fail -> If "Why" (``${(Ask).error_kind}`` is ``kind``) -> Set "Route" -> Output; the else way sets another route."""
    agent = make_agent(client)
    action = post(client, "/api/actions", name="Review")
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    config: dict[str, Any] = {
        "agent_id": agent["id"],
        "inputs": "ticket = T-1",
        "answer_format": FORMAT,
    }
    if on_limit:
        config["on_limit"] = on_limit
    ask = node(client, action, "agent", name="Ask", config=config)
    why = node(
        client,
        action,
        "if",
        name="Why",
        config={"left_1": "${(Ask).error_kind}", "operator_1": "equals", "right_1": kind},
    )
    matched = node(client, action, "set", name="Matched", config={"fields": "route = matched"})
    other = node(client, action, "set", name="Other", config={"fields": "route = other"})
    connect(client, action, trigger, "out", ask, "in")
    connect(client, action, ask, "pass", output, "pass")
    connect(client, action, ask, "fail", why, "in")  # switches On Fail on, as the editor does
    connect(client, action, why, "yes", matched, "in")
    connect(client, action, why, "no", other, "in")
    connect(client, action, matched, "pass", output, "pass")
    connect(client, action, other, "pass", output, "pass")
    pipeline = build_pipeline(client, stages=1)
    link(client, pipeline, pipeline["stages"][0][1], action)
    return pipeline


def test_an_if_on_the_error_kind_takes_the_way_of_an_answer_that_does_not_fit(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    pipeline = branching_flow(api, "result_invalid")
    llm.script = [
        (200, tool_answer(("c1", "report_result", {"passed": "yes"}))),
        (200, tool_answer(("c2", "report_result", {"passed": "no"}))),
    ]
    found = run(api, pipeline)
    entry = found["context"]["nodes"]["Ask"]
    assert (entry["outcome"], entry["error_kind"]) == ("fail", "result_invalid")
    assert found["context"]["nodes"]["Why"]["port"] == "yes", "the If read the keyword as text"
    assert found["context"]["vars"] == {"route": "matched"}
    assert found["step"]["error_kind"] == "result_invalid", "the step names it as well"
    assert found["read"]["error_kind"] == "result_invalid", "and so does the step read alone"


def test_the_same_if_takes_the_other_way_for_another_kind_of_failure(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    pipeline = branching_flow(
        api, "result_missing"
    )  # the answer below does not fit: result_invalid
    llm.script = [
        (200, tool_answer(("c1", "report_result", {"passed": "yes"}))),
        (200, tool_answer(("c2", "report_result", {"passed": "no"}))),
    ]
    found = run(api, pipeline)
    assert found["context"]["nodes"]["Ask"]["error_kind"] == "result_invalid"
    assert found["context"]["nodes"]["Why"]["port"] == "no"
    assert found["context"]["vars"] == {"route": "other"}


def test_an_agent_that_answers_in_text_although_a_format_is_set_is_result_missing(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    pipeline = branching_flow(api, "result_missing")
    llm.script = [(200, completion("Looks fine to me.")), (200, completion("Really, fine."))]
    found = run(api, pipeline)
    assert found["context"]["nodes"]["Ask"]["error_kind"] == "result_missing"
    assert found["context"]["vars"] == {"route": "matched"}


def test_a_passing_node_has_no_keyword_in_its_entry_or_its_step(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    pipeline = branching_flow(api, "result_missing")
    good = {"passed": True, "verdict": "ship", "reasons": ["clear"]}
    llm.script = [(200, tool_answer(("c1", "report_result", good)))]
    task = api.post("/api/tasks", json={"title": "T", "status": "backlog"}).json()
    api.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]})
    from tests.helpers import wait_for_run

    done = wait_for_run(api, task, "done", timeout=30)
    detail = api.get(f"/api/tasks/{task['id']}/executions/{done['execution_id']}").json()
    assert detail["context"]["nodes"]["Ask"]["error_kind"] == ""
    assert {s["error_kind"] for s in done["node_results"]} == {""}
