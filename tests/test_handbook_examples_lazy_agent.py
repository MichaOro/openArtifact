"""The chapter ``docs/handbook/lazy-agent.md`` (card #244, epic #240): its front matter follows the contract, and the scenario it teaches is built
through the application and run with a fake model (a small OpenAI-compatible server that answers from a script).

The settings of the nodes are read from the blocks of the page (``text setting=NAME.key``) and the outputs the page states are the blocks
``expected=NAME``, so a change of the page that the product does not follow fails here. The scenario: a Repeat node ``Rounds`` runs the agent
``Summarise`` (with a GitHub tool node), an If ``Input arrived`` stops at once when the agent says the card is missing, an If ``Worked`` sends
a run with too few iterations back to the Repeat node, and the limit of the Repeat node ends with a comment on the card."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.agents import tools
from tests.agent_support import FakeLlm, completion, make_agent, make_provider, put_secret
from tests.handbook_examples import Block, check_page, parse_blocks, split_front_matter
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    if_config,
    link,
    node,
    post,
    wait_for_run,
)
from tests.mcp_support import TOKEN as MCP_TOKEN
from tests.mcp_support import mcp_server
from tests.test_agent_tools_run import tool_answer
from tests.test_for_each import _empty, api, llm

__all__ = ["api", "llm"]  # the fixtures of the For Each tests, used by name

PAGE = Path(__file__).parent.parent / "docs" / "handbook" / "lazy-agent.md"
BLOCKS: list[Block] = parse_blocks(split_front_matter(PAGE.read_text(encoding="utf-8"))[1])


def setting(name: str, key: str) -> str:
    """The text of the block ``text setting=NAME.key`` of the page."""
    (block,) = [b for b in BLOCKS if b.attrs.get("setting") == f"{name}.{key}"]
    return block.text.strip("\n")


def expected(name: str) -> str:
    """The text of the block ``expected=NAME`` of the page."""
    (block,) = [b for b in BLOCKS if b.attrs.get("expected") == name]
    return block.text.strip("\n")


def expected_json(name: str) -> Any:
    return json.loads(expected(name))


# ── the page ─────────────────────────────────────────────────────────


def test_the_front_matter_follows_the_contract_of_the_handbook() -> None:
    meta = check_page(PAGE)
    assert (meta["id"], meta["order"], meta["since"]) == ("lazy-agent", 60, "0.1.0")
    assert meta["tags"] == ["agents", "loops", "guards"]


# ── the scenario, built through the application ──────────────────────


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """The test MCP server that stands in for GitHub's (the GitHub node asks the address that this module holds)."""
    with mcp_server() as url:
        monkeypatch.setattr(tools, "GITHUB_MCP_URL", url)
        yield url


