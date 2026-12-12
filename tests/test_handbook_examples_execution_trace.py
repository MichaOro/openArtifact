"""The chapter 18 of the handbook, ``docs/handbook/execution-trace*.md``: the front matter of its pages follows the contract, the example of the steps page and
the failed run of the walk-through give what the pages show, and the limits, the masking, the labels and the interfaces they quote are the ones the
application has. No model is called: the agent is a fake one that answers from a script."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.activity import recorder as activity
from openartifact.changes import recorder as changes
from openartifact.engine import agent_turns, context, storage
from tests.agent_support import FakeLlm, completion, make_agent, make_provider
from tests.handbook_examples import Block, HandbookError, check_page, examples
from tests.handbook_pipeline_example import build_action, step_of
from tests.helpers import build_pipeline, link, make_task, wait_for_run
from tests.test_for_each import api, llm  # noqa: F401  (fixtures)

ROOT = Path(__file__).parent.parent
HANDBOOK = ROOT / "docs" / "handbook"
JS = ROOT / "openartifact" / "static" / "js"
SET: tuple[str, dict[str, Any]] = ("set", {})
PAGES: dict[str, int] = {
    "execution-trace": 1800,
    "execution-trace-steps": 1810,
    "execution-trace-rounds": 1820,
    "execution-trace-activity": 1830,
    "execution-trace-limits": 1840,
    "execution-trace-find": 1850,
}
TEXT = {name: (HANDBOOK / f"{name}.md").read_text(encoding="utf-8") for name in PAGES}


def _plain(text: str) -> str:
    return text.replace("**", "").replace("`", "")


def _says(page: str, *quoted: str) -> None:
    for text in quoted:
        assert _plain(text) in _plain(TEXT[page]), f"{page} does not say: {text}"


def _check_data(block: Block, step: dict[str, Any]) -> None:
    """An ``expected-data`` block is the JSON the step keeps as its data (the helper of the handbook does not know this kind of block here)."""
    assert json.loads(block.text) == step["data"], step["data"]


def _run_example(
    client: TestClient, name: str, example_name: str, status: str, action_name: str
) -> dict[str, Any]:
    example = examples(HANDBOOK / f"{name}.md")[example_name]
    nodes = {
        n
        for line in example.code.splitlines()
        for n in re.findall(r"(\w+)\.\w+", line)
        if n not in ("Trigger", "Output")
    }
    action = build_action(client, example, {n: SET for n in sorted(nodes)}, action_name)
    pipeline = build_pipeline(client, stages=1, name=f"{example_name} flow")
    link(client, pipeline, pipeline["stages"][0][1], action)
    task = make_task(client, "Item")
    assert (
        client.post(
            f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]}
        ).status_code
        == 201
    )
    return wait_for_run(client, task, status, timeout=30)


# ── the pages ────────────────────────────────────────────────────────


@pytest.mark.parametrize("page", sorted(PAGES))
def test_the_front_matter_of_every_page_follows_the_contract(page: str) -> None:
    meta = check_page(HANDBOOK / f"{page}.md")
    assert (meta["id"], meta["order"], meta["since"]) == (page, PAGES[page], "0.1.0")


def test_the_chapter_page_lists_every_page_and_the_index_lists_the_chapter() -> None:
    for page in PAGES:
        if page != "execution-trace":
            assert f"]({page}.md)" in TEXT["execution-trace"], page
    index = (HANDBOOK / "index.md").read_text(encoding="utf-8")
    assert "## 18 Execution trace and activity" in index
    for page in PAGES:
        assert f"]({page}.md)" in index, page
    assert "[Execution trace and activity](execution-trace.md)" in (
        HANDBOOK / "task-index.md"
    ).read_text("utf-8")
    for page, text in TEXT.items():
        assert not re.search(r"#\d", text), page


# ── the steps ────────────────────────────────────────────────────────


def test_the_example_of_the_steps_page_gives_the_output_reason_and_data_of_the_page(
    client: TestClient,
) -> None:
    page = examples(HANDBOOK / "execution-trace-steps.md")
    assert set(page) == {"steps"}
    example = page["steps"]
    run = _run_example(client, "execution-trace-steps", "steps", "failed", "Greet")
    seen = 0
    for kind, block in example.observed:
        step = step_of(run, block.attrs["step"])
        if kind == "expected":
            assert (step["output"] or "").rstrip() == block.text.rstrip()
        elif kind == "expected-error":
            assert (step["reason"] or "").rstrip() == block.text.rstrip()
        elif kind == "expected-data":
            _check_data(block, step)
        else:
            raise HandbookError(kind)
        seen += 1
    assert seen == 3
    greet = step_of(run, "Greet")
    assert (greet["error_kind"], greet["outcome"], greet["port"]) == (
        "invalid_input",
        "fail",
        "fail",
    )
    assert run["note"] == "\"Greet\" failed: Field 'msg': ${var.whom}: variable 'whom' is not set"
    assert [s["node_name"] for s in run["node_results"]] == ["Trigger", "Prepare", "Greet"]
    assert [s["seq"] for s in run["node_results"]] == [1, 2, 3]
    _says("execution-trace-steps", run["note"])


def test_the_limits_of_a_step_and_of_the_context_are_the_numbers_of_the_pages() -> None:
    assert (storage.STEP_OUTPUT_CHARS, storage.RUN_OUTPUT_CHARS) == (960 * 1024, 1024 * 1024)
    assert (context.CONTEXT_LIMIT_BYTES, context.NODE_OUTPUT_LIMIT_BYTES) == (64 * 1024, 4096)
    _says("execution-trace-steps", "64 KiB", "4 KiB")
    _says(
        "execution-trace-limits",
        "960 Ki characters",
        "1024 Ki characters",
        "64 KiB",
        "4 KiB",
        "8 MiB",
    )
    assert agent_turns.RUN_BYTES == 8 * 1024 * 1024


# ── the walk-through ─────────────────────────────────────────────────


def _two_stage(client: TestClient, first: dict[str, Any], second: dict[str, Any]) -> dict[str, Any]:
    pipeline = build_pipeline(client, stages=2, name="Release flow")
    link(client, pipeline, pipeline["stages"][0][1], first)
    link(client, pipeline, pipeline["stages"][1][1], second)
    return pipeline


def _build(client: TestClient, name: str, example: str) -> dict[str, Any]:
    shown = examples(HANDBOOK / "execution-trace-find.md")[example]
    node = "Who" if example == "find-collect" else "Hello"
    return build_action(client, shown, {node: SET}, name)


def test_the_walk_through_fails_where_the_page_says_and_the_fix_passes(client: TestClient) -> None:
    page = examples(HANDBOOK / "execution-trace-find.md")
    assert set(page) == {"find-collect", "find-compose", "find-fixed"}
    collect = _build(client, "Collect", "find-collect")
    broken = _build(client, "Compose", "find-compose")
    pipeline = _two_stage(client, collect, broken)
    task = make_task(client, "Write the release notes")
    assert (
        client.post(
            f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]}
        ).status_code
        == 201
    )
    run = wait_for_run(client, task, "failed", timeout=30)
    reason = page["find-compose"].observed[0][1].text.rstrip()
    assert run["note"] == f'"Compose" failed: {reason}'
    _says("execution-trace-find", run["note"])
    hello = step_of(run, "Hello")
    assert (hello["reason"], hello["port"], hello["error_kind"]) == (
        reason,
        "fail",
        "invalid_input",
    )
    assert (
        set(hello["data"]["error"]) == {"message", "mode", "node"}
        and hello["data"]["error"]["node"] == "Hello"
    )
    names = [s["node_name"] for s in run["node_results"]]
    assert names == ["Trigger", "Who", "Output", "Trigger", "Hello"] and len(names) == 5
    _says("execution-trace-find", "Port: On Fail", "Error kind: invalid_input")
    # the context of the failed run holds the variable that was made and not the one that was asked for
    execution = client.get(f"/api/tasks/{task['id']}/executions/{run['execution_id']}").json()
    flow = execution["context"]
    assert flow["vars"] == {"who": "Ada"} and "whom" not in flow["vars"]
    # the list tile counts it
    assert client.get("/api/executions").json()["summary"]["failed_24h"] == 1
    # the fixed action says what the page shows
    fixed = _build(client, "Compose fixed", "find-fixed")
    other = _two_stage(client, collect, fixed)
    second = make_task(client, "Write more notes")
    assert (
        client.post(f"/api/tasks/{second['id']}/run", json={"pipeline_id": other["id"]}).status_code
        == 201
    )
    done = wait_for_run(client, second, "done", timeout=30)
    expected = page["find-fixed"].observed[0][1].text.rstrip()
    assert step_of(done, "Hello")["output"].rstrip() == expected == '{"msg":"Hello Ada"}'


# ── the rounds of an agent ───────────────────────────────────────────


def test_a_round_of_an_agent_has_the_split_and_the_fields_the_page_names(
    api: TestClient,  # noqa: F811
    llm: FakeLlm,  # noqa: F811
) -> None:
    make_provider(api, llm)
    agent = make_agent(
        api,
        "Summarise",
        user_prompt="Summarise: ${input.card}",
        inputs=[{"name": "card", "required": True}],
    )
    llm.script = [(200, completion("The answer."))]
    from tests.test_handbook_examples_agents import play

    played = play(api, agent, {"inputs": "card = ${card.title}"})
    (turn,) = played.detail["turns"]
    assert set(turn["split"]) >= {"fixed", "tools", "history", "results"}
    assert turn["text"] == "The answer." and turn["turn"] == 1
    assert "user" in turn["prompts"]
    url = f"/api/tasks/{played.task['id']}/executions/{played.run['execution_id']}/agent-turns"
    got = api.get(url, params={"node_id": played.ask["node_id"]}).json()
    assert [t["text"] for t in got["turns"]] == ["The answer."]
    assert api.get(url, params={"node_id": played.ask["node_id"], "after": 1}).json()["turns"] == []
    assert api.get(url).status_code == 422
    for word in ("fixed", "tools", "history", "results"):
        _says("execution-trace-rounds", f"`{word}`")
    assert re.search(r"const SHOWN = 3\b", (JS / "execution" / "trace-model.js").read_text("utf-8"))
    assert re.search(
        r"const CHUNK = 20\b", (JS / "execution" / "trace-model.js").read_text("utf-8")
    )
    _says("execution-trace-rounds", "agent-turns")


# ── activity and the change log ──────────────────────────────────────


def test_the_activity_and_the_change_log_have_the_limits_and_the_masking_of_the_page(
    client: TestClient,
) -> None:
    assert (activity.MAX_PER_TASK, activity.SHORT) == (500, 80)
    assert (changes.MAX_PER_OBJECT, changes.LIST_MAX, changes.DEPTH_MAX) == (500, 50, 3)
    _says("execution-trace-activity", "500 entries per card", "80 characters")
    cleaned = changes.clean(
        {
            "api_key": "sk-1",
            "Authorization": "Bearer x",
            "name": "a" * 200,
            "items": list(range(80)),
        }
    )
    assert cleaned["api_key"] == cleaned["Authorization"] == "***"
    assert len(cleaned["name"]) <= 81 and len(cleaned["items"]) == 50
    for word in (
        "secret",
        "password",
        "token",
        "api_key",
        "authorization",
        "credential",
        "private_key",
    ):
        assert word in TEXT["execution-trace-limits"]
    # the activity is read 1 to 200 entries at a time, 50 by default
    task = make_task(client, "Card")
    url = f"/api/tasks/{task['id']}/activity"
    assert client.get(url).status_code == 200
    assert client.get(url, params={"limit": 201}).status_code == 422
    assert client.get(url, params={"limit": 0}).status_code == 422
    # a change of a definition is written with its actor and read from the object
    action = client.post("/api/actions", json={"name": "Logged"}).json()
    log = client.get(f"/api/actions/{action['id']}/changes")
    assert log.status_code == 200 and log.json()["items"][0]["kind"] == "created"
    _says("execution-trace-activity", "/changes")
