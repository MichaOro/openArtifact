"""The start tool of the assistant (card #271, ADR-125 addendum): a start only with the user's confirmation held by the session, only for a
published version, one confirmation for one start; the dry run needs none; no tool grants a confirmation."""

from __future__ import annotations

import json
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact import database
from openartifact.app import _create_app
from openartifact.assistant import config as setting
from openartifact.assistant import registry, start_grant, tools_start
from openartifact.assistant import session as run
from openartifact.assistant.freeze import freeze_assistant
from openartifact.assistant.tool import WRITE_LIMIT
from openartifact.config import Settings
from tests.agent_support import HEADERS, SECURE, FakeLlm, completion, fake_llm, make_provider
from tests.helpers import build_pipeline, graph_url, post, wait_for_run
from tests.test_assistant_session import call, finished, start, tool_call

URL = "/api/settings/assistant"
SESSION = "session-under-test"
NEEDS = "A start needs the user's confirmation: ask the user to confirm in the window"


@pytest.fixture
def llm() -> Generator[FakeLlm, None, None]:
    with fake_llm() as server:
        yield server


@pytest.fixture
def api(migrated_settings: Settings, llm: FakeLlm) -> Generator[TestClient, None, None]:
    start_grant.revoke_start(SESSION)
    with TestClient(_create_app(migrated_settings.model_copy(update=SECURE)), headers=HEADERS) as c:
        provider = make_provider(c, llm)
        response = c.put(
            URL,
            json={
                "provider_id": provider["id"],
                "model": "small",
                "enabled_tools": ["start_pipeline", "dry_run_graph", "get_artifact"],
                "allow_writes": True,
            },
        )
        assert response.status_code == 200, response.text
        yield c
    start_grant.revoke_start(SESSION)


def use(
    api: TestClient, name: str, arguments: dict[str, Any] | None = None, session_id: str = SESSION
) -> tuple[bool, str]:
    """Call a tool of the toolbox of a session: (error, the text the model reads)."""

    async def work() -> tuple[bool, str]:
        async with database.new_session() as db:
            frozen = await freeze_assistant(db)
        record = await run.build_toolbox(api.app, frozen, session_id=session_id).call(  # type: ignore[arg-type]
            "c1", name, json.dumps(arguments or {})
        )
        return record.error, record.result

    assert api.portal is not None
    result: tuple[bool, str] = api.portal.call(work)
    return result


def card(api: TestClient, flow: dict[str, Any]) -> dict[str, Any]:
    stage, action = flow["stages"][0]
    return post(
        api,
        "/api/tasks",
        title="Item",
        status="backlog",
        pipeline_id=flow["id"],
        stage_id=stage["id"],
        action_id=action["id"],
    )


def publish(api: TestClient, flow: dict[str, Any]) -> None:
    response = api.post(f"{graph_url(flow)}/publish", json={"acknowledge": True})
    assert response.status_code == 200, response.text


def executions(api: TestClient, task: dict[str, Any]) -> list[dict[str, Any]]:
    response = api.get(f"/api/tasks/{task['id']}/executions")
    assert response.status_code == 200, response.text
    body = response.json()
    return list(body["items"] if isinstance(body, dict) else body)


@pytest.fixture
def flow(api: TestClient) -> dict[str, Any]:
    return build_pipeline(api, stages=1)


# ── the confirmation ─────────────────────────────────────────────────


def test_without_a_confirmation_nothing_starts(api: TestClient, flow: dict[str, Any]) -> None:
    publish(api, flow)
    task = card(api, flow)
    error, text = use(api, "start_pipeline", {"artifact": str(task["number"])})
    assert error and text == f"Error: {NEEDS}"
    assert executions(api, task) == []
    # the check comes before anything is looked up: an unknown card gets the same answer
    assert use(api, "start_pipeline", {"artifact": "9999"}) == (True, f"Error: {NEEDS}")


def test_a_confirmation_is_for_exactly_one_start(api: TestClient, flow: dict[str, Any]) -> None:
    publish(api, flow)
    task = card(api, flow)
    start_grant.grant_start(SESSION)
    error, text = use(api, "start_pipeline", {"artifact": str(task["number"])})
    assert not error, text
    started = json.loads(text)
    assert started["started"] is True and started["pipeline"] == "Flow"
    assert started["version"] == 1 and started["execution"] == 1
    assert started["dry_run"] is False and started["started_by"] == "mcp"
    wait_for_run(api, task, "done")
    assert [
        (e["number"], e["started_by"], e["pipeline_version"]) for e in executions(api, task)
    ] == [(1, "mcp", 1)]
    # the confirmation is used up: the second call is refused and starts nothing
    again = use(api, "start_pipeline", {"artifact": str(task["number"])})
    assert again == (True, f"Error: {NEEDS}")
    assert len(executions(api, task)) == 1
    assert start_grant.consume_start(SESSION) is False