class Scenario:
    """Trigger -> Repeat ``Rounds`` -(round)-> Agent ``Summarise`` (tool ``GitHub``) -> If ``Input arrived`` (pass: comment, Output On Fail)
    -(not pass)-> If ``Worked`` (pass: Output On Pass; not pass: back to ``Rounds``); ``Rounds`` -(limit)-> comment -> Output On Fail."""

    def __init__(
        self,
        client: TestClient,
        llm: FakeLlm,
        *,
        rounds: int = 3,
        agent: dict[str, Any] | None = None,
        left: str | None = None,
        right: str | None = None,
        limit: bool = True,
        fail_to_next: bool = False,
        tool_names: str = "get_issue",
        inputs: str | None = None,
    ) -> None:
        self.client, self.llm = client, llm
        make_provider(client, llm)
        put_secret(client, "GITHUB_TOKEN", MCP_TOKEN)
        summarise = make_agent(
            client,
            "Summarise",
            user_prompt=setting("prompt", "user_prompt"),
            inputs=[{"name": "card", "required": True}],
        )
        action, trigger, output = _empty(client, "Lazy agent")
        self.action = action
        self.rounds = node(client, action, "repeat", name="Rounds", config={"max_rounds": rounds})
        self.agent = node(
            client,
            action,
            "agent",
            name="Summarise",
            config={
                "agent_id": summarise["id"],
                "inputs": setting("agent", "inputs") if inputs is None else inputs,
                **(agent or {}),
            },
        )
        self.tool = node(
            client,
            action,
            "github_tool",
            name="GitHub",
            config={"secret": "GITHUB_TOKEN", "tools_mode": "selected", "tool_names": tool_names},
            x=100,
            y=300,
        )
        self.arrived = node(
            client,
            action,
            "if",
            name="Input arrived",
            config=if_config(
                setting("arrived", "left"), "starts with", setting("arrived", "right")
            ),
        )
        self.worked = node(
            client,
            action,
            "if",
            name="Worked",
            config=if_config(
                left or setting("worked", "left"),
                ">=",
                right or setting("worked", "right"),
                "number",
            ),
        )
        self.missing = node(
            client,
            action,
            "artifact",
            name="Say missing",
            config={"operation": "Add comment", "text": setting("missing", "text")},
        )
        self.gave_up = node(
            client,
            action,
            "artifact",
            name="Say gave up",
            config={"operation": "Add comment", "text": setting("limit", "text")},
        )
        connect(client, action, self.tool, "tool", self.agent, "tools")
        connect(client, action, trigger, "out", self.rounds, "in")
        connect(client, action, self.rounds, "round", self.agent, "in")
        connect(client, action, self.agent, "pass", self.arrived, "in")
        connect(client, action, self.arrived, "pass", self.missing, "in")
        connect(client, action, self.missing, "pass", output, "fail")
        connect(client, action, self.arrived, "not_pass", self.worked, "in")
        connect(client, action, self.worked, "pass", output, "pass")
        connect(client, action, self.worked, "not_pass", self.rounds, "next")
        if fail_to_next:  # switches the error output of the If on, as the editor does
            connect(client, action, self.worked, "fail", self.rounds, "next")
        if limit:
            connect(client, action, self.rounds, "limit", self.gave_up, "in")
            connect(client, action, self.gave_up, "pass", output, "fail")
        self.pipeline = build_pipeline(client, stages=1)
        link(client, self.pipeline, self.pipeline["stages"][0][1], action)

    def run(self, status: str) -> tuple[dict[str, Any], dict[str, Any]]:
        """Run the pipeline on the card of the page (``#1 Release plan``, body ``Check issues 1 and 2.``) and wait for ``status``."""
        task = post(
            self.client,
            "/api/tasks",
            title="Release plan",
            body="Check issues 1 and 2.",
            status="backlog",
        )
        assert task["number"] == 1, "the page says the card is #1"
        post(self.client, f"/api/tasks/{task['id']}/run", pipeline_id=self.pipeline["id"])
        return task, wait_for_run(self.client, task, status, timeout=30)

    def steps(self, run: dict[str, Any], which: dict[str, Any]) -> list[dict[str, Any]]:
        return [s for s in run["node_results"] if s["node_id"] == which["id"]]

    def comments(self, task: dict[str, Any]) -> list[str]:
        return [c["body"] for c in self.client.get(f"/api/tasks/{task['id']}/comments").json()]


def lazy(text: str = "No findings") -> tuple[Any, ...]:
    """A round of the fake model that answers at once, with no tool call: one iteration."""
    return (200, completion(text))


def works(*issues: int) -> list[tuple[Any, ...]]:
    """A round in which the fake model reads each issue in a turn of its own and answers: ``len(issues) + 1`` iterations."""
    turns = [(200, tool_answer((f"c{n}", "get_issue", {"number": n}))) for n in issues]
    return [*turns, (200, completion("Two issues, both small"))]


def data_of(step: dict[str, Any], like: dict[str, Any]) -> dict[str, Any]:
    """The keys of the step's data that the page shows (``like``), with the id of a tool node left out of its entries."""
    data = {key: step["data"].get(key) for key in like}
    if "tools" in data:
        data["tools"] = [{k: v for k, v in t.items() if k != "node"} for t in data["tools"]]
    return data


