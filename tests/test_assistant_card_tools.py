"""The card tools of the assistant (card #261, ADR-125 addendum): the board write tools in the channel ``assistant`` spend the write budget
of the session, a bulk call holds at most ten cards, the tools that start or stop work are not there, and the channels ``mcp`` and
``run`` stay as they were."""

from __future__ import annotations

import json
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact import database
from openartifact.agents.board_tool_names import ASSISTANT_EXCLUDED_TOOLS, BOARD_TOOLS, WRITE_TOOLS
from openartifact.app import _create_app
from openartifact.assistant import config as setting
from openartifact.assistant import session as run
from openartifact.assistant.freeze import freeze_assistant
from openartifact.assistant.limits import ASSISTANT_BULK_MAX, BULK_TOOLS
from openartifact.assistant.prompt import SYSTEM_PROMPT
from openartifact.assistant.tool import WRITE_LIMIT
from openartifact.config import Settings
from tests.agent_support import HEADERS, SECURE, FakeLlm, fake_llm, make_provider
from tests.helpers import build_pipeline

URL = "/api/settings/assistant"
MCP_HEADERS = {**HEADERS, "Accept": "application/json, text/event-stream"}
ENABLED = [
    "create_artifact",
    "update_artifact",
    "add_comment",
    "get_artifact",
    "create_graph",
    *BULK_TOOLS,
]


@pytest.fixture
def llm() -> Generator[FakeLlm, None, None]:
    with fake_llm() as server:
        yield server


@pytest.fixture
def api(migrated_settings: Settings, llm: FakeLlm) -> Generator[TestClient, None, None]:
    with TestClient(_create_app(migrated_settings.model_copy(update=SECURE)), headers=HEADERS) as c:
        provider = make_provider(c, llm)
        response = c.put(
            URL,
            json={
                "provider_id": provider["id"],
                "model": "small",
                "enabled_tools": ENABLED,
                "allow_writes": True,
            },
        )
        assert response.status_code == 200, response.text
        build_pipeline(c, stages=1)
        yield c


def call(
    api: TestClient, name: str, arguments: dict[str, Any], session_id: str = ""
) -> tuple[bool, str]:
    """A tool of the toolbox of an assistant session: (error, the text the model reads)."""

    async def work() -> tuple[bool, str]:
        async with database.new_session() as db:
            frozen = await freeze_assistant(db)
        record = await run.build_toolbox(api.app, frozen, session_id=session_id).call(  # type: ignore[arg-type]
            "c1", name, json.dumps(arguments)
        )
        return record.error, record.result

    assert api.portal is not None
    result: tuple[bool, str] = api.portal.call(work)
    return result


def mcp(api: TestClient, name: str, **arguments: Any) -> dict[str, Any]:
    response = api.post(
        "/mcp",
        headers=MCP_HEADERS,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
    )
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()["result"]
    return result


def make_cards(api: TestClient, count: int) -> list[str]:
    """Cards made over mcp (no budget of a session is spent)."""
    numbers = []
    for n in range(count):
        result = mcp(api, "create_artifact", title=f"Card {n}", pipeline="Flow")
        assert not result.get("isError"), result
        numbers.append(str(n + 1))
    return numbers


# ── the budget ───────────────────────────────────────────────────────


def test_every_board_write_call_spends_the_budget_and_the_31st_is_refused(api: TestClient) -> None:
    assert WRITE_LIMIT == 30
    for n in range(WRITE_LIMIT):
        error, text = call(api, "create_artifact", {"title": f"C{n}", "pipeline": "Flow"}, "s1")
        assert not error, (n, text)
    error, text = call(api, "create_artifact", {"title": "one more", "pipeline": "Flow"}, "s1")
    assert error and "at most 30 write calls" in text
    # a read is no write call; another session has a budget of its own
    assert not call(api, "get_artifact", {"artifact": "1"}, "s1")[0]
    assert not call(api, "create_artifact", {"title": "other", "pipeline": "Flow"}, "s2")[0]
    assert not mcp(api, "search_artifacts", query="one more")["structuredContent"]["result"]


def test_a_refused_board_call_counts_and_board_and_registry_writes_share_one_budget(
    api: TestClient,
) -> None:
    for _ in range(10):  # refused (no such card), but spent
        assert call(api, "update_artifact", {"artifact": "999", "title": "x"}, "mix")[0]
    for n in range(10):
        error, text = call(api, "create_graph", {"kind": "action", "name": f"A{n}"}, "mix")
        assert not error, text
    for n in range(10):
        assert not call(api, "create_artifact", {"title": f"M{n}", "pipeline": "Flow"}, "mix")[0]
    for name, arguments in (
        ("create_artifact", {"title": "late", "pipeline": "Flow"}),
        ("create_graph", {"kind": "action", "name": "Late"}),
        ("update_artifact", {"artifact": "999", "title": "x"}),
    ):
        error, text = call(api, name, arguments, "mix")
        assert error and "at most 30 write calls" in text, name


