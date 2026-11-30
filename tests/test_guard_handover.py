"""The guard's consequence *Ask the user* (key ``handover``, ADR-110, card #187) and the rule that a question is never answered by a tool.

The owner's decisions of 2026-11-28 (card #187), which these tests keep:

* the guard pauses the run and writes a yes/no question onto the card, worded from what made it fire; it runs no action and asks nothing else;
* an approval starts a NEW run that goes on with the NEXT node after the last COMPLETED one (a node of an action, or the next action or stage); a node
  that was still running when the guard fired has no result and runs again; a rejection stores the answer and starts nothing;
* the guard stays a watcher: when it asks again is decided by its own settings, there is no counter of its own;
* "Ein MCP kann dies nicht": a question is answered by the person, a user's API call or an HTTP Request *node*, not by a tool of an agent (MCP or HTTP).
"""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.agents.board_tool_names import BOARD_TOOLS
from openartifact.agents.local_tools import build_http_tool
from openartifact.agents.mcp_client import open_mcp
from openartifact.agents.tools import ToolContext
from openartifact.app import _create_app
from openartifact.comments.origin import (
    TOOL_ORIGIN_HEADER,
    TOOL_ORIGIN_VALUE,
    made_by_tool,
    mark_tool_origin,
)
from openartifact.config import Settings
from openartifact.engine.context import NodeIndex, RunContext, RunView
from openartifact.engine.executors import Limits
from openartifact.engine.http_runner import run_http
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
    wait_until,
)
from tests.mcp_support import ORIGIN_HEADERS, mcp_server
from tests.mcp_support import TOKEN as MCP_TOKEN
from tests.test_execution_nodes import _definition as node_definition
from tests.test_guards import (
    _activity,
    _at_least,
    _attach_to,
    _definition,
    _group,
    _published,
)
from tests.test_http_runner import _Handler, server
from tests.test_integration import HEADERS, TOKEN

__all__ = ["server"]  # the fixture, used by name

GUARD_NAME = "Max rounds"


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    """The application with a short minimum interval, so an interval guard fires within seconds."""
    settings = migrated_settings.model_copy(
        update={
            "guard_min_interval_seconds": 0.2,
            "api_token": TOKEN,
            "secret_key": "k" * 40,
        }
    )
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


# ── the world of the tests ───────────────────────────────────────────


def _two_step_action(api: Any, name: str = "Review") -> dict[str, Any]:
    """trigger -> Fetch (reads the comments) -> Note (writes a comment that refers to Fetch's result) -> Output."""
    definition = post(api, "/api/actions", name=name)
    trigger, output = kind_of(api, definition, "trigger"), kind_of(api, definition, "output")
    for edge in api.get(graph_url(definition)).json()["edges"]:
        api.delete(f"{graph_url(definition)}/edges/{edge['id']}")
    fetch = node(
        api, definition, "artifact", name="Fetch", config={"operation": "Get comments", "limit": 5}
    )
    note = node(
        api,
        definition,
        "artifact",
        name="Note",
        config={"operation": "Add comment", "text": "Note ran: ${node.Fetch.output}"},
    )
    connect(api, definition, trigger, "out", fetch, "in")
    connect(api, definition, fetch, "pass", note, "in")
    connect(api, definition, note, "pass", output, "pass")
    definition["fetch"] = fetch
    return definition


def _pipeline(api: Any) -> dict[str, Any]:
    """Two stages: the review action, then a second stage that writes a comment (what goes on after the action that was stopped)."""
    pipeline = build_pipeline(api, stages=2, name="Review pipeline")
    action = _two_step_action(api)
    link(api, pipeline, pipeline["stages"][0][1], action)
    link(
        api,
        pipeline,
        pipeline["stages"][1][1],
        node_definition(api, "artifact", operation="Add comment", text="Stage two ran"),
    )
    pipeline["review"] = action
    return pipeline


def _handover_guard(api: Any, **extra: Any) -> dict[str, Any]:
    """A published guard: fires when its scope passes, and asks the user."""
    return _published(
        api,
        **_definition(
            name=GUARD_NAME,
            trigger={"type": "event", "events": ["pass"]},
            when=_group(_at_least("runs", 1)),
            consequence="handover",
            **extra,
        ),
    )


def attach_guard(
    api: Any, guard: dict[str, Any], pipeline: dict[str, Any], scope_type: str, scope_id: str | None
) -> dict[str, Any]:
    """Put a guard on a scope of a pipeline (the browser tests use it too)."""
    return post(
        api,
        "/api/guard-attachments",
        guard_id=guard["id"],
        pipeline_id=pipeline["id"],
        scope_type=scope_type,
        scope_id=scope_id,
    )


