"""The chapter ``docs/handbook/agents-and-prompts.md`` (card #250, epic #240): its front matter follows the contract, and what it teaches is
built through the application and run with a fake model (a small OpenAI-compatible server that answers from a script).

The prompts and settings are read from the blocks of the page (``text setting=NAME.key``) and every output the page states is a block
``expected=NAME``, so a change of the page that the product does not follow fails here. What is checked: the prompt reaches the provider as written
(and a prompt without the card does not carry it), a board tool gets the card number only from the prompt, the table of where ``${card...}``,
``${input...}`` and ``${node...}`` work in an agent and in the node of an action, the limits and their notes, the notes of *Allow writes*, the dry run
and a mock of an agent, and the errors of a node that cannot run."""

from __future__ import annotations

import itertools
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.agents.loop import Budget
from openartifact.engine import clock
from tests.agent_support import HEADERS, FakeLlm, completion, make_agent, make_provider
from tests.handbook_examples import Block, check_page, parse_blocks, split_front_matter
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    link,
    node,
    post,
    wait_for_run,
)
from tests.test_agent_tools_run import tool_answer
from tests.test_for_each import _empty, api, llm

__all__ = ["api", "llm"]  # the fixtures of the For Each tests, used by name

PAGE = Path(__file__).parent.parent / "docs" / "handbook" / "agents-and-prompts.md"
TEXT = split_front_matter(PAGE.read_text(encoding="utf-8"))[1]
BLOCKS: list[Block] = parse_blocks(TEXT)
NO_FILES = {"executions": [], "uploads": [], "persisted": [], "files": 0, "bytes": 0}
BOARD = {"tools_mode": "selected", "tool_names": "list_workbench"}


def setting(name: str, key: str) -> str:
    """The text of the block ``text setting=NAME.key`` of the page."""
    (block,) = [b for b in BLOCKS if b.attrs.get("setting") == f"{name}.{key}"]
    return block.text.strip("\n")


def expected(name: str) -> str:
    """The text of the block ``expected=NAME`` of the page."""
    (block,) = [b for b in BLOCKS if b.attrs.get("expected") == name]
    return block.text.strip("\n")


def test_the_front_matter_follows_the_contract_of_the_handbook() -> None:
    meta = check_page(PAGE)
    assert (meta["id"], meta["order"], meta["since"]) == ("agents-and-prompts", 50, "0.1.0")
    assert meta["tags"] == ["agents", "prompts", "tools"]


# ── building and running ─────────────────────────────────────────────

_numbers = itertools.count(1)


