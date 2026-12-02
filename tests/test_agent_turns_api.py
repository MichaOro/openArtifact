"""The rounds of an agent node through the API (card #430): the step read alone has its ``detail.turns`` back although the rounds live in
their own table, and ``agent-turns`` gives them by node, also above a round."""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.agent_support import FakeLlm, completion, make_agent, make_provider
from tests.test_agent_node import _ask, _flow, _run, _step, api, llm

__all__ = ["api", "llm"]


def test_a_finished_step_has_its_rounds_back_and_the_route_gives_them_by_node(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    agent = make_agent(api)
    llm.script = [(200, completion("The answer."))]
    run = _run(api, _flow(api, agent))
    step = _step(api, run)
    detail = step["detail"]
    assert "turns_visit" in detail, "the rounds are kept once, in their own table"
    (turn,) = detail["turns"]
    assert turn["text"] == "The answer." and turn["turn"] == 1
    assert turn["prompts"]["user"] == "Analyse: Login is broken\nContext: none"

    task = run["task"]
    url = f"/api/tasks/{task['id']}/executions/{run['execution_id']}/agent-turns"
    got = api.get(url, params={"node_id": _ask(run)["node_id"]})
    assert got.status_code == 200, got.text
    assert got.json()["visit"] == detail["turns_visit"]
    assert [t["text"] for t in got.json()["turns"]] == ["The answer."]
    above = api.get(url, params={"node_id": _ask(run)["node_id"], "after": 1}).json()
    assert above["turns"] == [], "only the rounds above `after`"
    nothing = api.get(url, params={"node_id": "no-such-node"}).json()
    assert nothing == {"visit": 0, "turns": []}
    assert api.get(url).status_code == 422, "the node is named"