def test_a_lazy_round_is_caught_by_the_if_and_repeated_and_a_round_with_work_passes(
    api: TestClient, llm: FakeLlm, github: str
) -> None:
    scenario = Scenario(api, llm)
    llm.script = [lazy(), *works(1, 2)]
    task, run = scenario.run("done")

    agent_steps = scenario.steps(run, scenario.agent)
    assert [s["round"] for s in agent_steps] == [1, 2]
    first, second = (s for s in agent_steps)
    assert data_of(first, expected_json("round1-agent")) == expected_json("round1-agent")
    assert "tools" not in first["data"], "no tool call, no field: the page says so"
    assert data_of(second, expected_json("round2-agent")) == expected_json("round2-agent")
    assert second["data"]["attempts"] == 3

    checks = scenario.steps(run, scenario.worked)
    assert [(s["port"], s["round"]) for s in checks] == [("not_pass", 1), ("pass", 2)]
    assert checks[0]["data"] == expected_json("round1-worked")
    assert checks[1]["data"] == expected_json("round2-worked")
    arrived = scenario.steps(run, scenario.arrived)
    assert [s["port"] for s in arrived] == ["not_pass", "not_pass"]

    assert [(s["port"], s["round"]) for s in scenario.steps(run, scenario.rounds)] == [
        ("round", 1),
        ("round", 2),
    ]
    assert scenario.comments(task) == [], "a run that passes leaves no comment"
    assert len(llm.completions()) == 4


def test_a_run_with_enough_work_goes_through_without_a_repeat(
    api: TestClient, llm: FakeLlm, github: str
) -> None:
    scenario = Scenario(api, llm)
    llm.script = works(1, 2)
    task, run = scenario.run("done")
    assert len(scenario.steps(run, scenario.agent)) == 1
    (check,) = scenario.steps(run, scenario.worked)
    assert (check["port"], check["data"]["condition"]) == ("pass", True)
    assert [s["port"] for s in scenario.steps(run, scenario.rounds)] == ["round"]
    assert scenario.comments(task) == []


def test_the_prompt_the_model_receives_holds_the_card_between_the_markers(
    api: TestClient, llm: FakeLlm, github: str
) -> None:
    scenario = Scenario(api, llm)
    llm.script = [lazy(), *works(1, 2)]
    scenario.run("done")
    sent = [h["json"]["messages"] for h in llm.completions()]
    assert sent[0] == [{"role": "user", "content": expected("prompt-sent")}]
    assert sent[3][0] == {"role": "user", "content": expected("prompt-sent")}, "round 2 too"
    text = sent[0][0]["content"]
    assert (
        text.index("--- CARD START ---")
        < text.index("Check issues 1 and 2.")
        < text.index("--- CARD END ---")
    )


def test_the_limit_of_the_repeat_node_ends_with_the_comment_of_the_page(
    api: TestClient, llm: FakeLlm, github: str
) -> None:
    scenario = Scenario(api, llm)
    llm.script = [lazy(), lazy(), lazy()]
    task, run = scenario.run("failed")
    assert len(scenario.steps(run, scenario.agent)) == 3
    assert [s["data"]["iterations"] for s in scenario.steps(run, scenario.agent)] == [1, 1, 1]
    assert [s["port"] for s in scenario.steps(run, scenario.worked)] == ["not_pass"] * 3
    last = scenario.steps(run, scenario.rounds)[-1]
    assert (last["outcome"], last["port"]) == ("pass", "limit")
    assert last["reason"] == expected("limit-reason")
    assert scenario.comments(task) == [expected("limit-comment")]