def flow(
    client: TestClient,
    *,
    prompt: str,
    declared: tuple[str | dict[str, Any], ...] = (),
    inputs: str = "",
    tool: dict[str, Any] | None = None,
    keep: bool = True,
    publish: bool = True,
    agent: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """A pipeline whose action is Trigger -> [Workbench ``Keep``] -> Agent ``Ask`` (tool ``Board``) -> Output, with the page's settings.

    The agent has ``prompt`` and the inputs ``declared``; the node maps ``inputs`` and sets ``config`` on top; ``tool`` is the config of
    the OpenArtifact MCP node (none: no tool). The pipeline has the agent node as ``pipeline["ask"]`` and the action as ``pipeline["action"]``."""
    n = next(_numbers)
    definition = make_agent(
        client,
        f"Agent {n}",
        publish=publish,
        user_prompt=prompt,
        inputs=[d if isinstance(d, dict) else {"name": d} for d in declared],
        **(agent or {}),
    )
    action, trigger, output = _empty(client, f"Action {n}")
    ask = node(
        client,
        action,
        "agent",
        name="Ask",
        config={"agent_id": definition["id"], "inputs": inputs, **(config or {})},
    )
    if keep:
        kept = node(
            client,
            action,
            "workbench",
            name="Keep",
            config={
                "operation": "Add",
                "file_name": setting("keep", "file_name"),
                "source": setting("keep", "source"),
            },
        )
        connect(client, action, trigger, "out", kept, "in")
        connect(client, action, kept, "pass", ask, "in")
    else:
        connect(client, action, trigger, "out", ask, "in")
    connect(client, action, ask, "pass", output, "pass")
    if tool is not None:
        board = node(client, action, "openartifact_tool", name="Board", config=tool, x=100, y=300)
        connect(client, action, board, "tool", ask, "tools")
    pipeline = build_pipeline(client, stages=1, name=f"Flow {n}")
    link(client, pipeline, pipeline["stages"][0][1], action)
    pipeline["action"], pipeline["ask"], pipeline["definition"] = action, ask, definition
    return pipeline


def card(client: TestClient, title: str = "Release plan", **extra: Any) -> dict[str, Any]:
    return post(
        client, "/api/tasks", title=title, body=extra.pop("body", ""), status="backlog", **extra
    )


def start(
    client: TestClient,
    pipeline: dict[str, Any],
    task: dict[str, Any],
    status: str = "done",
    **body: Any,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Run the pipeline on the card; the run, the step of the agent and its detail (what **Request (prompts, inputs, attempts)** shows)."""
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"], **body)
    run = wait_for_run(client, task, status, timeout=30)
    step = next(s for s in run["node_results"] if s["kind"] == "agent")
    url = f"/api/tasks/{task['id']}/executions/{run['execution_id']}/steps/{step['id']}"
    return run, step, client.get(url).json()["detail"]


def calls(detail: dict[str, Any]) -> list[dict[str, Any]]:
    return [c for turn in detail["turns"] for c in turn["tool_calls"]]


def sent(llm: FakeLlm, index: int = 0) -> dict[str, Any]:
    return llm.completions()[index]["json"]  # type: ignore[no-any-return]


def prompts_of(llm: FakeLlm, index: int = 0) -> list[dict[str, str]]:
    return sent(llm, index)["messages"]  # type: ignore[no-any-return]


# ── what the agent sees ──────────────────────────────────────────────


def test_the_card_reaches_the_provider_through_the_mapping_as_written(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    task = card(api, body="Check issues 1 and 2.")
    assert task["number"] == 1, "the page says the card is #1"
    pipeline = flow(
        api,
        prompt=setting("summarise", "user_prompt"),
        declared=("card",),
        inputs=setting("summarise", "inputs"),
        keep=False,
    )
    llm.script = [(200, completion("The plan asks to check issues 1 and 2."))]
    _, step, detail = start(api, pipeline, task)
    assert prompts_of(llm) == [{"role": "user", "content": expected("summarise-prompt")}]
    assert detail["user_prompt"] == expected("summarise-prompt"), "the step shows the same text"
    assert [(i["name"], i["value"]) for i in detail["inputs"]] == [
        ("card", "#1 Release plan\n\nCheck issues 1 and 2.")
    ]
    assert step["output"] == "The plan asks to check issues 1 and 2."


def test_an_agent_whose_prompt_has_no_card_never_receives_it_and_still_passes(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    task = card(api, body="Check issues 1 and 2.")
    pipeline = flow(api, prompt=setting("blind", "user_prompt"), keep=False)
    llm.script = [(200, completion("The card is about a plan."))]
    _, step, detail = start(api, pipeline, task)
    assert prompts_of(llm) == [{"role": "user", "content": expected("blind-prompt")}]
    request = json.dumps(sent(llm))
    assert "Release plan" not in request and "Check issues" not in request
    assert (step["outcome"], detail["user_prompt"]) == ("pass", expected("blind-prompt"))


def test_a_card_mapped_to_an_input_that_no_prompt_uses_is_not_sent(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    task = card(api, body="Check issues 1 and 2.")
    pipeline = flow(
        api,
        prompt=setting("blind", "user_prompt"),
        declared=("card",),
        inputs=setting("summarise", "inputs"),
        keep=False,
    )
    llm.script = [(200, completion("x"))]
    _, _, detail = start(api, pipeline, task)
    assert "Release plan" not in json.dumps(sent(llm))
    assert [i["value"] for i in detail["inputs"]] == ["#1 Release plan\n\nCheck issues 1 and 2."]
    saved = api.patch(
        f"{graph_url(pipeline['action'])}/nodes/{pipeline['ask']['id']}",
        json={"config": {"inputs": setting("summarise", "inputs")}},
    )
    assert saved.json()["warnings"] == [
        "Input card is mapped but no prompt uses it: the agent does not receive it"
    ]


def test_an_input_that_comes_from_the_artifact_is_sent_only_where_a_prompt_uses_it(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    task = card(api, body="Check issues 1 and 2.")
    source = {"name": "card", "source": "artifact", "part": "title_body"}
    used = flow(
        api,
        prompt="Read:\n${input.card}",
        declared=(source,),
        keep=False,
    )
    unused = flow(api, prompt="Read the card.", declared=(source,), keep=False)
    llm.script = [(200, completion("x")), (200, completion("y"))]
    start(api, used, task)
    assert prompts_of(llm)[0]["content"] == "Read:\n#1 Release plan\n\nCheck issues 1 and 2."
    other = card(api, "Second", body="Another body")
    start(api, unused, other)
    assert "Another body" not in json.dumps(sent(llm, 1))
    assert prompts_of(llm, 1)[0]["content"] == "Read the card."


# ── where each form works ────────────────────────────────────────────

FORMS = {
    "${input.NAME}": "${input.x}",
    "${card.text}": "${card.text}",
    "${card.number}": "${card.number}",
    "${card.NAME}": "${card.repository}",
    "${node.NAME.output}": "${node.Keep.output}",
    "${(NAME).output}": "${(Keep).output}",
    "${var.NAME}": "${var.v}",
    "${loop.item}": "${loop.item}",
    "${now}": "${now}",
    "${secret:NAME}": "${secret:K}",
}


def table_rows() -> list[list[str]]:
    """The rows of the table of the page that starts with the head ``| Form |``."""
    lines = TEXT.split("\n")
    start_line = next(i for i, line in enumerate(lines) if line.startswith("| Form |"))
    rows = []
    for line in lines[start_line + 2 :]:
        if not line.startswith("|"):
            break
        rows.append([c.strip() for c in line.strip().strip("|").split("|")])
    return rows


def verdict(status: int) -> str:
    assert status in (200, 201, 422), status
    return "yes" if status < 300 else "refused"


def test_the_table_of_where_each_form_works_is_what_the_application_does(
    api: TestClient, llm: FakeLlm
) -> None:
    """Every form of the page saved or published in the agent, in the prompt of a node and in a line of its mapping."""
    make_provider(api, llm)
    api.put(
        "/api/artifact-fields",
        json={"fields": [{"name": "repository", "label": "Repository", "kind": "text"}]},
    )
    base = make_agent(api, "Base", user_prompt="Hi ${input.x}", inputs=[{"name": "x"}])
    action, _, _ = _empty(api, "Place")
    rows = table_rows()
    assert [r[0].split("`")[1] for r in rows] == list(FORMS), "the table has every form, in order"
    found: dict[str, list[str]] = {}
    for index, (shown, form) in enumerate(FORMS.items()):
        created = api.post(
            "/api/agents",
            json={
                "name": f"Draft {index}",
                "draft": {"user_prompt": f"T {form}", "inputs": [{"name": "x"}]},
            },
            headers=HEADERS,
        )
        assert created.status_code == 201, (
            "a draft is saved with any form: only publishing checks it"
        )
        published = api.post(f"/api/agents/{created.json()['id']}/publish", headers=HEADERS)
        override = api.post(
            f"{graph_url(action)}/nodes",
            json={
                "kind": "agent",
                "name": "O",
                "config": {"agent_id": base["id"], "user_prompt": f"T {form}"},
            },
        )
        mapped = api.post(
            f"{graph_url(action)}/nodes",
            json={
                "kind": "agent",
                "name": "M",
                "config": {"agent_id": base["id"], "inputs": f"x = {form}"},
            },
        )
        found[shown] = [verdict(r.status_code) for r in (published, override, mapped)]
        if shown == "${node.NAME.output}":
            assert published.json()["detail"] == expected("refused-in-prompt")
            assert override.json()["detail"] == expected("refused-in-prompt").replace(
                "User prompt:", "Prompt:", 1
            )
        if shown == "${secret:NAME}":
            assert mapped.json()["detail"] == expected("refused-secret")
    assert {r[0].split("`")[1]: r[1:] for r in rows} == found


# ── the forms at run time ────────────────────────────────────────────


def test_the_card_forms_are_filled_in_the_prompts_of_the_agent_and_of_the_node(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    api.put(
        "/api/artifact-fields",
        json={"fields": [{"name": "repository", "label": "Repository", "kind": "text"}]},
    )
    task = card(
        api, body="Check issues 1 and 2.", fields={"repository": "https://example.com/acme/app"}
    )
    pipeline = flow(
        api,
        prompt="T ${card.title}|${card.body}|${card.number}|${card.id}|${card.repository}",
        agent={"system_prompt_enabled": True, "system_prompt": "S ${card.text}"},
    )
    llm.script = [(200, completion("x"))]
    run, _, _ = start(api, pipeline, task)
    assert prompts_of(llm) == [
        {"role": "system", "content": "S #1 Release plan\n\nCheck issues 1 and 2."},
        {
            "role": "user",
            "content": f"T Release plan|Check issues 1 and 2.|1|{task['id']}|https://example.com/acme/app",
        },
    ]
    # the override of the node wins, and a result of another node reaches the prompt through the mapping
    pipeline = flow(
        api,
        prompt="Agent: ${input.kept}",
        declared=("kept",),
        inputs="kept = ${(Keep).output}",
        config={"user_prompt": "Node: ${card.text} / ${input.kept}"},
    )
    llm.script = [(200, completion("y"))]
    second, _, detail = start(api, pipeline, card(api, "Second"))
    kept = next(s for s in second["node_results"] if s["node_name"] == "Keep")["output"]
    assert kept
    assert prompts_of(llm, 1)[-1]["content"] == f"Node: #2 Second / {kept}"
    assert detail["user_prompt"] == f"Node: #2 Second / {kept}"
    assert run["status"] == "done"


def test_the_time_reaches_the_agent_through_the_mapping_at_the_moment_the_node_runs(
    api: TestClient, llm: FakeLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``when = ${now}`` in the mapping, ``${input.when}`` in the prompt (card #448); a clock the test sets, never the real time."""
    make_provider(api, llm)
    monkeypatch.setattr(
        clock, "utcnow", lambda: datetime(2026, 12, 3, 9, 15, 0, 999999, tzinfo=UTC)
    )
    pipeline = flow(
        api, prompt="It is ${input.when}.", declared=("when",), inputs="when = ${now}", keep=False
    )
    llm.script = [(200, completion("x"))]
    run, _, _ = start(api, pipeline, card(api))
    assert prompts_of(llm)[0]["content"] == "It is 2026-12-03T09:15:00Z."
    assert run["status"] == "done"


def test_a_card_field_the_card_does_not_have_fails_the_node_and_says_which(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    pipeline = flow(api, prompt="Repo ${card.repository}", keep=False)
    task = card(api)
    _, step, _ = start(api, pipeline, task, status="failed")
    assert (step["outcome"], step["reason"]) == ("fail", expected("no-field"))
    assert llm.completions() == [], "nothing was asked of the model"


def test_a_reference_to_an_input_the_agent_does_not_declare_is_found_before_the_run(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    made = api.post(
        "/api/agents",
        json={"name": "Typo", "draft": {"user_prompt": "Read ${input.zzz}"}},
        headers=HEADERS,
    )
    published = api.post(f"/api/agents/{made.json()['id']}/publish", headers=HEADERS)
    assert published.status_code == 422
    assert published.json()["detail"] == expected("err-input-not-declared")
    # the same reference in the prompt override of a node: a warning when the node is saved, a failed node when the run reaches it
    pipeline = flow(api, prompt="Hi ${input.x}", declared=("x",), inputs="x = fine", keep=False)
    saved = api.patch(
        f"{graph_url(pipeline['action'])}/nodes/{pipeline['ask']['id']}",
        json={"config": {"user_prompt": "Read ${input.x} and ${input.zzz}"}},
    )
    assert saved.json()["warnings"] == [expected("err-input-not-declared-node")]
    _, step, _ = start(api, pipeline, card(api), status="failed")
    assert step["reason"] == expected("err-input-not-declared-run")


# ── a tool gets the number from the prompt ───────────────────────────


def lister(client: TestClient, **extra: Any) -> dict[str, Any]:
    return flow(client, prompt=setting("lister", "user_prompt"), tool=BOARD, **extra)


def test_the_number_in_the_prompt_is_the_number_the_tool_is_called_with(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    card(api, "Other")
    task = card(api, body="Check issues 1 and 2.")
    assert task["number"] == 2, "the page runs on card #2"
    assert setting("board", "tool_names") == BOARD["tool_names"]
    arguments = json.loads(expected("lister-arguments"))
    llm.script = [
        (200, tool_answer(("c1", "list_workbench", arguments))),
        (200, completion(expected("lister-answer"))),
    ]
    _, step, detail = start(api, lister(api), task)
    assert prompts_of(llm)[0]["content"] == expected("lister-prompt")
    assert [t["function"]["name"] for t in sent(llm)["tools"]] == ["list_workbench"]
    (call,) = calls(detail)
    assert (call["tool"], call["arguments"]) == ("list_workbench", expected("lister-arguments"))
    result = json.loads(call["result"])
    (group,) = result["executions"]
    (file,) = group["files"]
    assert (result["files"], result["bytes"]) == (1, 5)
    assert (file["path"], file["size"], file["node"], file["format"]) == (
        "notes.md",
        5,
        "Keep",
        "md",
    )
    assert step["output"] == expected("lister-answer")
    # the context grows: the second request carries the first result
    growth = {
        f"turn {n}": {
            "history": turn["split"]["history"]["chars"],
            "results": turn["split"]["results"]["chars"],
        }
        for n, turn in enumerate(detail["turns"], start=1)
    }
    assert growth == json.loads(expected("context-growth"))


def test_the_number_can_come_through_an_input_and_the_prompt_is_the_same(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    card(api, "Other")
    task = card(api)
    pipeline = flow(
        api,
        prompt=setting("lister", "user_prompt").replace("${card.number}", "${input.number}"),
        declared=("number",),
        inputs="number = ${card.number}",
        tool=BOARD,
    )
    llm.script = [(200, completion("x"))]
    start(api, pipeline, task)
    assert prompts_of(llm)[0]["content"] == expected("lister-prompt")


def test_without_the_number_the_model_takes_another_card_and_the_run_still_passes(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    card(api, "Other")
    task = card(api)
    pipeline = flow(api, prompt=setting("lister-blind", "user_prompt"), tool=BOARD)
    llm.script = [
        (
            200,
            tool_answer(("c1", "list_workbench", json.loads(expected("lister-blind-arguments")))),
        ),
        (200, completion("The Workbench is empty.")),
    ]
    _, step, detail = start(api, pipeline, task)
    assert prompts_of(llm)[0]["content"] == setting("lister-blind", "user_prompt")
    assert "2" not in prompts_of(llm)[0]["content"], "the prompt names no card"
    (call,) = calls(detail)
    assert call["arguments"] == expected("lister-blind-arguments")
    assert call["result"] == expected("lister-blind-result")
    assert json.loads(call["result"]) == NO_FILES
    assert (step["outcome"], step["output"]) == ("pass", "The Workbench is empty.")


# ── Allow writes, and errors the model gets ──────────────────────────


def test_allow_writes_off_holds_back_a_tool_that_changes_something_and_says_so(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    task = card(api)
    pipeline = flow(
        api,
        prompt="Go ${card.number}",
        tool={"tools_mode": "selected", "tool_names": "list_workbench\nget_artifact\nadd_comment"},
    )
    llm.script = [
        (
            200,
            tool_answer(
                ("c1", "get_artifact", {"artifact": "999"}),
                ("c2", "add_comment", {"artifact": "1", "text": "x"}),
            ),
        ),
        (200, completion("ok")),
    ]
    _, step, detail = start(api, pipeline, task)
    assert sorted(t["function"]["name"] for t in sent(llm)["tools"]) == [
        "get_artifact",
        "list_workbench",
    ]
    assert step["reason"] == expected("allow-writes-note")
    by_tool = {c["tool"]: c for c in calls(detail)}
    assert by_tool["add_comment"]["result"] == expected("no-such-tool")
    assert by_tool["get_artifact"]["result"] == expected("unknown-card")
    assert by_tool["get_artifact"]["error"] is True
    assert api.get(f"/api/tasks/{task['id']}/comments").json() == [], "nothing was written"
    assert step["outcome"] == "pass", "a failing tool does not fail the step"


# ── limits ───────────────────────────────────────────────────────────


def test_the_defaults_of_the_limits_are_in_the_step(api: TestClient, llm: FakeLlm) -> None:
    make_provider(api, llm)
    pipeline = flow(api, prompt="Go", keep=False)
    llm.script = [(200, completion("x"))]
    _, _, detail = start(api, pipeline, card(api))
    settings = detail["settings"]
    assert (
        {k: settings[k] for k in settings if k != "answer_format"}
        == {
            "system_prompt_enabled": False,
            "temperature": None,
            "max_tokens": None,
            "request_timeout_seconds": 60,
            "total_timeout_seconds": None,  # card #433: the former default of 900 s is gone, no value means no limit
            "retries": 3,
            "max_iterations": 100,
            "token_budget": None,
            "tool_result_chars": None,
            "repeat_hint_after": None,  # card #436: the new limit is in the step; not set means 3
            "on_limit": "wrap_up",
        }
    )


def keeps_calling(times: int) -> list[tuple[Any, ...]]:
    return [
        (200, tool_answer((f"c{n}", "list_workbench", {"artifact": "1"}))) for n in range(times)
    ]


def test_a_reached_iteration_limit_wraps_up_with_a_note_and_passes(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    pipeline = flow(api, prompt="Go", tool=BOARD, config={"max_iterations": 2})
    llm.script = [*keeps_calling(2), (200, completion("Partial answer"))]
    _, step, _ = start(api, pipeline, card(api))
    assert (step["outcome"], step["output"]) == ("pass", "Partial answer")
    assert step["reason"] == expected("limit-note")
    last = llm.completions()[-1]["json"]
    assert "tools" not in last, "the last request is made without tools"


def test_the_time_limit_is_named_in_the_same_words_as_the_iteration_limit() -> None:
    """The page says the note of a reached time limit has the same words (a run of 900 s is not run here: the budget is asked directly; the
    wrap-up that writes the note is the one of the iteration limit, above, and ``tests/test_agent_loop.py`` runs it for a time limit)."""
    old = time.monotonic() - 901
    budget = Budget(total_seconds=900, iterations=100, tokens=None, started=old)
    assert budget.limit(0, 0) == ("the time limit of 900 s", "budget_time")
    assert Budget(900, 2, None, time.monotonic()).limit(2, 0) == (
        "the limit of 2 iterations",
        "iterations_limit",
    )


def test_the_reserve_for_the_answer_is_named_as_the_page_says() -> None:
    """The page quotes how the reserve is named (a run of 600 s is not run here: the budget is asked directly; ``tests/test_agent_total_time.py`` runs it)."""
    budget = Budget(total_seconds=600, iterations=100, tokens=None, started=time.monotonic() - 481)
    assert budget.limit(0, 0) == (expected("reserve-reason"), "budget_time")
    assert Budget(None, 100, None, time.monotonic() - 100_000).limit(0, 0) is None


def test_on_limit_fail_ends_the_step_at_once_with_the_kind_of_the_limit(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    pipeline = flow(api, prompt="Go", tool=BOARD, config={"max_iterations": 2, "on_limit": "fail"})
    llm.script = keeps_calling(2)
    _, step, _ = start(api, pipeline, card(api), status="failed")
    assert (step["outcome"], step["error_kind"], step["reason"]) == (
        "fail",
        "iterations_limit",
        expected("limit-fail"),
    )
    assert len(llm.completions()) == 2, "no further request"


def test_a_wrap_up_that_the_provider_refuses_fails_the_node_with_both_reasons(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    pipeline = flow(api, prompt="Go", tool=BOARD, config={"max_iterations": 1})
    llm.script = [
        *keeps_calling(1),
        (400, {"error": {"message": "context too long"}}),
    ]
    _, step, _ = start(api, pipeline, card(api), status="failed")
    assert (step["outcome"], step["reason"]) == ("fail", expected("limit-wrapup-failed"))


# ── dry run and mock ─────────────────────────────────────────────────


def test_a_dry_run_reads_for_real_and_answers_a_write_with_a_note(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    task = card(api)
    pipeline = flow(
        api,
        prompt="Go ${card.number}",
        tool={
            "allow_write": True,
            "tools_mode": "selected",
            "tool_names": "list_workbench\nadd_comment",
        },
    )
    llm.script = [
        (
            200,
            tool_answer(
                ("c1", "list_workbench", {"artifact": "1"}),
                ("c2", "add_comment", {"artifact": "1", "text": "hi"}),
            ),
        ),
        (200, completion("done")),
    ]
    run, step, detail = start(api, pipeline, task, dry_run=True)
    by_tool = {c["tool"]: c for c in calls(detail)}
    assert by_tool["add_comment"]["result"] == expected("dry-write")
    assert json.loads(by_tool["list_workbench"]["result"]) == NO_FILES, (
        "a read ran, the file was not kept"
    )
    keep = next(s for s in run["node_results"] if s["node_name"] == "Keep")
    assert keep["reason"] == expected("dry-keep")
    assert api.get(f"/api/tasks/{task['id']}/comments").json() == []
    assert step["outcome"] == "pass" and len(llm.completions()) == 2, "the model was asked for real"


def test_a_mock_stands_in_for_the_agent_in_a_dry_run_and_no_request_is_made(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    pipeline = flow(api, prompt="Go", keep=False)
    patched = api.patch(
        f"{graph_url(pipeline['action'])}/nodes/{pipeline['ask']['id']}",
        json={
            "mock": {
                "enabled": True,
                "outcome": "pass",
                "output": setting("mock", "output"),
                "data": {},
            }
        },
    )
    assert patched.status_code == 200, patched.text
    run = None
    task = card(api)
    post(api, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"], dry_run=True)
    run = wait_for_run(api, task, "done", timeout=30)
    step = next(s for s in run["node_results"] if s["kind"] == "agent")
    assert (step["output"], step["data"]["mock"]) == (setting("mock", "output"), True)
    assert llm.completions() == [], "the agent was not run: no request, no tokens"


# ── an agent or a model that cannot be used ──────────────────────────


def test_an_agent_that_was_never_published_fails_the_node_with_its_name(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    pipeline = flow(api, prompt="Go", keep=False, publish=False)
    renamed = api.patch(
        f"/api/agents/{pipeline['definition']['id']}", json={"name": "Draft only"}, headers=HEADERS
    )
    assert renamed.status_code == 200, renamed.text
    _, step, _ = start(api, pipeline, card(api), status="failed")
    assert step["reason"] == expected("err-not-published")


def test_a_model_that_is_not_switched_on_fails_the_node_with_its_name(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    pipeline = flow(api, prompt="Go", keep=False, config={"model": "large"})
    _, step, _ = start(api, pipeline, card(api), status="failed")
    assert step["reason"] == expected("err-model-not-enabled")
    assert llm.completions() == []


# ── a long answer: the report in the Workbench ───────────────────────

REPORT = ("Finding: the login fails after a timeout.\n" * 400)[:14531]


def test_the_report_of_the_page_reaches_the_workbench_whole_through_the_file_of_the_agent(
    api: TestClient, llm: FakeLlm
) -> None:
    from tests.test_workbench_runs import _files

    make_provider(api, llm)
    definition = make_agent(
        api, "Reporter", user_prompt=setting("report", "user_prompt"), inputs=[]
    )
    action, trigger, output = _empty(api, "Report action")
    ask = node(
        api, action, "agent", name="Report", config={"agent_id": definition["id"], "inputs": ""}
    )
    reference = setting("report-add", "source")
    assert reference == "${node:Report.file:output.md}", "the page names the node and the file"
    add = node(
        api,
        action,
        "workbench",
        name="Add",
        config={
            "operation": "Add",
            "file_name": setting("report-add", "file_name"),
            "source": reference.replace("${node:Report.", f"${{node:{ask['id']}."),
        },
    )
    connect(api, action, trigger, "out", ask, "in")
    connect(api, action, ask, "pass", add, "in")
    connect(api, action, add, "pass", output, "pass")
    pipeline = build_pipeline(api, stages=1, name="Report flow")
    link(api, pipeline, pipeline["stages"][0][1], action)
    llm.script = [(200, completion(REPORT))]
    task = card(api)
    post(api, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(api, task, "done", timeout=30)
    assert _files(api) == [("report.md", REPORT)], "the Workbench holds the whole report"
    agent_step = next(s for s in run["node_results"] if s["kind"] == "agent")
    assert len(REPORT) > 4096
    assert agent_step["reason"] == expected("report-note")
    assert [f["path"] for f in agent_step["data"]["files"]] == ["output.md"]


def test_the_short_answer_of_the_page_is_the_file_too(api: TestClient, llm: FakeLlm) -> None:
    from tests.test_workbench_runs import _files

    make_provider(api, llm)
    definition = make_agent(api, "Short", user_prompt="Answer in one line", inputs=[])
    action, trigger, output = _empty(api, "Short action")
    ask = node(
        api, action, "agent", name="Report", config={"agent_id": definition["id"], "inputs": ""}
    )
    add = node(
        api,
        action,
        "workbench",
        name="Add",
        config={
            "operation": "Add",
            "file_name": "report.md",
            "source": f"${{node:{ask['id']}.file:output.md}}",
        },
    )
    connect(api, action, trigger, "out", ask, "in")
    connect(api, action, ask, "pass", add, "in")
    connect(api, action, add, "pass", output, "pass")
    pipeline = build_pipeline(api, stages=1, name="Short flow")
    link(api, pipeline, pipeline["stages"][0][1], action)
    llm.script = [(200, completion("All fine."))]
    task = card(api)
    post(api, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(api, task, "done", timeout=30)
    agent_step = next(s for s in run["node_results"] if s["kind"] == "agent")
    assert "files" not in (agent_step["data"] or {}), "a short answer makes no stored file"
    assert _files(api) == [("report.md", "All fine.")], "the file reference is the answer anyway"
    page = PAGE.read_text(encoding="utf-8")
    assert "The size does not matter." in page and "whatever its length" in page
    assert "only when the agent passed" in page


# ── an agent checks another agent: the prompts as files ──────────────


def _block(**attrs: str) -> Block:
    (found,) = [b for b in BLOCKS if all(b.attrs.get(k) == v for k, v in attrs.items())]
    return found


def test_the_script_of_the_page_cuts_the_sections_it_names_out_of_the_prompt() -> None:
    from tests.handbook_examples import Example, check_example

    code = _block(example="agent-cut")
    example = Example(
        "agent-cut",
        PAGE,
        code.text,
        0,
        inputs=[("system_prompt.md", _block(input="agent-cut").text)],
        output=_block(expected="agent-cut"),
    )
    assert check_example(example).output.startswith("## Output\n")


def test_the_checker_of_the_page_gets_the_answer_the_rules_and_the_prompt_of_the_other_agent(
    api: TestClient, llm: FakeLlm, tmp_path: Path
) -> None:
    from tests.script_support import HostRuntime, chain, use_runtime

    make_provider(api, llm)
    use_runtime(api, HostRuntime(tmp_path))
    refiner = make_agent(
        api,
        "Refiner",
        system_prompt_enabled=True,
        system_prompt=setting("agent-checks.Refiner", "system_prompt"),
        user_prompt=setting("agent-checks.Refiner", "user_prompt"),
        inputs=[],
    )
    checker = make_agent(
        api,
        "Checker",
        user_prompt=setting("agent-checks.Checker", "user_prompt"),
        inputs=[{"name": n, "required": True} for n in ("answer", "rules", "task")],
    )

    def named(text: str, made: list[dict[str, Any]]) -> str:
        for name, item in zip(("Refiner", "Cut"), made, strict=False):
            text = text.replace(f"${{node:{name}.", f"${{node:{item['id']}.")
        return text

    pipeline, action, nodes = chain(
        api,
        [
            ("agent", {"agent_id": refiner["id"], "inputs": ""}),
            (
                "script",
                lambda made: {
                    "code": _block(example="agent-cut").text,
                    "input_files": named(setting("agent-checks.Cut", "input_files"), made),
                },
            ),
            (
                "agent",
                lambda made: {
                    "agent_id": checker["id"],
                    "inputs": named(setting("agent-checks.Checker", "inputs"), made),
                },
            ),
        ],
    )
    for item, name in zip(nodes, ("Refiner", "Cut", "Checker"), strict=True):
        api.patch(f"/api/actions/{action['id']}/nodes/{item['id']}", json={"name": name})
    llm.script = [(200, completion("Login times out after a pause.")), (200, completion("kept"))]
    task = card(api)
    post(api, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(api, task, "done", timeout=30)
    refine, check = llm.completions()
    assert refine["json"]["messages"][0]["content"] == setting(
        "agent-checks.Refiner", "system_prompt"
    )
    assert check["json"]["messages"][-1]["content"] == expected("agent-checks-sent")
    step = next(s for s in run["node_results"] if s["node_id"] == nodes[0]["id"])
    assert [f["path"] for f in step["data"]["files"]] == ["system_prompt.md", "user_prompt.md"]