# ── the bulk limit ───────────────────────────────────────────────────


def test_a_bulk_call_takes_ten_cards_and_the_eleventh_is_refused_with_the_limit(
    api: TestClient,
) -> None:
    numbers = make_cards(api, 11)
    assert ASSISTANT_BULK_MAX == 10
    arguments: dict[str, Any] = {
        "set_fields": {"artifacts": numbers, "fields": {}, "dry_run": True},
        "move_artifacts": {"artifacts": numbers, "lane": "Done"},
        "archive_artifacts": {"artifacts": numbers},
        "set_parent": {"artifacts": numbers, "parent": None},
        "add_comments": {"artifacts": numbers, "text": "hi"},
    }
    assert set(arguments) == set(BULK_TOOLS)
    for name, given in arguments.items():
        error, text = call(api, name, given)
        assert error, name
        assert text == (
            "Error: at most 10 cards in one call (got 11); "
            "split the call into calls of 10 cards or fewer"
        ), name
    # ten cards pass, with the preview; nothing was changed
    error, text = call(api, "archive_artifacts", {"artifacts": numbers[:10], "dry_run": True})
    assert not error, text
    answer = json.loads(text)
    assert (answer["dry_run"], answer["ok"], answer["failed"]) == (True, 10, 0)
    assert api.get("/api/tasks/1").json()["archived_at"] is None


def test_the_mcp_channel_keeps_its_limit_of_fifty_and_its_results(api: TestClient) -> None:
    numbers = make_cards(api, 11)
    result = mcp(api, "archive_artifacts", artifacts=numbers, dry_run=True)
    assert not result.get("isError")
    body = json.loads(result["content"][0]["text"])
    assert (body["dry_run"], body["ok"], body["failed"], len(body["results"])) == (True, 11, 0, 11)
    over = mcp(api, "archive_artifacts", artifacts=[str(n) for n in range(1, 52)], dry_run=True)
    assert over["isError"] and "At most 50 cards in one call (got 51)" in json.dumps(over)
    # writes over mcp spend no budget of a session: more than the limit is fine
    for n in range(WRITE_LIMIT + 2):
        assert not mcp(api, "create_artifact", title=f"mcp {n}", pipeline="Flow").get("isError")


# ── the tools that start or stop work ────────────────────────────────


def test_the_tools_that_start_or_stop_work_are_neither_offered_nor_callable(
    api: TestClient,
) -> None:
    assert set(ASSISTANT_EXCLUDED_TOOLS) == {
        "start_processing",
        "stop_processing",
        "rerun_execution",
        "acknowledge_executions",
    }
    assert set(ASSISTANT_EXCLUDED_TOOLS) <= set(WRITE_TOOLS)
    assert set(ASSISTANT_EXCLUDED_TOOLS).isdisjoint(setting.allowed_tools())
    offered = [t["name"] for t in api.get(f"{URL}/options").json()["tools"]]
    assert set(ASSISTANT_EXCLUDED_TOOLS).isdisjoint(offered)
    for name in ASSISTANT_EXCLUDED_TOOLS:
        response = api.put(URL, json={"enabled_tools": [name]})
        assert response.status_code == 422 and name in response.text, name
        error, _ = call(api, name, {"artifact": "1"})
        assert error, name
    # a definition stored before this card that still names them gets none of them
    frozen = {"allow_writes": True, "tools": ["create_artifact", *ASSISTANT_EXCLUDED_TOOLS]}
    assert run.allowed_names(frozen) == ["create_artifact"]


def test_the_mcp_channel_still_has_the_tools_that_start_work(api: TestClient) -> None:
    assert set(ASSISTANT_EXCLUDED_TOOLS) <= set(BOARD_TOOLS)
    mcp(api, "create_artifact", title="Item", pipeline="Flow")
    result = mcp(api, "start_processing", artifact="1")
    assert not result.get("isError"), result


# ── the author and the prompt ────────────────────────────────────────


def test_the_activity_of_a_card_shows_the_assistant_after_a_create_and_an_update(
    api: TestClient,
) -> None:
    error, text = call(api, "create_artifact", {"title": "By the assistant", "pipeline": "Flow"})
    assert not error, text
    number = str(json.loads(text)["number"])
    error, text = call(api, "update_artifact", {"artifact": number, "title": "Renamed by it"})
    assert not error, text
    items = api.get(f"/api/tasks/{number}/activity").json()["items"]
    assert len(items) >= 2
    assert {(i["actor_kind"], i["actor_name"]) for i in items} == {("assistant", "Assistant")}


def test_the_prompt_holds_the_dry_run_rule_and_stays_out_of_the_settings(api: TestClient) -> None:
    text = " ".join(SYSTEM_PROMPT.split())
    assert (
        "Before you change more than three cards, first run the tool with dry_run (a preview), "
        "tell the user what would change, and only then do it." in text
    )
    assert api.put(URL, json={"system_prompt": "x"}).status_code == 422