def test_an_agent_that_says_the_card_is_missing_stops_the_run_at_once(
    api: TestClient, llm: FakeLlm, github: str
) -> None:
    scenario = Scenario(api, llm)
    llm.script = [lazy("CARD MISSING: there was no text between the markers")]
    task, run = scenario.run("failed")
    assert len(scenario.steps(run, scenario.agent)) == 1, "a repeat would give the same answer"
    assert [s["port"] for s in scenario.steps(run, scenario.arrived)] == ["pass"]
    assert scenario.steps(run, scenario.worked) == []
    assert scenario.comments(task) == [
        "The agent did not get the card. Its answer: CARD MISSING: there was no text between the markers"
    ]


def test_a_repeat_node_without_a_connection_at_limit_fails_with_its_own_message(
    api: TestClient, llm: FakeLlm, github: str
) -> None:
    scenario = Scenario(api, llm, limit=False)
    llm.script = [lazy(), lazy(), lazy()]
    task, run = scenario.run("failed")
    last = scenario.steps(run, scenario.rounds)[-1]
    assert (last["outcome"], last["port"]) == ("fail", "fail")
    assert last["reason"] == expected("err-no-limit")
    assert scenario.comments(task) == []


# ── the checks on tool calls ─────────────────────────────────────────


def test_the_calls_of_the_first_tool_are_read_with_the_list_syntax_and_compared_as_numbers(
    api: TestClient, llm: FakeLlm, github: str
) -> None:
    scenario = Scenario(api, llm, left=setting("worked-calls", "left"), right="2")
    llm.script = works(1, 2)
    _, run = scenario.run("done")
    (check,) = scenario.steps(run, scenario.worked)
    assert [
        (c["left"], c["operator"], c["right"], c["result"]) for c in check["data"]["conditions"]
    ] == [("2", ">=", "2", True)]
    (agent,) = scenario.steps(run, scenario.agent)
    assert agent["data"]["tools"][0]["calls"] == 2 and agent["data"]["iterations"] == 3


def test_one_tool_call_is_two_iterations_as_the_page_says(
    api: TestClient, llm: FakeLlm, github: str
) -> None:
    scenario = Scenario(api, llm, right="2")
    llm.script = works(1)
    _, run = scenario.run("done")
    (agent,) = scenario.steps(run, scenario.agent)
    assert agent["data"]["iterations"] == 2 and agent["data"]["tools"][0]["calls"] == 1


def test_the_calls_check_cannot_read_a_run_without_a_tool_call_and_the_error_ends_the_run(
    api: TestClient, llm: FakeLlm, github: str
) -> None:
    scenario = Scenario(api, llm, left=setting("worked-calls", "left"), right="2")
    llm.script = [lazy(), *works(1, 2)]
    _, run = scenario.run("failed")
    (check,) = scenario.steps(run, scenario.worked)
    assert (check["outcome"], check["port"]) == ("fail", "fail")
    assert check["reason"] == expected("err-no-tools")
    assert len(scenario.steps(run, scenario.agent)) == 1


def test_with_the_error_output_led_to_the_next_round_a_run_that_cannot_be_read_counts_as_lazy(
    api: TestClient, llm: FakeLlm, github: str
) -> None:
    scenario = Scenario(
        api, llm, left=setting("worked-calls", "left"), right="2", fail_to_next=True
    )
    llm.script = [lazy(), *works(1, 2)]
    _, run = scenario.run("done")
    assert [(s["port"], s["round"]) for s in scenario.steps(run, scenario.worked)] == [
        ("fail", 1),
        ("pass", 2),
    ]
    assert len(scenario.steps(run, scenario.agent)) == 2


# ── the evidence field ───────────────────────────────────────────────

EVIDENCE_FORMAT = [
    {"name": "summary", "type": "text", "required": True, "description": "The summary"},
    {"name": "checked", "type": "list", "required": True, "description": "Every issue you read"},
]


