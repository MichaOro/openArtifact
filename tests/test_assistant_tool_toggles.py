"""The tool toggles of the assistant's settings (card 286, ADR-125 addendum): ``enabled_tools`` can only narrow what the assistant may
use, a bulk choice in the page is only a list of names, an unknown stored name is ignored and reported, and a tool that is off is neither
offered to the model nor callable."""

from __future__ import annotations

import json
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact import database
from openartifact.agents.board_tool_names import ASSISTANT_EXCLUDED_TOOLS, RUN_ONLY_TOOLS
from openartifact.app import _create_app
from openartifact.assistant import config as setting
from openartifact.assistant import session as run
from openartifact.assistant.freeze import freeze_assistant
from openartifact.config import Settings
from openartifact.models.settings import AppSetting
from tests.agent_support import HEADERS, SECURE, FakeLlm, completion, fake_llm, make_provider
from tests.helpers import wait_until
from tests.test_assistant_session import call, finished, start, tool_call

URL = "/api/settings/assistant"
OPTIONS = f"{URL}/options"


@pytest.fixture
def llm() -> Generator[FakeLlm, None, None]:
    with fake_llm() as server:
        yield server


@pytest.fixture
def api(migrated_settings: Settings, llm: FakeLlm) -> Generator[TestClient, None, None]:
    with TestClient(_create_app(migrated_settings.model_copy(update=SECURE)), headers=HEADERS) as c:
        provider = make_provider(c, llm)
        assert c.put(URL, json={"provider_id": provider["id"], "model": "small"}).status_code == 200
        yield c


def _kinds(api: TestClient) -> tuple[list[str], list[str]]:
    tools = api.get(OPTIONS).json()["tools"]
    return (
        [t["name"] for t in tools if t["kind"] == "read"],
        [t["name"] for t in tools if t["kind"] == "write"],
    )


def _store(api: TestClient, value: dict[str, Any]) -> None:
    async def write() -> None:
        async with database.new_session() as session:
            row = await session.get(AppSetting, setting.KEY)
            if row is None:
                session.add(AppSetting(key=setting.KEY, value=json.dumps(value)))
            else:
                row.value = json.dumps(value)
            await session.commit()

    assert api.portal is not None
    api.portal.call(write)


def _offered(llm: FakeLlm, index: int = 0) -> set[str]:
    return {t["function"]["name"] for t in llm.completions()[index]["json"].get("tools", [])}


async def _names() -> list[str]:
    async with database.new_session() as db:
        return run.allowed_names(await freeze_assistant(db))


def test_nothing_stored_is_today_no_tool_on_and_no_write(api: TestClient) -> None:
    body = api.get(URL).json()
    assert body["enabled_tools"] == [] and body["allow_writes"] is False
    assert api.get(OPTIONS).json()["current"]["problems"] == []


def test_a_group_and_single_tools_are_saved_as_the_list_of_names(api: TestClient) -> None:
    reads, writes = _kinds(api)
    assert reads and writes
    assert api.put(URL, json={"enabled_tools": reads}).json()["enabled_tools"] == reads
    assert api.put(URL, json={"enabled_tools": writes}).json()["enabled_tools"] == writes
    # the whole read group and one write tool (a bulk choice, then a single exception)
    mixed = [*reads, writes[0]]
    assert set(api.put(URL, json={"enabled_tools": mixed}).json()["enabled_tools"]) == set(mixed)
    assert api.put(URL, json={"enabled_tools": reads[1:]}).json()["enabled_tools"] == reads[1:]
    assert api.get(URL).json()["enabled_tools"] == reads[1:]
    assert api.put(URL, json={"enabled_tools": []}).json()["enabled_tools"] == []


def test_a_name_beyond_the_allow_list_is_refused_and_nothing_is_stored(api: TestClient) -> None:
    before = api.get(URL).json()
    for name in (
        "not_a_tool",
        "start_processing",
        "stop_processing",
        "rerun_execution",
        "acknowledge_executions",
        "ask_yes_no",
    ):
        response = api.put(URL, json={"enabled_tools": ["list_pipelines", name]})
        assert response.status_code == 422, name
        assert f"Tools: '{name}' is not a tool of the assistant" in response.text
    assert api.get(URL).json() == before
    shown = {t["name"] for t in api.get(OPTIONS).json()["tools"]}
    assert not shown & set(ASSISTANT_EXCLUDED_TOOLS) and not shown & set(RUN_ONLY_TOOLS)