def test_a_confirmation_belongs_to_its_session(api: TestClient, flow: dict[str, Any]) -> None:
    publish(api, flow)
    task = card(api, flow)
    start_grant.grant_start("another-session")
    try:
        assert use(api, "start_pipeline", {"artifact": str(task["number"])}) == (
            True,
            f"Error: {NEEDS}",
        )
        assert executions(api, task) == []
    finally:
        start_grant.revoke_start("another-session")


def test_the_confirmation_is_gone_when_the_session_ends(
    api: TestClient, llm: FakeLlm, flow: dict[str, Any]
) -> None:

    llm.script = [(200, completion("Nothing to do."))]
    session_id = start(api)
    start_grant.grant_start(session_id)
    done = finished(api, session_id)
    assert done.status == "done"
    assert start_grant.consume_start(session_id) is False


def test_a_confirmation_expires(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [1000.0]
    monkeypatch.setattr(start_grant, "_now", lambda: now[0])
    start_grant.grant_start(SESSION)
    assert start_grant.has_start(SESSION) is True
    now[0] += start_grant.TTL_SECONDS
    assert start_grant.consume_start(SESSION) is False


def test_a_confirmed_message_gives_its_run_one_start_and_nothing_after(
    api: TestClient, llm: FakeLlm, flow: dict[str, Any]
) -> None:
    """Card #275: the click on Confirm sends the next message with the flag; that run (and only that run) may start ONE pipeline."""
    publish(api, flow)
    task = card(api, flow)
    arguments = {"artifact": str(task["number"])}
    llm.script = [
        (200, tool_call("start_pipeline", arguments)),
        (200, completion("I need your confirmation to start it.")),
    ]
    session_id = start(api, "Start the pipeline on my card")
    asked = finished(api, session_id)
    assert asked.status == "done" and executions(api, task) == []
    assert NEEDS in next(m.text for m in asked.messages or [] if m.role == "tool")
    assert (
        start_grant.has_start(session_id) is False
    )  # the end of the run revoked what was never there
    # the click: the same session, a short message, the flag
    llm.script = [
        (200, tool_call("start_pipeline", arguments, "c1")),
        (200, tool_call("start_pipeline", arguments, "c2")),
        (200, completion("Started once.")),
    ]
    call(api, lambda: run.send_message(api.app, session_id, "Yes, start it.", confirm_start=True))  # type: ignore[arg-type]
    done = finished(api, session_id)
    assert done.status == "done"
    tool_texts = [m.text for m in done.messages or [] if m.role == "tool"]
    assert json.loads(tool_texts[1])["started"] is True  # the first start of the confirmed run
    assert tool_texts[2] == f"Error: {NEEDS}"  # one confirmation, one start
    wait_for_run(api, task, "done")
    assert len(executions(api, task)) == 1
    assert start_grant.has_start(session_id) is False  # revoked at the end of that run
    # a plain message afterwards carries no token: a model that asks again starts nothing
    llm.script = [
        (200, tool_call("start_pipeline", arguments)),
        (200, completion("I need your confirmation again.")),
    ]
    call(api, lambda: run.send_message(api.app, session_id, "Again please"))  # type: ignore[arg-type]
    again = finished(api, session_id)
    assert [m.text for m in again.messages or [] if m.role == "tool"][-1] == f"Error: {NEEDS}"
    assert len(executions(api, task)) == 1


def test_a_refused_confirmed_message_leaves_no_token(api: TestClient, llm: FakeLlm) -> None:
    llm.script = [(200, completion("slow"), None, 1.0)]
    session_id = start(api)
    # a second run while one runs is refused at the claim: nothing is granted
    with pytest.raises(run.AssistantBusyError):
        call(api, lambda: run.send_message(api.app, session_id, "Yes", confirm_start=True))  # type: ignore[arg-type]
    assert start_grant.has_start(session_id) is False
    finished(api, session_id)


# ── only the published version ───────────────────────────────────────


def test_a_never_published_pipeline_is_refused_and_keeps_the_confirmation(
    api: TestClient, flow: dict[str, Any]
) -> None:
    task = card(api, flow)
    start_grant.grant_start(SESSION)
    error, text = use(api, "start_pipeline", {"artifact": str(task["number"])})
    assert error
    assert text.startswith(
        'Error: "Flow" has never been published: only a published version is started'
    )
    assert "check_graph" in text
    assert executions(api, task) == []
    assert start_grant.has_start(SESSION) is True  # a refusal before the start does not use it up


def test_a_published_pipeline_runs_its_published_version(
    api: TestClient, flow: dict[str, Any]
) -> None:
    publish(api, flow)
    other = card(api, flow)
    start_grant.grant_start(SESSION)
    stage = flow["stages"][0][0]
    error, text = use(
        api,
        "start_pipeline",
        {"artifact": str(other["number"]), "pipeline": "flow", "stage": stage["name"]},
    )
    assert not error, text
    wait_for_run(api, other, "done")
    assert json.loads(text)["version"] == 1


def test_an_unknown_stage_is_refused_with_the_choices(
    api: TestClient, flow: dict[str, Any]
) -> None:
    publish(api, flow)
    task = card(api, flow)
    start_grant.grant_start(SESSION)
    error, text = use(
        api,
        "start_pipeline",
        {"artifact": str(task["number"]), "pipeline": "Flow", "stage": "Nope"},
    )
    assert (error, text) == (True, "Error: Unknown stage 'Nope'. Available: Stage 1")
    assert start_grant.has_start(SESSION) is True


# ── the dry run needs no confirmation ────────────────────────────────


def test_a_dry_run_of_a_published_version_goes_without_a_confirmation_and_writes_nothing(
    api: TestClient, flow: dict[str, Any]
) -> None:
    publish(api, flow)
    task = card(api, flow)
    assert start_grant.has_start(SESSION) is False
    error, text = use(
        api,
        "dry_run_graph",
        {"graph": "Flow", "artifact": str(task["number"]), "version": "published"},
    )
    assert not error, text
    answer = json.loads(text)
    assert answer["dry_run"] is True and answer["started_by"] == "mcp"
    wait_for_run(api, task, "done")
    (execution,) = executions(api, task)
    assert execution["dry_run"] is True and execution["pipeline_version"] == 1
    # the card keeps its own target: a dry run moves nothing
    assert api.get(f"/api/tasks/{task['id']}").json()["pipeline_id"] == flow["id"]


def test_a_draft_is_not_dry_run_by_the_assistant(api: TestClient, flow: dict[str, Any]) -> None:
    # card #272: before, this was allowed ("never published: the draft is tried"); a dry run of a draft is no longer a click-free action
    task = card(api, flow)  # never published
    for arguments in ({"version": "draft"}, {}):
        error, text = use(
            api, "dry_run_graph", {"graph": "Flow", "artifact": str(task["number"]), **arguments}
        )
        assert error and text.startswith(
            "Error: A draft is not run by the assistant: use check_graph"
        )
    assert executions(api, task) == []


# ── the budget and the registry ──────────────────────────────────────


def test_every_call_spends_the_write_budget(api: TestClient, flow: dict[str, Any]) -> None:
    task = card(api, flow)

    async def work() -> list[str]:
        async with database.new_session() as db:
            frozen = await freeze_assistant(db)
        box = run.build_toolbox(api.app, frozen, session_id=SESSION)  # type: ignore[arg-type]
        answers = []
        for n in range(WRITE_LIMIT + 1):
            record = await box.call(
                f"c{n}", "start_pipeline", json.dumps({"artifact": str(task["number"])})
            )
            answers.append(record.result)
        return answers

    assert api.portal is not None
    answers = api.portal.call(work)
    assert answers[:WRITE_LIMIT] == [f"Error: {NEEDS}"] * WRITE_LIMIT  # refused calls count too
    assert answers[WRITE_LIMIT].startswith(
        f"Error: write limit: a session may make at most {WRITE_LIMIT}"
    )
    assert executions(api, task) == []


def test_the_start_tool_is_a_write_tool_and_offered_only_with_allow_writes(
    api: TestClient,
) -> None:
    assert registry.registered("start_pipeline") in registry.ASSISTANT_WRITE_TOOLS
    assert registry.registered("start_pipeline") is tools_start.TOOLS[0]
    assert tools_start.TOOLS[0].writes is True
    assert "start_pipeline" in setting.write_tools() and "start_pipeline" in setting.allowed_tools()

    async def names(writes: bool) -> list[str]:
        async with database.new_session() as db:
            frozen = await freeze_assistant(db)
        frozen["allow_writes"] = writes
        return sorted(run.build_toolbox(api.app, frozen)._tools)  # type: ignore[arg-type]

    assert api.portal is not None
    assert api.portal.call(names, True) == ["dry_run_graph", "get_artifact", "start_pipeline"]
    assert api.portal.call(names, False) == ["get_artifact"]


def test_no_tool_grants_or_confirms_a_start() -> None:
    """A text in a card, a file, a comment or a run output reaches the model as data; a token can only come from the application."""
    from openartifact.agents.board_tool_names import BOARD_TOOLS

    every = [
        *setting.allowed_tools(),
        *BOARD_TOOLS,
        *(t.name for t in registry.ASSISTANT_WRITE_TOOLS),
    ]
    for name in every:
        assert "grant" not in name and "confirm" not in name, name
    for tool in (*registry.ASSISTANT_READ_TOOLS, *registry.ASSISTANT_WRITE_TOOLS):
        assert "confirm" not in json.dumps(tool.parameters), (
            tool.name
        )  # no argument carries one either


def test_start_pipeline_is_the_only_tool_of_the_assistant_that_starts_something(
    api: TestClient,
) -> None:
    api.put(URL, json={"enabled_tools": list(setting.allowed_tools()), "allow_writes": True})

    async def names() -> list[str]:
        async with database.new_session() as db:
            frozen = await freeze_assistant(db)
        return sorted(run.build_toolbox(api.app, frozen)._tools)  # type: ignore[arg-type]

    assert api.portal is not None
    offered = api.portal.call(names)
    # this assertion is the one that needs card #261
    starting = [n for n in offered if n in tools_start_names()]
    assert starting == ["start_pipeline"]
    assert "dry_run_graph" in offered  # the dry run stays


def tools_start_names() -> set[str]:
    """Every name that starts, stops, reruns or acknowledges something: the board tools of the start path and the tool of this card."""
    return {
        "start_processing",
        "stop_processing",
        "rerun_execution",
        "acknowledge_executions",
        "start_pipeline",
    }


def _bare_card(api: TestClient) -> dict[str, Any]:
    """A card with no pipeline of its own."""
    return post(api, "/api/tasks", title="Bare", status="backlog")


def test_a_card_without_a_pipeline_is_started_only_when_a_pipeline_is_named(
    api: TestClient, flow: dict[str, Any]
) -> None:
    publish(api, flow)
    task = _bare_card(api)
    start_grant.grant_start(SESSION)
    number = str(task["number"])
    assert use(api, "start_pipeline", {"artifact": number}) == (
        True,
        "Error: The card has no pipeline: name one",
    )
    assert use(api, "start_pipeline", {"artifact": number, "stage": "Stage 1"}) == (
        True,
        "Error: A stage or an action needs a pipeline",
    )
    assert start_grant.has_start(SESSION) is True and executions(api, task) == []


def test_an_action_is_not_started_without_its_stage(api: TestClient, flow: dict[str, Any]) -> None:
    publish(api, flow)
    task = card(api, flow)
    start_grant.grant_start(SESSION)
    error, text = use(
        api,
        "start_pipeline",
        {"artifact": str(task["number"]), "pipeline": "Flow", "action": "Action"},
    )
    assert (error, text) == (True, "Error: An action needs its stage")
    assert start_grant.has_start(SESSION) is True


def test_an_unknown_action_of_a_stage_is_refused_with_the_choices(
    api: TestClient, flow: dict[str, Any]
) -> None:
    publish(api, flow)
    task = card(api, flow)
    start_grant.grant_start(SESSION)
    stage, shell = flow["stages"][0]
    error, text = use(
        api,
        "start_pipeline",
        {
            "artifact": str(task["number"]),
            "pipeline": "Flow",
            "stage": stage["name"],
            "action": "Nope",
        },
    )
    assert error and text.startswith("Error: Unknown action 'Nope'. Available: ")
    assert start_grant.has_start(SESSION) is True and shell["id"] not in text


def test_the_refusal_of_the_engine_is_told_with_its_code_and_the_confirmation_is_spent(
    api: TestClient, flow: dict[str, Any]
) -> None:
    publish(api, flow)
    task = card(api, flow)
    assert api.post(f"/api/tasks/{task['id']}/archive").status_code == 200
    start_grant.grant_start(SESSION)
    error, text = use(api, "start_pipeline", {"artifact": str(task["number"])})
    assert error and text.startswith("Error: ")
    assert (
        start_grant.has_start(SESSION) is False
    )  # the start was attempted: one confirmation, one start