def test_a_report_with_an_empty_list_of_what_was_checked_is_repeated(
    api: TestClient, llm: FakeLlm, github: str
) -> None:
    scenario = Scenario(
        api,
        llm,
        agent={"answer_format": EVIDENCE_FORMAT},
        left=setting("evidence", "left"),
        right="1",
    )
    llm.script = [
        (200, tool_answer(("r1", "report_result", {"summary": "No findings", "checked": []}))),
        (200, tool_answer(("c1", "get_issue", {"number": 1}))),
        (
            200,
            tool_answer(
                ("r2", "report_result", {"summary": "One issue", "checked": ["#1 Login is broken"]})
            ),
        ),
    ]
    _, run = scenario.run("done")
    checks = scenario.steps(run, scenario.worked)
    assert [s["port"] for s in checks] == ["not_pass", "pass"]
    assert checks[0]["data"] == expected_json("evidence-empty")
    assert checks[1]["data"]["conditions"][0]["left"] == "1"


# ── what the page says about the limits, the notes and the warnings of the editor ──


def test_a_limit_that_is_reached_passes_with_the_note_the_page_shows(
    api: TestClient, llm: FakeLlm, github: str
) -> None:
    """The limit of iterations stands for the time limit, which makes the same note with its own words (``agents/loop.py``, ``Budget.reason``,
    tested without the clock in ``tests/test_agent_loop.py``): a test that waits for a real time limit would depend on the speed of the machine."""
    scenario = Scenario(api, llm, rounds=1, agent={"max_iterations": 2}, right="5")
    llm.script = [
        (200, tool_answer(("c1", "get_issue", {"number": 1}))),
        (200, tool_answer(("c2", "get_issue", {"number": 2}))),
        lazy("Partial answer"),
    ]
    _, run = scenario.run("failed")
    (agent,) = scenario.steps(run, scenario.agent)
    assert agent["outcome"] == "pass" and agent["output"] == "Partial answer"
    assert agent["reason"] == expected("limit-note")
    assert agent["data"]["iterations"] == 3, "the answer after the limit is an iteration too"
    assert "tools" not in llm.completions()[2]["json"], "the last request offers no tools"


def test_on_limit_fail_makes_a_reached_limit_a_failure_of_the_step(
    api: TestClient, llm: FakeLlm, github: str
) -> None:
    scenario = Scenario(api, llm, rounds=1, agent={"max_iterations": 2, "on_limit": "fail"})
    llm.script = [
        (200, tool_answer(("c1", "get_issue", {"number": 1}))),
        (200, tool_answer(("c2", "get_issue", {"number": 2}))),
    ]
    _, run = scenario.run("failed")
    (agent,) = scenario.steps(run, scenario.agent)
    assert (agent["outcome"], agent["reason"]) == ("fail", "The limit of 2 iterations was reached")


def test_a_tool_that_changes_something_is_held_back_while_allow_writes_is_off(
    api: TestClient, llm: FakeLlm, github: str
) -> None:
    scenario = Scenario(api, llm, rounds=1, tool_names="get_issue\ncreate_issue")
    llm.script = [lazy()]
    _, run = scenario.run("failed")
    (agent,) = scenario.steps(run, scenario.agent)
    assert agent["reason"] == expected("err-allow-writes")
    offered = [t["function"]["name"] for t in llm.completions()[0]["json"]["tools"]]
    assert offered == ["get_issue"]


def test_the_node_warns_about_an_input_that_is_not_mapped_or_not_used(
    api: TestClient, llm: FakeLlm, github: str
) -> None:
    scenario = Scenario(api, llm, inputs="")
    url = f"{graph_url(scenario.action)}/nodes/{scenario.agent['id']}"

    def warnings(**config: Any) -> list[str]:
        response = api.patch(url, json={"config": config})
        assert response.status_code == 200, response.text
        return response.json()["warnings"]  # type: ignore[no-any-return]

    assert warnings(inputs="") == [expected("warn-unmapped")]
    assert warnings(inputs=setting("agent", "inputs")) == []
    assert warnings(user_prompt="Summarise the card.") == [expected("warn-unused")]