def test_an_unknown_stored_name_is_ignored_and_named_as_a_problem(api: TestClient) -> None:
    _store(
        api,
        {
            "enabled_tools": ["list_pipelines", "gone_tool"],
            "allow_writes": True,
            "max_iterations": 7,
        },
    )
    body = api.get(URL).json()
    assert body["enabled_tools"] == ["list_pipelines"]  # the rest of the setting is kept
    assert body["allow_writes"] is True and body["max_iterations"] == 7
    problems = api.get(OPTIONS).json()["current"]["problems"]
    assert problems == ["Tools: 'gone_tool' is no longer a tool of the assistant and is ignored"]
    # saving the page's list drops the name for good
    assert api.put(URL, json={"enabled_tools": ["list_pipelines"]}).status_code == 200
    assert api.get(OPTIONS).json()["current"]["problems"] == []


def test_a_row_with_a_bad_value_or_a_bad_shape_still_gives_the_defaults(api: TestClient) -> None:
    _store(api, {"enabled_tools": ["list_pipelines"], "max_iterations": "many"})
    assert api.get(URL).json()["enabled_tools"] == []
    _store(api, {"enabled_tools": "list_pipelines"})
    assert api.get(URL).json()["enabled_tools"] == []
    assert api.get(OPTIONS).json()["current"]["problems"] == []


def test_the_toggles_never_add_a_tool_the_settings_could_not(api: TestClient) -> None:
    reads, writes = _kinds(api)
    assert set(reads + writes) == set(setting.allowed_tools())
    assert set(writes) == set(setting.write_tools()) & set(setting.allowed_tools())
    # everything on but Allow writes off: no write tool reaches a session
    api.put(URL, json={"enabled_tools": reads + writes})
    assert set(call(api, _names)) == set(reads)
    api.put(URL, json={"allow_writes": True})
    assert set(call(api, _names)) == set(reads + writes)


def test_a_tool_that_is_off_is_not_offered_and_is_refused_when_called(
    api: TestClient, llm: FakeLlm
) -> None:
    api.put(URL, json={"enabled_tools": ["list_pipelines"]})
    llm.script = [(200, tool_call("list_comments", {}, "c1")), (200, completion("Done."))]
    done = finished(api, start(api))
    assert _offered(llm) == {"list_pipelines"}
    tools = [m for m in done.messages or [] if m.role == "tool"]
    assert [t.text for t in tools] == ["Error: there is no tool named list_comments"]


def test_every_tool_off_offers_the_model_nothing(api: TestClient, llm: FakeLlm) -> None:
    llm.script = [(200, completion("I can only talk."))]
    finished(api, start(api))
    assert _offered(llm) == set()


async def _frozen() -> dict[str, Any]:
    async with database.new_session() as db:
        return await freeze_assistant(db)


def test_a_run_keeps_the_tools_it_started_with_and_the_next_turn_takes_the_new_choice(
    api: TestClient, llm: FakeLlm
) -> None:
    api.put(URL, json={"enabled_tools": ["list_pipelines"]})
    frozen = call(api, _frozen)
    api.put(URL, json={"enabled_tools": ["list_comments"]})  # while that run is on
    names = call(api, lambda: _toolbox_names(api, frozen))
    assert names == ["list_pipelines"]
    # a finished session's next message is a new turn and reads the setting as it is then (ADR-125: one freeze per turn)
    llm.script = [(200, completion("First.")), (200, completion("Second."))]
    session_id = start(api)
    finished(api, session_id)
    api.put(URL, json={"enabled_tools": ["list_pipelines"]})
    call(api, lambda: run.send_message(api.app, session_id, "again"))  # type: ignore[arg-type]
    wait_until(lambda: len(llm.completions()), lambda n: n >= 2, 15)
    assert _offered(llm, 0) == {"list_comments"} and _offered(llm, 1) == {"list_pipelines"}


async def _toolbox_names(api: TestClient, frozen: dict[str, Any]) -> list[str]:
    return list(run.build_toolbox(api.app, frozen)._tools)  # type: ignore[arg-type]


def test_the_browser_only_can_change_the_tools(api: TestClient) -> None:
    response = api.put("/api/v1/settings/assistant", json={"enabled_tools": ["list_pipelines"]})
    assert response.status_code == 404