def _start(api: TestClient, task: dict[str, Any], pipeline: dict[str, Any], **body: Any) -> Any:
    return api.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"], **body})


def _comments(api: TestClient, task: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = api.get(f"/api/tasks/{task['id']}/comments").json()
    return found


def _bodies(api: TestClient, task: dict[str, Any]) -> list[str]:
    return [c["body"] for c in _comments(api, task) if c["kind"] == "comment"]


def _questions(api: TestClient, task: dict[str, Any]) -> list[dict[str, Any]]:
    return [c for c in _comments(api, task) if c["kind"] == "question"]


def _executions(api: TestClient, task: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = api.get(f"/api/tasks/{task['id']}/executions").json()["items"]
    return found


def _step_names(api: TestClient, task: dict[str, Any], execution: dict[str, Any]) -> list[str]:
    detail = api.get(f"/api/tasks/{task['id']}/executions/{execution['id']}").json()
    return [s["node_name"] for s in detail["steps"]]


def _answer(api: TestClient, task: dict[str, Any], question: dict[str, Any], **body: Any) -> Any:
    return api.post(f"/api/tasks/{task['id']}/questions/{question['id']}/answer", json=body)


def _stopped_after_the_review_action(
    api: TestClient,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """A card whose run was stopped by a guard on the first stage's action once that action had passed: (card, pipeline, question)."""
    pipeline = _pipeline(api)
    attach_guard(api, _handover_guard(api), pipeline, "action", pipeline["stages"][0][1]["id"])
    task = make_task(api, "Release")
    assert _start(api, task, pipeline).status_code == 201
    wait_for_run(api, task, "stopped")
    (question,) = _questions(api, task)
    return task, pipeline, question


# ── the consequence is built ─────────────────────────────────────────


def test_the_consequence_is_available_in_the_catalog_and_a_guard_can_use_it(
    api: TestClient,
) -> None:
    guard = next(s for s in api.get("/api/rules/schemas").json() if s["purpose"] == "guard")
    consequences = {c["key"]: c for c in guard["consequences"]}
    assert consequences["handover"]["available"] is True
    assert consequences["handover"]["label"] == "Ask the user"
    assert consequences["notify"]["available"] is False  # still waits for card #93
    made = api.post("/api/guards", json=_definition(consequence="handover"))
    assert made.status_code == 201, made.text


# ── the question and what an answer does ─────────────────────────────


def test_a_guard_asks_once_the_action_has_passed_and_an_approval_goes_on_with_the_next_stage(
    api: TestClient,
) -> None:
    task, _, question = _stopped_after_the_review_action(api)
    run = _executions(api, task)[0]
    assert run["status"] == "stopped"
    assert run["note"].startswith(f"Stopped by guard {GUARD_NAME} fired at Review")
    assert run["note"].endswith("waiting for your answer")
    # a yes/no question that says who asked, why and what it asks, from the facts that made the guard fire
    assert (question["author"], question["author_kind"], question["approval"]) == (
        GUARD_NAME,
        "run",
        True,
    )
    assert question["body"].startswith(f'Guard "{GUARD_NAME}" stopped the run at Review')
    assert "round 1" in question["body"] and question["body"].endswith("Go on?")
    assert _bodies(api, task).count("Stage two ran") == 0
    assert (
        sum("Note ran" in b for b in _bodies(api, task)) == 1
    )  # the action had passed: Note ran in the first run

    answered = _answer(api, task, question, decision="approve")
    assert answered.status_code == 201, answered.text
    assert answered.json()["comment"]["decision"] == "approved"
    wait_for_run(api, task, "done", lambda r: r["execution_id"] != run["id"])

    bodies = _bodies(api, task)
    assert bodies.count("Stage two ran") == 1  # it went on with the next stage
    assert sum("Note ran" in b for b in bodies) == 1  # what had passed was not run again
    second = _executions(api, task)[0]
    assert second["id"] != run["id"]
    names = _step_names(api, task, second)
    assert "Fetch" not in names and "Note" not in names


def test_a_guard_after_a_node_asks_and_an_approval_goes_on_after_that_node_with_its_result(
    api: TestClient,
) -> None:
    pipeline = _pipeline(api)
    action = pipeline["review"]
    assert (
        _attach_to(api, _handover_guard(api), action, "node", action["fetch"]["id"]).status_code
        == 201
    )
    task = make_task(api, "Release")
    api.post(f"/api/tasks/{task['id']}/comments", json={"body": "seed note"}).raise_for_status()
    assert _start(api, task, pipeline).status_code == 201
    first = wait_for_run(api, task, "stopped")
    (question,) = _questions(api, task)
    assert not any(
        "Note ran" in b for b in _bodies(api, task)
    )  # Fetch completed, Note did not run yet

    assert _answer(api, task, question, decision="approve").status_code == 201
    wait_for_run(api, task, "done", lambda r: r["execution_id"] != first["execution_id"])
    bodies = _bodies(api, task)
    # Note reads ${node.Fetch.output}: it ran, so Fetch's result was carried into the new run
    assert sum("Note ran" in b for b in bodies) == 1
    assert "Stage two ran" in bodies
    names = _step_names(api, task, _executions(api, task)[0])
    assert "Fetch" not in names and "Note" in names


def test_a_no_stores_the_answer_and_starts_nothing(api: TestClient) -> None:
    task, _, question = _stopped_after_the_review_action(api)
    before = _executions(api, task)
    answered = _answer(api, task, question, decision="reject", text="not now")
    assert answered.status_code == 201, answered.text
    body = answered.json()
    assert body["run"] is None
    assert (body["comment"]["decision"], body["comment"]["body"]) == ("rejected", "not now")
    assert _executions(api, task) == before  # nothing started, the run stays ended
    assert _executions(api, task)[0]["status"] == "stopped"
    again = _answer(api, task, question, decision="approve")
    assert again.status_code == 409 and again.json()["code"] == "answered"
    assert "Stage two ran" not in _bodies(api, task)


def test_two_guards_with_the_same_name_each_ask_their_own_question(api: TestClient) -> None:
    """The protection against a second question looked at the guard's NAME, so a guard called alike was taken for the one that had asked; it
    looks at the guard itself (the attachment's id kept in the question's block)."""
    pipeline = _pipeline(api)
    stage_action = pipeline["stages"][0][1]["id"]
    first = attach_guard(api, _handover_guard(api), pipeline, "action", stage_action)
    task = make_task(api, "Release")
    assert _start(api, task, pipeline).status_code == 201
    wait_for_run(api, task, "stopped")
    assert len(_questions(api, task)) == 1
    api.delete(f"/api/guard-attachments/{first['id']}").raise_for_status()
    attach_guard(
        api, _handover_guard(api), pipeline, "action", stage_action
    )  # another guard, the same name
    earlier = _executions(api, task)[0]
    assert _start(api, task, pipeline).status_code == 201
    wait_for_run(api, task, "stopped", lambda r: r["execution_id"] != earlier["id"])
    questions = _questions(api, task)
    assert len(questions) == 2 and all(q["author"] == GUARD_NAME for q in questions)
    assert _activity(api, task)[0]["data"]["detail"] == "asked the user"


def test_a_second_stop_while_the_question_is_open_pauses_without_asking_again(
    api: TestClient,
) -> None:
    task, pipeline, _question = _stopped_after_the_review_action(api)
    first = _executions(api, task)[0]
    assert _start(api, task, pipeline).status_code == 201
    wait_for_run(api, task, "stopped", lambda r: r["execution_id"] != first["id"])
    assert len(_questions(api, task)) == 1
    detail = [e["data"]["detail"] for e in _activity(api, task)]
    assert detail[0] == "a question of this run is still open"  # newest first


def test_a_dry_run_asks_nothing_and_says_it_would_have(api: TestClient) -> None:
    pipeline = _pipeline(api)
    attach_guard(api, _handover_guard(api), pipeline, "action", pipeline["stages"][0][1]["id"])
    task = make_task(api, "Release")
    assert _start(api, task, pipeline, dry_run=True).status_code == 201
    run = wait_for_run(api, task, "stopped")
    assert "dry run: would have asked the user" in run["note"]
    assert _questions(api, task) == []
    assert _activity(api, task)[0]["data"]["detail"] == "would ask the user"


def test_a_guard_where_nothing_follows_asks_nothing_and_lets_the_run_end(api: TestClient) -> None:
    pipeline = _pipeline(api)
    guard = _published(
        api,
        **_definition(
            name=GUARD_NAME,
            trigger={"type": "event", "events": ["leave"]},
            when=_group(_at_least("runs", 1)),
            consequence="handover",
        ),
    )
    attach_guard(api, guard, pipeline, "pipeline", None)
    task = make_task(api, "Release")
    assert _start(api, task, pipeline).status_code == 201
    wait_for_run(api, task, "done")
    assert _questions(api, task) == []
    assert "nothing follows here" in _activity(api, task)[0]["data"]["detail"]


def test_a_node_that_was_still_running_runs_again_and_the_guard_asks_again_by_its_own_rule(
    api: TestClient,
) -> None:
    """The time-based case: the interval guard stops a node that has not completed. The node has no result, so the approval runs it again (the
    owner's rule 'the next node after the last completed one'); the guard, a watcher over the whole run, fires again by its own rule."""
    pipeline = build_pipeline(api, stages=1, name="Sleeper")
    definition = post(api, "/api/actions", name="Prep and sleep")
    trigger, output = kind_of(api, definition, "trigger"), kind_of(api, definition, "output")
    for edge in api.get(graph_url(definition)).json()["edges"]:
        api.delete(f"{graph_url(definition)}/edges/{edge['id']}")
    api.patch(f"{graph_url(definition)}/nodes/{output['id']}", json={"fail_enabled": True})
    prep = node(
        api,
        definition,
        "artifact",
        name="Prep",
        config={"operation": "Add comment", "text": "Prep ran"},
    )
    sleepy = node(
        api, definition, "code", name="Sleepy", config={"language": "sh", "code": "sleep 30"}
    )
    connect(api, definition, trigger, "out", prep, "in")
    connect(api, definition, prep, "pass", sleepy, "in")
    connect(api, definition, sleepy, "pass", output, "pass")
    connect(api, definition, sleepy, "fail", output, "fail")
    link(api, pipeline, pipeline["stages"][0][1], definition)
    guard = _published(
        api,
        **_definition(
            name=GUARD_NAME,
            trigger={"type": "interval", "every_seconds": 1, "for_seconds": 0},
            when=_group(_at_least("idle", 1)),
            consequence="handover",
        ),
    )
    assert _attach_to(api, guard, definition, "node", sleepy["id"]).status_code == 201
    task = make_task(api, "Release")
    assert _start(api, task, pipeline).status_code == 201
    first = wait_for_run(api, task, "stopped", timeout=20)
    (question,) = _questions(api, task)
    assert _bodies(api, task) == ["Prep ran"]

    assert _answer(api, task, question, decision="approve").status_code == 201
    wait_until(lambda: len(_questions(api, task)), lambda n: n == 2, timeout=20)
    assert _bodies(api, task) == ["Prep ran"]  # Prep, which had completed, did not run again
    second = wait_for_run(
        api, task, "stopped", lambda r: r["execution_id"] != first["execution_id"]
    )
    assert (
        second["execution_id"] != first["execution_id"]
    )  # a new run asked again: Sleepy ran again and the guard fired again


# ── a question is not answered by a tool ─────────────────────────────


def test_an_agent_has_no_tool_to_answer_a_question(api: TestClient) -> None:
    from tests.test_integration import _mcp

    assert "answer_question" not in BOARD_TOOLS
    assert "list_open_questions" in BOARD_TOOLS  # reading them stays
    _mcp(
        api,
        "initialize",
        {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "t", "version": "1"},
        },
    )
    names = {t["name"] for t in _mcp(api, "tools/list")["result"]["tools"]}
    assert "answer_question" not in names and "list_open_questions" in names


def test_a_request_with_the_marker_of_an_agent_tool_cannot_answer_and_a_plain_one_can(
    api: TestClient,
) -> None:
    task, _, question = _stopped_after_the_review_action(api)
    marked = api.post(
        f"/api/tasks/{task['id']}/questions/{question['id']}/answer",
        json={"decision": "approve"},
        headers={TOOL_ORIGIN_HEADER: TOOL_ORIGIN_VALUE},
    )
    assert marked.status_code == 403, marked.text
    assert marked.json()["code"] == "not_answerable_by_tool"
    via_v1 = api.post(
        f"/api/v1/artifacts/{task['id']}/questions/{question['id']}/answer",
        json={"decision": "approve"},
        headers={
            "x-openartifact-origin": "anything"
        },  # any value, any spelling: the marker is the header
    )
    assert via_v1.status_code == 403, via_v1.text
    assert not [c for c in _comments(api, task) if c["kind"] == "answer"]  # nothing was stored
    plain = _answer(
        api, task, question, decision="approve"
    )  # a user's call, a script, an HTTP Request node
    assert plain.status_code == 201, plain.text


def test_the_marker_is_put_on_after_the_rest_and_a_forged_header_does_not_survive() -> None:
    marked = mark_tool_origin({"x-openartifact-origin": "human", "X-Lang": "de"})
    assert marked == {"X-Lang": "de", TOOL_ORIGIN_HEADER: TOOL_ORIGIN_VALUE}
    assert made_by_tool({"x-openartifact-origin": "x"}) and not made_by_tool({"X-Lang": "de"})


async def test_the_http_tool_marks_its_request_and_the_model_cannot_take_the_marker_away(
    server: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the tool has no header of its own to forge it with and the model has no way to set one (ADR-117); the test server is on loopback,
    # which the tool itself never asks for, so the guard is told to allow it here
    from openartifact.engine import http_runner

    real = http_runner.guarded_exchange

    async def exchange(*args: Any, allow_private: bool, **kwargs: Any) -> Any:
        return await real(*args, allow_private=True, **kwargs)

    monkeypatch.setattr("openartifact.agents.local_tools.guarded_exchange", exchange)
    frozen = {
        "node_id": "t",
        "name": "Answer",
        "kind": "http_tool",
        "tool_name": "answer",
        "config": {"timeout_seconds": 5},
    }
    context = ToolContext({}, True, limits=Limits(), view=RunView(RunContext({}), NodeIndex()))
    tool = build_http_tool(frozen, context)
    answer = await tool.run(
        {"url": f"http://127.0.0.1:{server}/echo", "headers": {TOOL_ORIGIN_HEADER: "human"}}
    )
    assert answer.startswith("HTTP 200")
    headers = _Handler.hits[-1][2]
    assert headers[TOOL_ORIGIN_HEADER] == TOOL_ORIGIN_VALUE


async def test_an_http_request_node_does_not_carry_the_marker(server: int) -> None:
    result = await run_http(
        {"url": f"http://127.0.0.1:{server}/ok"},
        response_limit_bytes=1024,
        allow_private_networks=True,
        secrets=None,
    )
    assert result.outcome == "pass"
    assert not any(k.lower() == TOOL_ORIGIN_HEADER.lower() for k in _Handler.hits[-1][2])


async def test_the_mcp_client_tool_marks_every_request_it_sends() -> None:
    ORIGIN_HEADERS.clear()
    with mcp_server() as endpoint:
        config = {"url": endpoint, "tools_mode": "all", "tool_names": "", "timeout_seconds": 10}
        async with open_mcp(config, MCP_TOKEN, allow_private=True) as connected:
            assert connected.tools
    assert ORIGIN_HEADERS and set(ORIGIN_HEADERS) == {TOOL_ORIGIN_VALUE}


# ── the block of a handover (pure, ADR-110) ──────────────────────────


def test_the_block_of_a_handover_carries_the_node_it_goes_on_after_and_what_later_nodes_read() -> (
    None
):
    from openartifact.engine import resume as resume_block
    from tests.test_approval import _context, _snapshot

    snapshot = _snapshot()
    ids = snapshot.pop("_ids")
    fetch = snapshot["definitions"]["def1"]["nodes"][0]
    block = resume_block.build_after(
        _context(),
        snapshot,
        pipeline_id="pipe1",
        stage_id="st1",
        action_id="act1",
        definition_id="def1",
        node=fetch,
        port="pass",
    )
    assert (block["kind"], block["node_id"], block["port"]) == ("after", ids["f"], "pass")
    # the completed node's OWN result is carried too (a yes/no block leaves the asking node out: its result is the answer)
    assert ids["f"] in block["references"]
    assert block["vars"] == {"shared": "v"}


def test_the_block_of_a_handover_without_a_node_starts_the_place_as_an_ordinary_start() -> None:
    from openartifact.engine import resume as resume_block
    from tests.test_approval import _context, _snapshot

    snapshot = _snapshot()
    snapshot.pop("_ids")
    block = resume_block.build_after(
        _context(), snapshot, pipeline_id="pipe1", stage_id="st1", action_id="act1"
    )
    assert (block["node_id"], block["port"], block["definition_id"]) == (None, None, None)
    resume_block.check(snapshot, block)  # the pipeline is the same and the action is still there
    snapshot["nodes"] = []
    with pytest.raises(resume_block.ResumeError, match="no longer has the action"):
        resume_block.check(snapshot, block)
    snapshot["id"] = "other"
    with pytest.raises(resume_block.ResumeError, match="not the pipeline"):
        resume_block.check(snapshot, block)


def test_seeding_a_handover_puts_the_results_back_and_answers_no_node() -> None:
    from openartifact.engine import resume as resume_block

    block = {
        "references": {"n1": {"id": "n1", "name": "Fetch", "output": "seen", "outcome": "pass"}},
        "vars": {"shared": "v"},
    }
    context = RunContext({"card": {}})
    resume_block.seed_after(context, block)
    assert context.nodes["Fetch"]["restored"] is True and context.nodes["Fetch"]["output"] == "seen"
    assert context.vars == {"shared": "v"}
    assert list(context.nodes) == ["Fetch"], "no node got an answer as its result"
