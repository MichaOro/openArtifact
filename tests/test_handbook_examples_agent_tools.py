"""Chapter 12 of the handbook, agent runtimes and tools: the pages ``agent-tools*`` and ``node-*-tool`` and the other nodes of the groups
*Agent tools* and *Agent MCP*.

An agent run is built through the application and answered by a fake model (a small OpenAI-compatible server that follows a script, as in
``test_agent_tools_run.py``). No test calls a real model or a real network: web pages, search services and MCP servers are stand-ins on this
machine, and a page may name a made-up address that the test then answers itself. The blocks of the pages (``json expected=NAME``,
``text expected=NAME``, ``text setting=NAME.key``) are compared with what the application really did, so a page that no longer says the truth
fails here.
"""

from __future__ import annotations

import itertools
import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from openartifact.agents import keenable, local_tools
from openartifact.agents.local_tools import build_http_tool
from openartifact.agents.tools import ToolContext
from openartifact.engine.executors import Limits
from openartifact.graph.node_types import NODE_TYPES
from tests.agent_support import FakeLlm, completion, make_agent, make_provider, put_secret
from tests.handbook_examples import Block, check_page, parse_blocks, split_front_matter
from tests.test_agent_tools_run import api, llm, run_and_step, tool_answer, tool_flow
from tests.test_sqlite_node import db

__all__ = ["api", "db", "llm"]  # the fixtures of the agent tool tests, used by name

_numbers = itertools.count(1)
HANDBOOK = Path(__file__).parent.parent / "docs" / "handbook"


def page_text(page: str) -> str:
    return split_front_matter((HANDBOOK / f"{page}.md").read_text(encoding="utf-8"))[1]


def blocks(page: str) -> list[Block]:
    return parse_blocks(page_text(page))


def block(page: str, kind: str, name: str) -> str:
    """The text of the one block of ``page`` whose info string has ``kind=name`` (``expected``, ``setting``)."""
    (found,) = [b for b in blocks(page) if b.attrs.get(kind) == name]
    return found.text.strip("\n")


def expected_json(page: str, name: str) -> Any:
    return json.loads(block(page, "expected", name))


def manifest(kind: str) -> dict[str, Any]:
    """The manifest of a node kind, with the settings by key."""
    base = Path(__file__).parent.parent / "openartifact" / "graph" / "nodes"
    found = yaml.safe_load((base / f"{kind}.yaml").read_text(encoding="utf-8"))
    shared = next(
        v
        for v in yaml.safe_load((base / "_shared.yaml").read_text(encoding="utf-8")).values()
        if isinstance(v, dict) and "max_rows" in v
    )
    found["by_key"] = {}
    for entry in found["settings"]:
        if "use" in entry:  # a shared setting, with what the node says over it
            entry = {**shared[entry["use"]], **{k: v for k, v in entry.items() if k != "use"}}
        found["by_key"][entry["key"]] = entry
    return found  # type: ignore[no-any-return]


def meta(page: str, order: int, since: str = "0.1.0") -> dict[str, Any]:
    found = check_page(HANDBOOK / f"{page}.md")
    assert (found["id"], found["order"], found["since"]) == (page, order, since)
    return found


@dataclass
class Asked:
    """One run of an agent with tools: its step, the detail of the step, the calls the model made and what the model was told."""

    step: dict[str, Any]
    read: dict[str, Any]
    calls: list[dict[str, Any]]
    offered: list[dict[str, Any]]
    sent: list[dict[str, Any]]


def ask(
    client: TestClient,
    fake: FakeLlm,
    tools: list[tuple[str, str, dict[str, Any]]],
    script: list[tuple[Any, ...]],
    *,
    prompt: str,
    status: str = "done",
    **config: Any,
) -> Asked:
    """An agent whose user prompt is ``prompt`` and that has ``tools``; the fake model answers from ``script``; the run ends in ``status``."""
    agent = make_agent(client, f"Agent {next(_numbers)}", user_prompt=prompt, inputs=[])
    pipeline = tool_flow(client, agent, tools, inputs="", **config)
    before = len(fake.completions())
    fake.script = list(script)
    step, read = run_and_step(client, pipeline, status)
    made = fake.completions()[before:]
    calls = [c for turn in (read["detail"] or {}).get("turns", []) for c in turn["tool_calls"]]
    return Asked(
        step,
        read,
        calls,
        [t["function"] for t in made[0]["json"].get("tools", [])] if made else [],
        [m["json"] for m in made],
    )


def web_page(monkeypatch: pytest.MonkeyPatch, text: str, status: int = 200, **headers: str) -> None:
    """The network of the HTTP Request tool is replaced by one answer (the guard of addresses is not: it runs before)."""

    async def exchange(method: str, url: str, *rest: Any, **kwargs: Any) -> Any:
        got = {"content-type": "text/html", **headers}
        return SimpleNamespace(status=status, text=text, headers=got, truncated=False)

    monkeypatch.setattr(local_tools, "guarded_exchange", exchange)


# ── the HTTP Request tool ────────────────────────────────────────────


def test_the_http_request_tool_page_is_what_a_run_does(
    api: TestClient, llm: FakeLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    meta("node-http-tool", 1210)
    make_provider(api, llm)
    web_page(monkeypatch, "<html><body><h1>Releases</h1><p>0.6.0 is out.</p></body></html>")
    prompt = block("node-http-tool", "setting", "http-tool.prompt")
    tool = (
        "http_tool",
        "Web page",
        {"description": block("node-http-tool", "setting", "http-tool.description")},
    )
    call = expected_json("node-http-tool", "http-tool-call")
    got = ask(
        api,
        llm,
        [tool],
        [(200, tool_answer(("c1", "Web_page", call))), (200, completion("0.6.0"))],
        prompt=prompt,
    )
    assert got.sent[0]["messages"] == [{"role": "user", "content": prompt}]
    assert got.offered == [expected_json("node-http-tool", "http-tool-offered")]
    (made,) = got.calls
    assert json.loads(made["arguments"]) == call
    assert (made["result"], made["error"]) == (
        block("node-http-tool", "expected", "http-tool-result"),
        False,
    )
    assert got.step["output"] == "0.6.0"
    assert got.step["data"]["tools"] == [
        {"node": made["node_id"], "name": "Web page", "calls": 1, "errors": 0}
    ]


def _tool(**config: Any) -> Any:
    frozen = {
        "node_id": "t1",
        "name": "Web page",
        "kind": "http_tool",
        "tool_name": "web",
        "config": config,
    }
    return build_http_tool(frozen, ToolContext({}, True, limits=Limits()))


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (
            {"url": "http://127.0.0.1:9/x"},
            "Error: The address is not allowed (private network address)",
        ),
        (
            {"url": "http://169.254.169.254/x"},
            "Error: The address is not allowed (cloud metadata address)",
        ),
        (
            {"url": "https://x.example.org/", "method": "POST"},
            "Error: this tool reads only: the method is GET or HEAD, not POST",
        ),
        ({}, "Error: the parameter url is missing"),
        ({"url": "ftp://x.example.org/"}, "Error: Only http and https addresses are allowed"),
        (
            {"url": "https://x.example.org/a/../b"},
            "Error: the path of the address may not contain '.' or '..'",
        ),
    ],
)
async def test_the_mistakes_of_the_http_request_tool_page_give_the_messages_it_shows(
    arguments: dict[str, Any], message: str
) -> None:
    shown = "(cloud metadata address)" if "metadata" in message else message
    assert shown in page_text("node-http-tool")
    assert await _tool().run(arguments) == message


async def test_a_status_outside_the_success_status_is_an_error_text_with_the_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    web_page(monkeypatch, "nothing", status=404, **{"content-type": "text/plain"})
    answer = await _tool().run({"url": "https://docs.example.org/missing"})
    assert answer.startswith(
        "Error: HTTP 404 from https://docs.example.org/missing (7 characters)\n"
    )
    assert "Error: HTTP 404 from ADDRESS (7 characters)" in page_text("node-http-tool")
    assert (
        await _tool(success_status="200-299, 404").run({"url": "https://a.example.org/"})
    ).startswith("HTTP 404")


def test_a_stored_http_tool_of_the_first_kind_has_the_message_the_page_gives() -> None:
    with pytest.raises(
        ValueError,
        match=r"^This HTTP Request tool still has settings it no longer has \(URL\)\. It now only",
    ) as raised:
        _tool(url="https://x.example.org/")
    lead = "This HTTP Request tool still has settings it no longer has (URL)."
    assert str(raised.value).startswith(lead) and f"Tool Web page: {lead}" in page_text(
        "node-http-tool"
    )


async def test_the_page_states_the_limits_of_the_http_request_tool() -> None:
    text = page_text("node-http-tool")
    # the most of Max characters is the content length, a size the user sets (ADR-178), 100000 by default
    assert "500 to the content length, default 12000" in text and "1 to 120, default 30" in text
    setting = next(s for s in NODE_TYPES["http_tool"].settings if s.key == "max_chars")
    assert (setting.minimum, setting.maximum, setting.default) == (500, 100000, 12000)
    answer = await _tool().run({"url": "http://127.0.0.1:9/x", "method": "head"})
    assert answer.startswith("Error: The address")


# ── the Execute Command tool ─────────────────────────────────────────

CODE_PAGE = "node-code-tool"


def code_tool_config(**more: Any) -> dict[str, Any]:
    return {
        "tool_name": "add",
        "description": "Adds two whole numbers.",
        "language": "python",
        "code": block(CODE_PAGE, "setting", "code-tool.code"),
        "parameters": "a: first number\nb: second number",
        **more,
    }


def test_the_execute_command_tool_page_is_what_a_run_does(api: TestClient, llm: FakeLlm) -> None:
    meta(CODE_PAGE, 1220)
    make_provider(api, llm)
    prompt = block(CODE_PAGE, "setting", "code-tool.prompt")
    call = expected_json(CODE_PAGE, "code-tool-call")
    failing = {"a": "two", "b": "3"}
    got = ask(
        api,
        llm,
        [("code_tool", "Adder", code_tool_config())],
        [
            (200, tool_answer(("c1", "add", call))),
            (200, tool_answer(("c2", "add", failing))),
            (200, completion("5")),
        ],
        prompt=prompt,
    )
    assert got.offered == [expected_json(CODE_PAGE, "code-tool-offered")]
    first, second = got.calls
    assert (first["result"], first["error"]) == (
        block(CODE_PAGE, "expected", "code-tool-result"),
        False,
    )
    assert json.loads(first["arguments"]) == call
    assert (second["result"], second["error"]) == (
        block(CODE_PAGE, "expected", "code-tool-failure"),
        True,
    )
    assert got.step["output"] == "5" and got.step["data"]["tools"][0]["errors"] == 1


async def test_the_code_tool_is_held_back_in_a_dry_run_unless_it_is_read_only() -> None:
    from openartifact.agents.tools import ToolboxError, open_toolbox
    from openartifact.engine.context import NodeIndex, RunContext, RunView

    view = RunView(RunContext({"vars": {}}), NodeIndex())

    def frozen(**more: Any) -> dict[str, Any]:
        return {
            "kind": "code_tool",
            "name": "Adder",
            "node_id": "n1",
            "tool_name": "add",
            "config": code_tool_config(**more),
        }

    text = page_text(CODE_PAGE)
    held = "Dry run: add was not executed, it changes something. Go on as if it had worked."
    assert held in text
    async with open_toolbox(
        [frozen()], ToolContext({}, False, limits=Limits(), view=view, dry_run=True)
    ) as box:
        assert (await box.call("c", "add", '{"a": "2", "b": "3"}')).result == held
    async with open_toolbox(
        [frozen(read_only=True)], ToolContext({}, False, limits=Limits(), view=view, dry_run=True)
    ) as box:
        assert (await box.call("c", "add", '{"a": "2", "b": "3"}')).result == "5"
    async with open_toolbox(
        [frozen(timeout_seconds=1, code="import time\ntime.sleep(5)")],
        ToolContext({}, False, limits=Limits(), view=view),
    ) as box:
        slept = await box.call("c", "add", "{}")
    assert slept.result == "Error: Timeout after 1 s" and "`Error: Timeout after 30 s`" in text
    async with open_toolbox([frozen()], ToolContext({}, False, limits=Limits(), view=view)) as box:
        assert (await box.call("c", "add", "x")).result == "Error: the arguments are not valid JSON"
        crash = await box.call("c", "add", "{}")
    assert (
        crash.error
        and crash.result.startswith("Error: Exit code 1\n[stderr]\nTraceback")
        and "KeyError" in crash.result
    )
    for limits, message in (
        (
            {"code_nodes_enabled": False},
            "Execute Command nodes are switched off on this instance: set OPENARTIFACT_CODE_NODES_ENABLED=true in the environment and restart to switch them on",
        ),
        (
            {"code_blocked_in_open_mode": True},
            "Execute Command nodes need OPENARTIFACT_API_TOKEN: the application is open without it",
        ),
    ):
        with pytest.raises(ToolboxError) as refused:
            async with open_toolbox(
                [frozen()],
                ToolContext({}, False, limits=Limits(**limits), view=view),  # type: ignore[arg-type]
            ):
                pass
        assert str(refused.value) == f"Tool Adder: {message}" and f"`Tool Adder: {message}`" in text
    network = "This node asks for network access, which the instance does not allow (OPENARTIFACT_CODE_NETWORK_ALLOWED)"
    with pytest.raises(ToolboxError) as asked_net:
        async with open_toolbox(
            [frozen(network=True)], ToolContext({}, False, limits=Limits(), view=view)
        ):
            pass
    assert str(asked_net.value) == f"Tool Adder: {network}" and f"`Tool Adder: {network}`" in text


def test_the_limits_of_the_execute_command_tool_page_follow_the_manifest() -> None:
    found = manifest("code_tool")
    timeout = found["by_key"]["timeout_seconds"]
    assert (timeout["minimum"], timeout["maximum"], timeout["default"]) == (1, 600, 30)
    assert "1 to 600, default 30" in page_text(CODE_PAGE)
    assert (found["label"], found["menu"]["group"]) == ("Execute Command Tool", "Agent tools")


# ── the Postgres tool ────────────────────────────────────────────────

PG_PAGE = "node-postgres-tool"
PG_URL = "postgresql://reader:pw@db.example.org:5432/tickets"
PG_DESCRIPTION = "Lists the tickets that have a status: id and title, oldest first."


def pg_config(**more: Any) -> dict[str, Any]:
    return {
        "tool_name": "tickets_by_status",
        "description": PG_DESCRIPTION,
        "secret": "TICKETS_DB",
        "query": block(PG_PAGE, "setting", "postgres-tool.query"),
        "parameters": block(PG_PAGE, "setting", "postgres-tool.parameters"),
        **more,
    }


def test_the_postgres_tool_page_is_what_a_run_does(
    api: TestClient, llm: FakeLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openartifact.engine.postgres_runner import QueryResult

    meta(PG_PAGE, 1230)
    make_provider(api, llm)
    put_secret(api, "TICKETS_DB", PG_URL)
    seen: list[dict[str, Any]] = []
    rows = json.loads(block(PG_PAGE, "expected", "postgres-tool-result"))["rows"]

    async def run_query(url: str, query: str, values: list[str], **options: Any) -> Any:
        seen.append({"url": url, "query": query, "values": values, **options})
        return QueryResult(["id", "title"], rows, len(rows), False)

    monkeypatch.setattr(local_tools, "run_query", run_query)
    call = expected_json(PG_PAGE, "postgres-tool-call")
    got = ask(
        api,
        llm,
        [("postgres_tool", "Tickets", pg_config())],
        [
            (200, tool_answer(("c1", "tickets_by_status", call))),
            (200, completion("1 Login is broken\n2 Search is slow")),
        ],
        prompt=block(PG_PAGE, "setting", "postgres-tool.prompt"),
    )
    assert got.offered == [expected_json(PG_PAGE, "postgres-tool-offered")]
    (made,) = got.calls
    assert (
        json.loads(made["result"]) == expected_json(PG_PAGE, "postgres-tool-result")
        and not made["error"]
    )
    (query,) = seen
    assert (query["url"], query["query"], query["values"]) == (
        PG_URL,
        block(PG_PAGE, "setting", "postgres-tool.query"),
        ["open"],
    )
    assert (query["allow_write"], query["max_rows"], query["max_bytes"]) == (
        False,
        100,
        4 * 100_000
        - local_tools.ANSWER_ENVELOPE_BYTES
        - 2 * 100,  # the result limit of the agent (100000 characters), less the rest of the answer
    )
    assert PG_URL not in json.dumps(got.read) and PG_URL not in json.dumps(got.sent)


async def test_the_messages_of_the_postgres_tool_page_are_the_ones_the_tool_gives(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from openartifact.agents.tools import ToolboxError, open_toolbox
    from openartifact.engine.context import NodeIndex, RunContext, RunView
    from openartifact.engine.postgres_runner import PostgresError

    text = page_text(PG_PAGE)
    view = RunView(RunContext({"vars": {}}), NodeIndex())

    def frozen(**more: Any) -> dict[str, Any]:
        config = {**pg_config(), **more}
        return {
            "kind": "postgres_tool",
            "name": "Tickets",
            "node_id": "n1",
            "tool_name": "tickets_by_status",
            "config": config,
        }

    def context(secrets: dict[str, str] | None = None, **more: Any) -> ToolContext:
        return ToolContext(
            {"TICKETS_DB": PG_URL} if secrets is None else secrets,
            False,
            limits=Limits(),
            view=view,
            **more,
        )

    for config, secrets, message in (
        ({"secret": ""}, None, "No secret with the connection URL is set"),
        ({}, {}, "The secret TICKETS_DB is not available"),
        ({"query": ""}, None, "The query is empty"),
        ({"parameters": ""}, None, "The query uses $1 but no value is given"),
    ):
        with pytest.raises(ToolboxError) as refused:
            async with open_toolbox([frozen(**config)], context(secrets)):
                pass
        assert (
            str(refused.value) == f"Tool Tickets: {message}"
            and f"`Tool Tickets: {message}`" in text
        )

    reasons = [
        "Timeout after 30 s",
        "25006: cannot execute UPDATE in a read-only transaction (the node is read-only: turn on 'Allow changes' to write)",
        '42P01: relation "nothing" does not exist',
        "x",
    ]

    async def failing(*args: Any, **options: Any) -> Any:
        raise PostgresError(queue.pop(0))

    queue = list(reasons)
    monkeypatch.setattr(local_tools, "run_query", failing)
    async with open_toolbox([frozen()], context()) as box:
        first = await box.call("c1", "tickets_by_status", "{}")
        second = await box.call("c2", "tickets_by_status", '{"status": "open"}')
        third = await box.call("c3", "tickets_by_status", '{"status": "open"}')
        fourth = await box.call("c3b", "tickets_by_status", '{"status": "open"}')
    assert (
        first.result == "Error: the parameter status is missing"
        and "`Error: the parameter status is missing`" in text
    )
    assert [c.result for c in (second, third, fourth)] == [f"Error: {r}" for r in reasons[:3]]
    assert all(c.error for c in (second, third, fourth))
    for shown in reasons[:3]:
        assert f"`Error: {shown}`" in text
    held = "Dry run: tickets_by_status was not executed, it changes something. Go on as if it had worked."
    assert held in text
    async with open_toolbox([frozen(allow_write=True)], context(dry_run=True)) as box:
        assert (await box.call("c4", "tickets_by_status", '{"status": "open"}')).result == held
    async with open_toolbox([frozen()], context(dry_run=True)) as box:
        assert (
            await box.call("c5", "tickets_by_status", '{"status": "open"}')
        ).result != held  # it reads: the dry run runs it


def test_the_postgres_tool_page_follows_the_manifest() -> None:
    found = manifest("postgres_tool")
    assert (found["label"], found["menu"]["group"], found["effect"]) == (
        "Postgres Tool",
        "Agent tools",
        {"default": "read", "flag": "allow_write", "flag_true": "write"},
    )
    rows = found["by_key"]["max_rows"]
    assert (rows["minimum"], rows["maximum"], rows["default"]) == (1, 1000, 100)
    assert (
        "1 to 1000, default 100" in page_text(PG_PAGE) and local_tools.ANSWER_ENVELOPE_BYTES == 256
    )


# ── the SQLite tool ──────────────────────────────────────────────────

SQLITE_PAGE = "node-sqlite-tool"


async def test_the_sqlite_tool_page_is_what_the_tool_gives(db: Path, api: TestClient) -> None:
    from openartifact.agents.tools import ToolboxError, open_toolbox
    from openartifact.engine.context import NodeIndex, RunContext, RunView
    from openartifact.engine.sqlite_runner import application_source

    meta(SQLITE_PAGE, 1240)
    text = page_text(SQLITE_PAGE)
    limits = Limits(data_sources={"app": application_source(db)})
    view = RunView(RunContext({"vars": {}}), NodeIndex())

    def frozen(query: str, **more: Any) -> dict[str, Any]:
        config = {
            "query": query,
            "parameters": block(SQLITE_PAGE, "setting", "sqlite-tool.parameters"),
            "description": "Tells how many steps a run has done. Give the id of the run.",
            **more,
        }
        return {
            "kind": "sqlite_tool",
            "name": "Runs",
            "node_id": "n1",
            "tool_name": "steps_done",
            "config": config,
        }

    asked = block(SQLITE_PAGE, "setting", "sqlite-tool.query")
    async with open_toolbox(
        [frozen(asked)], ToolContext({}, False, limits=limits, view=view)
    ) as box:
        assert [s["function"] for s in box.schemas()] == [
            expected_json(SQLITE_PAGE, "sqlite-tool-offered")
        ]
        made = await box.call(
            "c1", "steps_done", json.dumps(expected_json(SQLITE_PAGE, "sqlite-tool-call"))
        )
        missing = await box.call("c2", "steps_done", "{}")
    assert (json.loads(made.result), made.error) == (
        expected_json(SQLITE_PAGE, "sqlite-tool-result"),
        False,
    )
    assert missing.result == "Error: the parameter run is missing"
    for query, message in (
        (
            "SELECT title FROM tasks",
            "Error: Not allowed here: tasks cannot be read or done by this node (read-only, only the listed views)",
        ),
        ("SELECT 1; SELECT 2", "Error: One statement only"),
        (
            "UPDATE v_guard_lanes SET title = 'x'",
            "Error: The statement failed (cannot modify v_guard_lanes because it is a view)",
        ),
    ):
        async with open_toolbox(
            [frozen(query)], ToolContext({}, False, limits=limits, view=view)
        ) as box:
            refused = await box.call("c3", "steps_done", '{"run": "e1"}')
        assert (refused.result, refused.error) == (message, True) and f"`{message}`" in text
    assert "`Error: the parameter run is missing`" in text
    with pytest.raises(ToolboxError) as empty:
        async with open_toolbox([frozen("")], ToolContext({}, False, limits=limits, view=view)):
            pass
    assert (
        str(empty.value) == "Tool Runs: The query is empty"
        and "`Tool Runs: The query is empty`" in text
    )


def test_the_sqlite_tool_is_for_guard_actions_and_reads(api: TestClient) -> None:
    from tests.helpers import graph_url, node, post

    found = manifest("sqlite_tool")
    assert (found["purposes"], found["effect"], found["menu"]["group"]) == (
        ["guard"],
        {"default": "read"},
        "Agent tools",
    )
    plain = post(api, "/api/actions", name="Plain")
    refused = api.post(f"{graph_url(plain)}/nodes", json={"kind": "sqlite_tool"})
    assert (
        refused.status_code == 422
        and refused.json()["detail"] == "A SQLite Tool can only be used in a guard action"
    )
    assert "`A SQLite Tool can only be used in a guard action`" in page_text(SQLITE_PAGE)
    judge = post(api, "/api/actions", name="Judge", purpose="guard")
    assert node(api, judge, "sqlite_tool")["kind"] == "sqlite_tool"
    assert "1 to 1000, default 100" in page_text(
        SQLITE_PAGE
    ) and "1 to 120, default 30" in page_text(SQLITE_PAGE)


# ── Keenable Search ──────────────────────────────────────────────────

KEENABLE_PAGE = "node-keenable-search"


def keenable_service(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """The Keenable service answers in its documented shape, without a network; every request it got is kept."""
    import ipaddress

    from openartifact.engine import http_runner

    got: list[dict[str, Any]] = []
    real = http_runner._exchange
    real_vetted = http_runner.vetted_addresses

    async def exchange(method: str, url: str, scheme: str, host: str, *rest: Any) -> Any:
        if host != "api.keenable.ai":
            return await real(method, url, scheme, host, *rest)
        headers, body = rest[1], rest[2]
        got.append({"url": url, "headers": dict(headers), "body": json.loads(body)})
        if "/search" in url:
            data: dict[str, Any] = {
                "query": "q",
                "mode": "pro",
                "results": [
                    {
                        "title": "AI news",
                        "url": "https://news.example.org/ai",
                        "snippet": "text",
                        "published_at": "2026-11-30T16:47:07Z",
                    }
                ],
            }
        else:
            data = {
                "results": [
                    {
                        "url": "https://news.example.org/ai/",
                        "title": "AI news",
                        "content": "full page",
                    }
                ]
            }
        return SimpleNamespace(status=200, text=json.dumps(data), headers={}, truncated=False)

    async def vetted(host: str, port: int, allow_private: bool) -> list[Any]:
        if host != "api.keenable.ai":
            return await real_vetted(host, port, allow_private)
        return [ipaddress.ip_address("93.184.216.34")]  # no name lookup in a test

    monkeypatch.setattr(http_runner, "_exchange", exchange)
    monkeypatch.setattr(http_runner, "vetted_addresses", vetted)
    return got


def test_the_keenable_page_is_what_a_run_does(
    api: TestClient, llm: FakeLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    meta(KEENABLE_PAGE, 1250, "0.2.0")
    make_provider(api, llm)
    service = keenable_service(monkeypatch)
    search, read = (
        expected_json(KEENABLE_PAGE, "keenable-search-call"),
        expected_json(KEENABLE_PAGE, "keenable-read-call"),
    )
    got = ask(
        api,
        llm,
        [("keenable_search", "Keenable Search", {"parameters": "", "timeout_seconds": 5})],
        [
            (200, tool_answer(("c1", "Keenable_Search", read))),
            (200, tool_answer(("c2", "Keenable_Search", search))),
            (200, tool_answer(("c3", "Keenable_Search", read))),
            (200, completion("AI news, 2026-11-30")),
        ],
        prompt=block(KEENABLE_PAGE, "setting", "keenable.prompt"),
    )
    assert got.offered == [expected_json(KEENABLE_PAGE, "keenable-offered")]
    blocked, searched, opened = got.calls
    assert blocked["error"] and blocked["result"].startswith(
        'Error: read is blocked for "https://news.example.org/ai"'
    )
    assert (searched["result"], searched["error"]) == (
        block(KEENABLE_PAGE, "expected", "keenable-search-result"),
        False,
    )
    assert (opened["result"], opened["error"]) == (
        block(KEENABLE_PAGE, "expected", "keenable-read-result"),
        False,
    )
    assert [r["url"] for r in service] == [
        "https://api.keenable.ai/v1/search/public",
        "https://api.keenable.ai/v1/fetch/public",
    ]  # no key: the keyless endpoints
    assert service[0]["body"]["published_after"] == "7d"


async def test_the_messages_of_the_keenable_page_are_the_ones_the_tool_gives() -> None:
    from openartifact.agents.tools import ToolboxError, open_toolbox

    text = page_text(KEENABLE_PAGE)
    frozen = {
        "kind": "keenable_search",
        "name": "Keenable Search",
        "node_id": "n1",
        "tool_name": "Keenable_Search",
        "config": {},
    }
    async with open_toolbox([frozen], ToolContext({}, False, limits=Limits())) as box:
        for arguments, message in (
            (
                {"mode": "read", "url": "https://x.example.org/a"},
                'Error: read is blocked for "https://x.example.org/a"; only addresses that a search of this run returned may be read',
            ),
            (
                {"mode": "find"},
                'Error: mode must be "search" or "read", got "find". Call again with mode "search" and a query, or mode "read" and a url from a search result',
            ),
            ({"mode": "search"}, "Error: query is required for search"),
            ({"mode": "read"}, "Error: url is required for read"),
            (
                {"mode": "search", "query": "x", "recency": "hour"},
                'Error: recency must be one of day, week, month, year, got "hour"',
            ),
        ):
            made = await box.call("c", "Keenable_Search", json.dumps(arguments))
            assert (made.result, made.error) == (message, True) and f"`{message}`" in text
    gone = {**frozen, "config": {"secret": "KEENABLE_KEY"}}
    with pytest.raises(ToolboxError) as refused:
        async with open_toolbox([gone], ToolContext({}, False, limits=Limits())):
            pass
    message = "Tool Keenable Search: The credential KEENABLE_KEY is not available"
    assert str(refused.value) == message and f"`{message}`" in text
    found = manifest("keenable_search")
    assert (
        found["by_key"]["max_results"]["maximum"],
        found["by_key"]["max_results"]["default"],
    ) == (10, 5)
    assert (
        "1 to 10, default 5" in text and "50000 characters" in text and keenable.PAGE_CHARS == 50000
    )


# ── the Hand Over tool ───────────────────────────────────────────────

HANDOVER_PAGE = "node-handover-tool"


def handover_run(
    client: TestClient, fake: FakeLlm, script: list[tuple[Any, ...]]
) -> dict[str, Any]:
    """trigger -> agent "Ask" (with the Hand Over tool "Verdict") -> Edit Fields "Use" -> Output, with the settings of the page."""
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
    )

    agent = make_agent(
        client, user_prompt=block(HANDOVER_PAGE, "setting", "handover.prompt"), inputs=[]
    )
    action = post(client, "/api/actions", name="Answer")
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    ask_node = node(client, action, "agent", name="Ask", config={"agent_id": agent["id"]})
    tool = node(
        client,
        action,
        "handover_tool",
        name="Verdict",
        config={
            "tool_name": "report",
            "fields": json.loads(block(HANDOVER_PAGE, "setting", "handover.fields")),
        },
        x=100,
        y=300,
    )
    use = node(
        client,
        action,
        "set",
        name="Use",
        config={"fields": "line = " + block(HANDOVER_PAGE, "setting", "handover.line")},
    )
    connect(client, action, trigger, "out", ask_node, "in")
    connect(client, action, tool, "tool", ask_node, "tools")
    connect(client, action, ask_node, "pass", use, "in")
    connect(client, action, use, "pass", output, "pass")
    pipeline = build_pipeline(client, stages=1)
    link(client, pipeline, pipeline["stages"][0][1], action)
    task = make_task(client)
    fake.script = list(script)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    done = wait_for_run(client, task, "done", timeout=30)
    base = f"/api/tasks/{task['id']}/executions/{done['execution_id']}"
    step = next(s for s in done["node_results"] if s["kind"] == "agent")
    return {
        "context": client.get(base).json()["context"],
        "step": step,
        "read": client.get(f"{base}/steps/{step['id']}").json(),
        "offered": [t["function"] for t in fake.completions()[0]["json"]["tools"]],
    }


def test_the_hand_over_page_is_what_a_run_does(api: TestClient, llm: FakeLlm) -> None:
    meta(HANDOVER_PAGE, 1260)
    make_provider(api, llm)
    first, second = (
        expected_json(HANDOVER_PAGE, "handover-first-call"),
        expected_json(HANDOVER_PAGE, "handover-second-call"),
    )
    found = handover_run(
        api,
        llm,
        [
            (200, tool_answer(("c1", "report", first))),
            (200, tool_answer(("c2", "report", second))),
            (200, completion("Handed over.")),
        ],
    )
    assert found["offered"] == [expected_json(HANDOVER_PAGE, "handover-offered")]
    refused, accepted = [c for t in found["read"]["detail"]["turns"] for c in t["tool_calls"]]
    assert (refused["result"], refused["error"]) == (
        block(HANDOVER_PAGE, "expected", "handover-first-result"),
        True,
    )
    assert (accepted["result"], accepted["error"]) == ("handed over", False)
    assert found["context"]["nodes"]["Verdict"]["data"] == second
    assert found["step"]["data"]["handovers"] == {"Verdict": second}
    assert found["context"]["vars"] == {"line": block(HANDOVER_PAGE, "expected", "handover-line")}


async def test_the_messages_of_the_hand_over_page_are_the_ones_the_tool_gives() -> None:
    from openartifact.agents.tools import ToolboxError, open_toolbox

    text = page_text(HANDOVER_PAGE)
    fields = json.loads(block(HANDOVER_PAGE, "setting", "handover.fields"))
    scored = [*fields, {"name": "score", "type": "number"}]

    def frozen(listed: list[dict[str, Any]], **more: Any) -> dict[str, Any]:
        return {
            "kind": "handover_tool",
            "name": "Verdict",
            "node_id": "n1",
            "tool_name": "report",
            "config": {"fields": listed, **more},
        }

    tail = ". Call the tool again with a corrected document."
    async with open_toolbox(
        [frozen(scored, max_bytes=1024)], ToolContext({}, False, limits=Limits())
    ) as box:
        cases = (
            ('{"reasons": ["a"]}', "'verdict' is required"),
            (
                '{"verdict": "approve", "extra": 1}',
                "unknown field 'extra' (the fields are: verdict, reasons, score)",
            ),
            ('{"verdict": "approve", "score": "high"}', "'score' must be a number"),
        )
        # the page names the fields of its example: verdict and reasons
        assert "unknown field 'extra' (the fields are: verdict, reasons)" in text
        for arguments, problem in cases:
            made = await box.call("c", "report", arguments)
            assert (
                made.error
                and made.result.startswith("Error: the document was not accepted: ")
                and made.result.endswith(tail)
            )
            if problem:
                assert made.result == f"Error: the document was not accepted: {problem}{tail}"
        assert (
            "`Error: the document was not accepted: 'verdict' is required. Call the tool again with a corrected document.`"
            in text
        )
        assert "'score' must be a number" in text
        assert (
            "the document is 20000 bytes, more than the limit of 16384 bytes, also with its long texts left in files"
            in text
        )
        # a long text or list is a file of the tool node, never refused for its size (ADR-142, second pass)
        long = await box.call(
            "c", "report", '{"verdict": "approve", "reasons": ["' + "x" * 2000 + '"]}'
        )
        assert not long.error and long.result == "handed over"
        assert "answer_FIELD.md" in text and "never refused for its size and never cut" in text
    many = [{"name": f"f{n}", "type": "text"} for n in range(30)]
    async with open_toolbox(
        [frozen(many, max_bytes=1024)], ToolContext({}, False, limits=Limits())
    ) as box:
        large = await box.call("c", "report", json.dumps({f"f{n}": "x" * 40 for n in range(30)}))
        assert large.error and re.search(
            r"the document is \d+ bytes, more than the limit of 1024 bytes, also with its long texts left in files",
            large.result,
        )
    with pytest.raises(ToolboxError) as empty:
        async with open_toolbox([frozen([])], ToolContext({}, False, limits=Limits())):
            pass
    message = "Tool Verdict: No fields are defined: the model would have nothing to hand over"
    assert str(empty.value) == message and f"`{message}`" in text
    found = manifest("handover_tool")
    size = found["by_key"]["max_bytes"]
    assert (size["minimum"], size["maximum"], size["default"]) == (1024, 65536, 16384)
    assert (
        found["by_key"]["description"]["default"] in text
        and "1 KiB to 64 KiB" in text
        and "default 16 KiB" in text
    )


# ── MCP Client ───────────────────────────────────────────────────────

MCP_PAGE = "node-mcp-tool"


def test_the_mcp_client_page_is_what_a_run_does(api: TestClient, llm: FakeLlm) -> None:
    from tests.mcp_support import CALLS, TOKEN, mcp_server

    meta(MCP_PAGE, 1270)
    make_provider(api, llm)
    put_secret(api, block(MCP_PAGE, "setting", "mcp.secret"), TOKEN)
    with mcp_server() as local:
        config = {
            "url": block(MCP_PAGE, "setting", "mcp.url").replace(
                "https://tracker.example.org/mcp", local
            ),
            "secret": block(MCP_PAGE, "setting", "mcp.secret"),
            "allow_private": True,
            "read_only": True,
            "description": "The issues of our tracker.",
        }
        call = expected_json(MCP_PAGE, "mcp-call")
        got = ask(
            api,
            llm,
            [("mcp_tool", "Tracker", config)],
            [
                (200, tool_answer(("c1", "get_issue", call))),
                (200, tool_answer(("c2", "create_issue", {"title": "x"}))),
                (200, completion("Login is broken")),
            ],
            prompt=block(MCP_PAGE, "setting", "mcp.prompt"),
        )
        assert [(t["name"], t["description"]) for t in got.offered] == [
            (o["name"], o["description"]) for o in expected_json(MCP_PAGE, "mcp-offered")
        ]
        assert "The issues of our tracker." not in json.dumps(
            got.sent
        )  # the description of the node is not sent
        read, tried = got.calls
        assert (read["result"], read["error"]) == (
            block(MCP_PAGE, "expected", "mcp-result"),
            False,
        )
        assert (tried["result"], tried["error"]) == (
            block(MCP_PAGE, "expected", "mcp-held-back"),
            True,
        )
        assert ("get_issue", call) in CALLS and all(name != "create_issue" for name, _ in CALLS)
        assert TOKEN not in json.dumps(got.read)


def test_the_messages_of_the_mcp_client_page_are_the_ones_a_run_gives(
    api: TestClient, llm: FakeLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openartifact.agents import mcp_client
    from tests.mcp_support import TOKEN, mcp_server

    async def no_pause(seconds: float) -> None:
        """A refused connection is tried again after 33 s of pauses (9c825747): the tries are made, the pauses are not waited for."""

    monkeypatch.setattr(mcp_client, "_sleep", no_pause)

    text = page_text(MCP_PAGE)
    make_provider(api, llm)
    put_secret(api, "TRACKER_TOKEN", TOKEN)
    put_secret(api, "WRONG_TOKEN", "not-the-token")

    def fails(config: dict[str, Any]) -> str:
        got = ask(
            api, llm, [("mcp_tool", "Tracker", config)], [], prompt="Read issue 7.", status="failed"
        )
        return str(got.step["reason"])

    with mcp_server() as local:
        base = {"url": local, "secret": "TRACKER_TOKEN", "allow_private": True}
        reasons = [
            fails({**base, "url": ""}),
            fails({**base, "secret": "WRONG_TOKEN"}),
            fails({**base, "allow_private": False}),
            fails({**base, "url": "http://127.0.0.1:9/mcp"}),
            fails({**base, "url": "http://127.0.0.1:9/mcp", "allow_private": True}),
        ]
        noted = ask(
            api,
            llm,
            [
                (
                    "mcp_tool",
                    "Tracker",
                    {**base, "tools_mode": "selected", "tool_names": "get_issue\nnothing"},
                )
            ],
            [(200, completion("ok"))],
            prompt="Read issue 7.",
        )
        offered_all = ask(
            api,
            llm,
            [("mcp_tool", "Tracker", base)],
            [(200, tool_answer(("c1", "explode", {}))), (200, completion("ok"))],
            prompt="Read issue 7.",
        )
    assert reasons[:2] == [
        "Tool Tracker: The MCP Client has no endpoint",
        "Tool Tracker: The MCP server refused the token (HTTP 401)",
    ]
    assert reasons[2] == "Tool Tracker: The address is not allowed (private network address)"
    assert (
        reasons[4]
        == "Tool Tracker: The MCP server could not be reached (the connection failed); tried again 4 times"
    )  # a refused connection is tried again before the node fails (9c825747)
    for reason in (reasons[0], reasons[1], reasons[2], reasons[4]):
        assert f"`{reason}`" in text
    assert noted.step["reason"] == "Note: Tool Tracker: the server has no tool named nothing"
    assert "`Note: Tool Tracker: the server has no tool named nothing`" in text
    assert [o["name"] for o in offered_all.offered] == [
        "get_issue",
        "list_issues",
        "create_issue",
        "explode",
    ]
    assert (
        offered_all.calls[0]["result"] == "Error: Error executing tool explode"
        and "`Error: Error executing tool explode`" in text
    )
    from tests.helpers import graph_url, node, post

    action = post(api, "/api/actions", name="Endpoint")
    client_node = node(api, action, "mcp_tool", name="Tracker")
    refused = api.patch(
        f"{graph_url(action)}/nodes/{client_node['id']}",
        json={"config": {"url": "ftp://x.example.org"}},
    )
    assert (
        refused.status_code == 422
        and refused.json()["detail"] == "The address must be an http or https URL with a host"
    )
    assert "`The address must be an http or https URL with a host`" in text


async def test_a_tool_that_the_server_does_not_call_read_only_is_held_in_a_dry_run() -> None:
    from openartifact.agents.tools import open_toolbox
    from tests.mcp_support import TOKEN, mcp_server

    with mcp_server() as local:
        frozen = {
            "kind": "mcp_tool",
            "name": "Tracker",
            "node_id": "n1",
            "tool_name": "",
            "config": {"url": local, "secret": "T", "allow_private": True},
        }
        async with open_toolbox(
            [frozen], ToolContext({"T": TOKEN}, True, limits=Limits(), dry_run=True)
        ) as box:
            read = await box.call("c1", "get_issue", '{"number": 7}')
            held = await box.call("c2", "create_issue", '{"title": "x"}')
    assert read.result == "Issue 7: Login is broken"
    assert (
        held.result
        == "Dry run: create_issue was not executed, it changes something. Go on as if it had worked."
    )
    assert (
        "`Dry run: NAME was not executed, it changes something. Go on as if it had worked.`"
        in page_text(MCP_PAGE)
    )
    timeout = manifest("mcp_tool")["by_key"]["timeout_seconds"]
    assert (timeout["minimum"], timeout["maximum"], timeout["default"]) == (
        1,
        300,
        60,
    ) and "1 to 300, default 60" in page_text(MCP_PAGE)


# ── GitHub MCP ───────────────────────────────────────────────────────

GITHUB_PAGE = "node-github-tool"


def test_the_github_mcp_page_is_what_a_run_does(
    api: TestClient, llm: FakeLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openartifact.agents import tools as tools_module
    from tests.mcp_support import CALLS, READONLY_HEADERS, TOKEN, mcp_server

    meta(GITHUB_PAGE, 1280)
    make_provider(api, llm)
    put_secret(api, "GITHUB_TOKEN", TOKEN)
    prompt = block(GITHUB_PAGE, "setting", "github-tool.prompt")
    names = block(GITHUB_PAGE, "setting", "github-tool.tool_names")
    call = expected_json(GITHUB_PAGE, "github-tool-call")
    with mcp_server() as local:
        monkeypatch.setattr(tools_module, "GITHUB_MCP_URL", local)
        config = {"secret": "GITHUB_TOKEN", "tools_mode": "selected", "tool_names": names}
        READONLY_HEADERS.clear()
        read = ask(
            api,
            llm,
            [("github_tool", "Hub", config)],
            [(200, tool_answer(("c1", "get_issue", call))), (200, completion("Login is broken"))],
            prompt=prompt,
        )
        assert [o["name"] for o in read.offered] == expected_json(
            GITHUB_PAGE, "github-tool-offered-read"
        )
        assert set(READONLY_HEADERS) == {"true"}, "the connection is held to reading"
        (made,) = read.calls
        assert (made["result"], made["error"]) == (
            block(GITHUB_PAGE, "expected", "github-tool-result"),
            False,
        )
        assert read.step["reason"] == block(GITHUB_PAGE, "expected", "github-tool-note")
        assert ("get_issue", call) in CALLS and TOKEN not in json.dumps(read.read)
        READONLY_HEADERS.clear()
        write = ask(
            api,
            llm,
            [("github_tool", "Hub", {**config, "allow_write": True})],
            [(200, tool_answer(("c1", "create_issue", {"title": "x"}))), (200, completion("ok"))],
            prompt=prompt,
        )
        assert [o["name"] for o in write.offered] == expected_json(
            GITHUB_PAGE, "github-tool-offered-write"
        )
        assert write.calls[0]["result"] == "Created #3" and write.step["reason"] is None
        assert READONLY_HEADERS == []
        missing = ask(
            api,
            llm,
            [("github_tool", "Hub", {**config, "tool_names": "get_isue"})],
            [(200, completion("ok"))],
            prompt=prompt,
        )
        assert missing.step["reason"] == "Note: Tool Hub: the server has no tool named get_isue"
        wrong = ask(
            api,
            llm,
            [("github_tool", "Hub", {**config, "secret": "NOT_STORED"})],
            [],
            prompt=prompt,
            status="failed",
        )
        assert wrong.step["reason"] == "Secret NOT_STORED does not exist"
        assert "`Secret GITHUB_TOKEN does not exist`" in page_text(GITHUB_PAGE)
    text = page_text(GITHUB_PAGE)
    for shown in (
        "Tool Hub: create_issue not offered (it changes something and Allow writes is off)",
        "Tool Hub: the server has no tool named get_isue",
        "Error: there is no tool named create_issue",
    ):
        assert shown in text


def test_the_github_mcp_page_reads_the_repository_binds_it_and_keeps_the_budget(
    api: TestClient, llm: FakeLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openartifact.agents import github_scope
    from openartifact.agents import tools as tools_module
    from tests.mcp_support import CALLS, TOKEN, mcp_server

    make_provider(api, llm)
    put_secret(api, "GITHUB_TOKEN", TOKEN)
    monkeypatch.setattr(github_scope, "BUDGET", github_scope.Budget(lambda: 1000.0))
    prompt = "Read the README of the repository."
    # the stand-in is GitHub's server: without this a read of a file would be answered from a copy downloaded from github.com (ADR-166)
    base = {
        "secret": "GITHUB_TOKEN",
        "tools_mode": "selected",
        "tool_names": "get_file_contents",
        "local_copy": False,
    }
    with mcp_server(github=True) as local:
        monkeypatch.setattr(tools_module, "GITHUB_MCP_URL", local)
        CALLS.clear()
        written = ask(
            api,
            llm,
            [("github_tool", "Hub", base)],
            [
                (
                    200,
                    tool_answer(
                        (
                            "c1",
                            "get_file_contents",
                            expected_json(GITHUB_PAGE, "github-tool-split-call"),
                        )
                    ),
                ),
                (200, completion("ok")),
            ],
            prompt=prompt,
        )
        assert written.calls[0]["result"] == block(
            GITHUB_PAGE, "expected", "github-tool-split-result"
        )
        assert CALLS == [
            (
                "get_file_contents",
                {"owner": "MichaOro", "repo": "openArtifact", "path": "README.md"},
            )
        ]
        bound = ask(
            api,
            llm,
            [
                (
                    "github_tool",
                    "Hub",
                    {**base, "repository": block(GITHUB_PAGE, "setting", "github-tool.repository")},
                )
            ],
            [
                (200, tool_answer(("c1", "get_file_contents", {"path": "README.md"}))),
                (200, completion("ok")),
            ],
            prompt=prompt,
        )
        (offered,) = bound.offered
        assert list(offered["parameters"]["properties"]) == expected_json(
            GITHUB_PAGE, "github-tool-bound-parameters"
        )
        assert bound.calls[0]["result"] == "MichaOro/openArtifact:README.md"
        searching = ask(
            api,
            llm,
            [
                (
                    "github_tool",
                    "Hub",
                    {**base, "tool_names": "search_code", "search_code_per_minute": 1},
                )
            ],
            [
                (
                    200,
                    tool_answer(
                        ("c1", "search_code", {"query": "x"}), ("c2", "search_code", {"query": "y"})
                    ),
                ),
                (200, completion("ok")),
            ],
            prompt=prompt,
        )
        first, second = searching.calls
        assert (first["result"], second["result"]) == (
            "code for x",
            block(GITHUB_PAGE, "expected", "github-tool-budget"),
        )
        assert not second["error"], "the step counts the sentence as no failed call"
    text = page_text(GITHUB_PAGE)
    for shown in (
        "Read as owner MichaOro, repo openArtifact.",
        "The repository MichaOro/nothing was not found, or the token cannot see it.",
        "Search budget used up, available again in 38 s.",
        "find_files",
    ):
        assert shown in text
    # the page of the local copy shows the sentences a run gives when it reads from GitHub instead (ADR-166)
    copy_text = page_text("node-github-tool-copy")
    for shown in (
        "Read from GitHub, not from a local copy:",
        "This search cannot be run: a regular expression that is not valid",
        "The ref nope was not found in the repository MichaOro/openArtifact.",
    ):
        assert shown in copy_text


def test_the_github_mcp_page_follows_the_manifest(
    api: TestClient, llm: FakeLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openartifact.agents import tools as tools_module
    from tests.mcp_support import TOKEN, mcp_server

    found = manifest("github_tool")
    assert (found["label"], found["menu"]["group"], found["effect"]) == (
        "GitHub MCP",
        "Agent MCP",
        {"default": "read", "flag": "allow_write", "flag_true": "mixed"},
    )
    assert found["by_key"]["secret"]["credential_types"] == ["github_pat"]
    assert found["by_key"]["allow_write"]["default"] is False
    assert (
        tools_module.GITHUB_MCP_URL == "https://api.githubcopilot.com/mcp/"
        and tools_module.GITHUB_MCP_URL in page_text(GITHUB_PAGE)
    )
    timeout = found["by_key"]["timeout_seconds"]
    assert (timeout["minimum"], timeout["maximum"], timeout["default"]) == (
        1,
        300,
        60,
    ) and "1 to 300, default 60" in page_text(GITHUB_PAGE)
    from openartifact.agents import github_scope

    for key, default in (("search_code_per_minute", 6), ("search_per_minute", 20)):
        budget = found["by_key"][key]
        assert (budget["default"], budget["minimum"], budget["maximum"], budget["level"]) == (
            default,
            1,
            600,
            "advanced",
        )
    assert (github_scope.CODE_PER_MINUTE, github_scope.SEARCH_PER_MINUTE) == (6, 20)
    assert "1 to 600, default 6 and 20" in page_text(GITHUB_PAGE)
    assert {found["by_key"][k]["default"] for k in ("owner", "repository")} == {""}
    make_provider(api, llm)
    put_secret(api, "WRONG", "not-the-token")
    with mcp_server() as local:
        monkeypatch.setattr(tools_module, "GITHUB_MCP_URL", local)
        refused = ask(
            api,
            llm,
            [("github_tool", "Hub", {"secret": "WRONG"})],
            [],
            prompt="Read issue 7.",
            status="failed",
        )
    assert refused.step["reason"] == "Tool Hub: The MCP server refused the token (HTTP 401)"
    assert "`Tool Hub: The MCP server refused the token (HTTP 401)`" in page_text(GITHUB_PAGE)
    assert TOKEN not in json.dumps(refused.step)


# ── OpenArtifact MCP ─────────────────────────────────────────────────

BOARD_PAGE = "node-openartifact-tool"


def section_tools(page: str, heading: str) -> list[str]:
    """The tool names in backticks under the heading ``### heading`` of the page (up to the next heading)."""
    body = page_text(page).split(f"### {heading}\n", 1)[1]
    body = re.split(r"\n#{2,3} ", body, maxsplit=1)[0]
    return re.findall(r"`([a-z]+(?:_[a-z]+)+)`", body)


def test_the_openartifact_mcp_page_is_what_a_run_does(api: TestClient, llm: FakeLlm) -> None:
    from tests.helpers import post

    meta(BOARD_PAGE, 1290)
    make_provider(api, llm)
    card = post(
        api, "/api/tasks", title="Release plan", body="Check the open issues.", status="backlog"
    )
    assert card["number"] == 1, "the page says the card is number 1"
    names = block(BOARD_PAGE, "setting", "openartifact-tool.tool_names")
    call = expected_json(BOARD_PAGE, "openartifact-tool-call")
    got = ask(
        api,
        llm,
        [
            (
                "openartifact_tool",
                "Board",
                {"allow_write": True, "tools_mode": "selected", "tool_names": names},
            )
        ],
        [
            (200, tool_answer(("c1", "get_artifact", {"artifact": "1"}))),
            (200, tool_answer(("c2", "add_comment", call))),
            (200, tool_answer(("c3", "add_comment", {"artifact": "999", "text": "x"}))),
            (200, completion("Done.")),
        ],
        prompt=block(BOARD_PAGE, "setting", "openartifact-tool.prompt"),
    )
    assert [o["name"] for o in got.offered] == expected_json(
        BOARD_PAGE, "openartifact-tool-offered"
    )
    read, written, unknown = got.calls
    assert json.loads(read["result"])["title"] == "Release plan"
    comments = api.get(f"/api/tasks/{card['id']}/comments").json()
    assert [{k: c[k] for k in ("author", "author_kind", "body")} for c in comments] == [
        expected_json(BOARD_PAGE, "openartifact-tool-comment")
    ]
    assert not written["error"] and (unknown["result"], unknown["error"]) == (
        block(BOARD_PAGE, "expected", "openartifact-tool-unknown"),
        True,
    )
    assert got.step["reason"] is None


def test_the_openartifact_mcp_page_lists_the_tools_the_application_has(
    api: TestClient, llm: FakeLlm
) -> None:
    from openartifact.agents.board_tool_names import BOARD_TOOLS, WRITE_TOOLS
    from tests.helpers import graph_url, node, post

    reads, writes = (
        section_tools(BOARD_PAGE, "The tools that read"),
        section_tools(BOARD_PAGE, "The tools that change something"),
    )
    assert set(reads) == set(BOARD_TOOLS) - set(WRITE_TOOLS) and len(reads) == len(set(reads))
    assert set(writes) == set(WRITE_TOOLS)
    text = page_text(BOARD_PAGE)
    action = post(api, "/api/actions", name="Board tools")
    board = node(api, action, "openartifact_tool", name="Board")
    refused = api.patch(
        f"{graph_url(action)}/nodes/{board['id']}",
        json={"config": {"tools_mode": "selected", "tool_names": "get_artefact"}},
    )
    assert refused.status_code == 422 and refused.json()["detail"].startswith(
        "'get_artefact' is not a tool. The tools: list_pipelines, "
    )
    assert "`'get_artefact' is not a tool. The tools: ...`" in text


async def test_the_messages_of_the_openartifact_mcp_page_are_the_ones_a_run_gives(
    api: TestClient, llm: FakeLlm
) -> None:
    from openartifact.agents.tools import ToolboxError, open_toolbox

    text = page_text(BOARD_PAGE)
    frozen = {
        "kind": "openartifact_tool",
        "name": "Board",
        "node_id": "n1",
        "tool_name": "",
        "config": {"tools_mode": "selected", "tool_names": "get_artifact"},
    }
    with pytest.raises(ToolboxError) as nowhere:
        async with open_toolbox([frozen], ToolContext({}, False, limits=Limits())):
            pass
    assert (
        str(nowhere.value) == "Tool Board: the board tools are not available here"
        and "`Tool Board: the board tools are not available here`" in text
    )
    make_provider(api, llm)
    got = ask(
        api,
        llm,
        [
            (
                "openartifact_tool",
                "Board",
                {"tools_mode": "selected", "tool_names": "get_artifact\nadd_comment"},
            )
        ],
        [
            (200, tool_answer(("c1", "add_comment", {"artifact": "1", "text": "x"}))),
            (200, completion("ok")),
        ],
        prompt="Comment on card 1.",
    )
    assert got.calls[0]["result"] == "Error: there is no tool named add_comment"
    assert (
        got.step["reason"]
        == "Note: Tool Board: add_comment not offered (it changes something and Allow writes is off)"
    )
    from openartifact.agents.board_toolbox import board_tools

    stored = {"config": {"tools_mode": "selected", "tool_names": "get_artefact"}}
    assert board_tools(stored, object(), prefix="Board", label="Board") == (
        [],
        ["Tool Board: no tool named get_artefact"],
    )
    for shown in (
        "Note: Tool Board: add_comment not offered (it changes something and Allow writes is off)",
        "Note: Tool Board: no tool named get_artefact",
        "Error: there is no tool named add_comment",
    ):
        assert f"`{shown}`" in text


# ── Tavily Search ────────────────────────────────────────────────────

TAVILY_PAGE = "node-tavily-tool"
TAVILY_KEY = "tvly-test-key-0123456789"


@contextmanager
def tavily_stand_in() -> Iterator[tuple[str, list[dict[str, Any]]]]:
    """A stand-in for Tavily's hosted MCP server with one short answer; yields its address and the arguments of every tool call it got."""
    import socket
    import threading
    import time

    import uvicorn
    from mcp.server import MCPServer

    arguments: list[dict[str, Any]] = []
    mcp = MCPServer("Test Tavily")

    @mcp.tool()
    def tavily_search(
        query: str, topic: str = "general", time_range: str | None = None, max_results: int = 10
    ) -> str:
        """Search the web."""
        return "1. Release notes 0.6.0 (https://example.org/releases)"

    @mcp.tool()
    def tavily_extract(urls: list[str], format: str = "markdown") -> str:
        """Read pages."""
        return "Page text of " + ", ".join(urls)

    @mcp.tool()
    def tavily_crawl(url: str) -> str:
        """Crawl a site."""
        return "crawled"

    app = mcp.streamable_http_app(stateless_http=True, json_response=True, host="0.0.0.0")

    async def guarded(scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            headers = dict(scope.get("headers") or [])
            if headers.get(b"authorization") != f"Bearer {TAVILY_KEY}".encode():
                await send(
                    {
                        "type": "http.response.start",
                        "status": 401,
                        "headers": [(b"content-type", b"text/plain")],
                    }
                )
                await send({"type": "http.response.body", "body": b"unauthorized"})
                return
            chunks: list[bytes] = []

            async def spy() -> Any:
                message = await receive()
                chunks.append(message.get("body", b""))
                return message

            await app(scope, spy, send)
            try:
                body = json.loads(b"".join(chunks))
            except ValueError:
                return
            if isinstance(body, dict) and body.get("method") == "tools/call":
                arguments.append(body["params"]["arguments"])
            return
        await app(scope, receive, send)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(guarded, host="127.0.0.1", port=port, log_level="warning", lifespan="on")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.02)
    try:
        yield f"http://127.0.0.1:{port}/mcp", arguments
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def test_the_tavily_page_is_what_a_run_does(
    api: TestClient, llm: FakeLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataclasses import replace

    from openartifact.agents import search_tools
    from openartifact.models import NodeKind

    meta(TAVILY_PAGE, 1295)
    make_provider(api, llm)
    put_secret(api, "TAVILY", TAVILY_KEY)
    call = expected_json(TAVILY_PAGE, "tavily-call")
    with tavily_stand_in() as (url, arguments):
        monkeypatch.setitem(
            search_tools.PROVIDERS, NodeKind.TAVILY_TOOL, replace(search_tools.TAVILY, url=url)
        )
        got = ask(
            api,
            llm,
            [
                (
                    "tavily_tool",
                    "Web search",
                    {"secret": "TAVILY", "max_results": 3, "time_range": "week"},
                )
            ],
            [
                (200, tool_answer(("c1", "tavily_search", call))),
                (200, tool_answer(("c2", "tavily_search", {"query": "x", "depth": "deep"}))),
                (200, tool_answer(("c3", "tavily_extract", {}))),
                (
                    200,
                    tool_answer(("c4", "tavily_extract", {"urls": ["https://a.example.org"] * 6})),
                ),
                (200, completion("https://example.org/releases")),
            ],
            prompt=block(TAVILY_PAGE, "setting", "tavily.prompt"),
        )
    assert [o["name"] for o in got.offered] == expected_json(TAVILY_PAGE, "tavily-offered")
    assert arguments[0] == expected_json(TAVILY_PAGE, "tavily-sent")
    searched, unknown, nothing, many = got.calls
    assert (searched["result"], searched["error"]) == (
        block(TAVILY_PAGE, "expected", "tavily-result"),
        False,
    )
    search_schema = got.offered[0]["parameters"]["properties"]
    assert search_schema["max_results"]["maximum"] == 3 and set(search_schema) <= set(
        search_tools.TAVILY.tools[0].allowed
    )
    text = page_text(TAVILY_PAGE)
    allowed = ", ".join(search_tools.TAVILY.tools[0].allowed)
    for result, message in (
        (unknown, f"Error: the argument depth is not available in this tool (it takes: {allowed})"),
        (nothing, "Error: urls must be a list of page addresses"),
        (many, "Error: at most 5 pages in one call (got 6)"),
    ):
        assert (result["result"], result["error"]) == (message, True) and f"`{message}`" in text
    assert TAVILY_KEY not in json.dumps(got.read) and TAVILY_KEY not in json.dumps(got.sent)


async def test_the_start_messages_of_the_tavily_page_are_the_ones_a_run_gives(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from dataclasses import replace

    from openartifact.agents import search_tools
    from openartifact.agents.tools import ToolboxError, open_toolbox
    from openartifact.models import NodeKind

    text = page_text(TAVILY_PAGE)
    frozen = {
        "kind": "tavily_tool",
        "name": "Web search",
        "node_id": "n1",
        "tool_name": "",
        "config": {"secret": "TAVILY"},
    }
    with pytest.raises(ToolboxError) as nothing:
        async with open_toolbox([frozen], ToolContext({}, True, limits=Limits())):
            pass
    message = "Tool Web search: no credential is chosen, or its value is not available"
    assert str(nothing.value) == message and f"`{message}`" in text
    with tavily_stand_in() as (url, _):
        monkeypatch.setitem(
            search_tools.PROVIDERS, NodeKind.TAVILY_TOOL, replace(search_tools.TAVILY, url=url)
        )
        with pytest.raises(ToolboxError) as refused:
            async with open_toolbox(
                [frozen], ToolContext({"TAVILY": "wrong"}, True, limits=Limits())
            ):
                pass
        reading_only = replace(search_tools.TAVILY, url=url, tools=(search_tools.TAVILY.tools[1],))
        monkeypatch.setitem(search_tools.PROVIDERS, NodeKind.TAVILY_TOOL, reading_only)
        async with open_toolbox(
            [frozen], ToolContext({"TAVILY": TAVILY_KEY}, True, limits=Limits())
        ) as box:
            assert box.notes == ["Tool Web search: the server has no search tool"]
    assert str(refused.value) == "Tool Web search: The MCP server refused the token (HTTP 401)"
    assert "`Note: Tool Web search: the server has no search tool`" in text
    assert "`Tool Web search: The MCP server refused the token (HTTP 401)`" in text
    found = manifest("tavily_tool")
    assert (found["label"], found["menu"]["group"]) == ("Tavily Search", "Agent MCP")
    assert found["by_key"]["secret"]["credential_types"] == ["tavily_api_key"]
    results, size, timeout = (
        found["by_key"]["max_results"],
        found["by_key"]["size_limit"],
        found["by_key"]["timeout_seconds"],
    )
    assert (
        results["maximum"],
        results["default"],
        size["minimum"],
        size["maximum"],
        size["default"],
        timeout["maximum"],
        timeout["default"],
    ) == (20, 5, 1024, 409600, 8192, 300, 60)
    assert (
        "`[cut: the result is longer than the size limit of this tool]`" in text
        and search_tools.CUT_NOTE.strip() in text
    )
    assert (
        "1 to 20, default 5" in text
        and "1 KiB to 400 KiB, default 8 KiB" in text
        and "1 to 300, default 60" in text
        and search_tools.MAX_PAGES == 5
    )


@pytest.fixture(autouse=True)
def _issue_text_of_the_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    """The stand-in MCP server answers what the pages print (a page may not carry a hash sign before digits), so a page shows the real
    answer of the run and the test compares it unchanged."""
    from tests import mcp_support

    monkeypatch.setattr(mcp_support, "ISSUE_TEXT", "Issue {number}: Login is broken")


# ── what the agent sees and how often it may call ────────────────────

CALLS_PAGE = "agent-tools-calls"


def test_the_calls_page_example_is_what_a_run_does(
    api: TestClient, llm: FakeLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    meta(CALLS_PAGE, 1202)
    make_provider(api, llm)
    web_page(monkeypatch, "<p>hello</p>")
    good = {"url": "https://docs.example.org/a"}
    got = ask(
        api,
        llm,
        [
            ("http_tool", "Docs", {"tool_name": "page", "description": "Reads a page."}),
            ("http_tool", "News", {"tool_name": "page", "description": "Reads a page."}),
        ],
        [
            (
                200,
                tool_answer(
                    ("c1", "Docs_page", good),
                    ("c2", "Docs_page", {"url": "${var.x}"}),
                    ("c3", "nope", {}),
                ),
            ),
            (200, completion("They say hello.")),
        ],
        prompt=block(CALLS_PAGE, "setting", "calls.prompt"),
    )
    assert [o["name"] for o in got.offered] == expected_json(CALLS_PAGE, "calls-names")
    first, second, third = got.calls
    assert [c["id"] for c in got.calls] == ["c1", "c2", "c3"] and not first["error"]
    assert (second["result"], second["error"]) == (
        block(CALLS_PAGE, "expected", "calls-unresolved"),
        True,
    )
    assert (third["result"], third["error"]) == (
        block(CALLS_PAGE, "expected", "calls-missing"),
        True,
    )
    used = [{k: u[k] for k in ("name", "calls", "errors")} for u in got.step["data"]["tools"]]
    assert used == expected_json(CALLS_PAGE, "calls-used")
    answers = [m for m in got.sent[1]["messages"] if m["role"] == "tool"]
    assert [m["tool_call_id"] for m in answers] == ["c1", "c2", "c3"], (
        "the calls ran in the order given and were answered so"
    )
    assert got.step["output"] == "They say hello."


async def test_the_failures_every_tool_can_give_are_the_ones_the_calls_page_lists() -> None:
    from openartifact.agents import loop
    from openartifact.agents.tools import CUT_NOTE, Tool, Toolbox

    text = page_text(CALLS_PAGE)

    async def broken(arguments: dict[str, Any]) -> str:
        raise RuntimeError("boom")

    async def slow(arguments: dict[str, Any]) -> str:
        import asyncio

        await asyncio.sleep(5)
        return "late"

    async def loud(arguments: dict[str, Any]) -> str:
        return "the key is SECRET-VALUE " + "y" * 20000

    box = Toolbox(
        [
            Tool("boom", "Breaks.", {"type": "object"}, broken, writes=False),
            Tool("slow", "Is slow.", {"type": "object"}, slow, writes=False),
            Tool("loud", "Shows a secret.", {"type": "object"}, loud, writes=False),
        ],
        mask=lambda t: t.replace("SECRET-VALUE", "***"),
    )
    expected = {
        ("nope", "{}"): "Error: there is no tool named nope",
        ("boom", "x"): "Error: the arguments are not valid JSON",
        ("boom", "[1]"): "Error: the arguments are not a JSON object",
        ("boom", "{}"): "Error: the tool failed (RuntimeError: boom)",
    }
    for (name, arguments), message in expected.items():
        made = await box.call("c", name, arguments)
        assert (made.result, made.error) == (message, True) and f"`{message}`" in text
    timed = await box.call_within("c", "slow", "{}", 0.05)
    assert timed.result == "Error: the tool slow did not answer within 1 s" and timed.error
    assert (
        "`Error: the tool NAME did not answer within 300 s`" in text
        and loop.TOOL_CALL_SECONDS == 300
    )
    big = await box.call("c", "loud", "{}")
    assert (
        big.result.startswith("the key is *** yyy")
        and big.result.endswith(CUT_NOTE)
        and f"`{CUT_NOTE.strip()}`" in text
    )


def test_the_figures_of_the_calls_page_are_the_ones_of_the_code() -> None:
    from openartifact.agents import loop
    from openartifact.agents.schemas import (
        AGENT_TOOL_RESULT_DEFAULT,
        ITERATIONS_DEFAULT,
        ITERATIONS_MAX,
        ITERATIONS_MIN,
    )
    from openartifact.agents.tool_config import check_tool_name, default_tool_name

    text = page_text(CALLS_PAGE)
    assert (
        (ITERATIONS_DEFAULT, ITERATIONS_MIN, ITERATIONS_MAX) == (100, 1, 500)
        and "at most 100 requests" in text
        and "1 to 500" in text
    )
    assert (
        loop.REPEAT_HINT_AFTER == 3
        and loop.STALL_AFTER == 8
        and "third time" in text
        and "eight times" in text
    )
    assert (
        loop.REPEAT_NOTE.format(count=3) in text
        and AGENT_TOOL_RESULT_DEFAULT == 100000
        and "100000 characters" in text
    )
    assert (
        default_tool_name("Web page") == "Web_page"
        and "the node `Web page` is the tool `Web_page`" in text
    )
    with pytest.raises(ValueError, match="letters, digits, _ and - only"):
        check_tool_name("a b")
    assert (HANDBOOK / "agents-and-prompts.md").read_text(encoding="utf-8").count(
        "Limits and cost"
    ) >= 1
    english = json.loads(
        (Path(__file__).parent.parent / "openartifact" / "i18n" / "locales" / "en.json").read_text(
            encoding="utf-8"
        )
    )
    for key in ("tool_calls", "turn", "tool", "arguments", "result", "took"):
        assert f"**{english[f'agents.view.{key}']}**" in text, key
    assert (
        english["execution.flow_view.tool_calls.one"],
        english["execution.flow_view.tool_calls_failed"],
    ) == ("{count} call", "{calls}, {errors} failed")


# ── reading and writing tools ────────────────────────────────────────

WRITES_PAGE = "agent-tools-writes"
EFFECTS = {
    "HTTP Request": ("http_tool", "read", None),
    "Execute Command Tool": ("code_tool", "write", ("read_only", "read")),
    "Postgres Tool": ("postgres_tool", "read", ("allow_write", "write")),
    "SQLite Tool": ("sqlite_tool", "read", None),
    "Keenable Search": ("keenable_search", "read", None),
    "Hand Over Tool": ("handover_tool", "none", None),
    "MCP Client": ("mcp_tool", "mixed", ("read_only", "read")),
    "GitHub MCP": ("github_tool", "read", ("allow_write", "mixed")),
    "OpenArtifact MCP": ("openartifact_tool", "read", ("allow_write", "mixed")),
    "Tavily Search": ("tavily_tool", "read", None),
}


def test_the_table_of_effects_is_what_the_manifests_and_the_dry_run_say() -> None:
    from openartifact.graph.effects import effect_of

    text = page_text(WRITES_PAGE)
    rows = {
        cells[0].strip("* "): cells
        for cells in (
            [c.strip() for c in line.strip().strip("|").split("|")]
            for line in text.splitlines()
            if line.startswith("| **")
        )
    }
    assert set(rows) == set(EFFECTS)
    for label, (kind, default, flag) in EFFECTS.items():
        found = manifest(kind)
        assert found["effect"]["default"] == default, kind
        assert rows[label][1] == f"`{default}`", label
        if flag is None:
            assert "flag" not in found["effect"] and rows[label][2] == "none", label
            assert effect_of(kind, {}) == default
        else:
            key, true_effect = flag
            assert (found["effect"]["flag"], found["effect"]["flag_true"]) == (key, true_effect), (
                kind
            )
            assert f"(`{key}`" in rows[label][2] and rows[label][2].endswith(f"`{true_effect}`"), (
                label
            )
            assert effect_of(kind, {key: True}) == true_effect and effect_of(kind, {}) == default
        assert found["label"] == label


def test_what_a_tool_builder_says_about_writing_follows_the_table() -> None:
    from openartifact.agents.local_tools import (
        build_code_tool,
        build_handover_tool,
        build_keenable_search_tool,
        build_postgres_tool,
        build_sqlite_tool,
    )
    from openartifact.engine.context import NodeIndex, RunContext, RunView
    from openartifact.engine.sqlite_runner import DataSource

    view = RunView(RunContext({"vars": {}}), NodeIndex())
    context = ToolContext(
        {"DB": PG_URL},
        False,
        limits=Limits(data_sources={"app": DataSource("app", "App", Path("x.db"), frozenset())}),
        view=view,
    )

    def frozen(kind: str, **config: Any) -> dict[str, Any]:
        return {"kind": kind, "name": "T", "node_id": "n1", "tool_name": "t", "config": config}

    code = {"code": "print(1)"}
    assert build_code_tool(frozen("code_tool", **code), context).writes is True
    assert build_code_tool(frozen("code_tool", **code, read_only=True), context).writes is False
    pg = {"secret": "DB", "query": "SELECT 1"}
    assert build_postgres_tool(frozen("postgres_tool", **pg), context).writes is False
    assert (
        build_postgres_tool(frozen("postgres_tool", **pg, allow_write=True), context).writes is True
    )
    assert build_sqlite_tool(frozen("sqlite_tool", query="SELECT 1"), context).writes is False
    assert build_keenable_search_tool(frozen("keenable_search"), context).writes is False
    fields = [{"name": "a", "type": "text"}]
    assert build_handover_tool(frozen("handover_tool", fields=fields), context).writes is False
    assert _tool().writes is False


def test_the_dry_run_and_the_note_of_the_writes_page_are_the_texts_of_the_application() -> None:
    from openartifact.agents.board_toolbox import board_tools
    from openartifact.agents.tools import Tool, Toolbox

    text = page_text(WRITES_PAGE)
    held = block(WRITES_PAGE, "expected", "writes-dry")

    async def run(arguments: dict[str, Any]) -> str:
        raise AssertionError("a dry run does not call a tool that writes")

    import asyncio

    box = Toolbox(
        [Tool("add_comment", "Adds.", {"type": "object"}, run, writes=True)], dry_run=True
    )
    assert asyncio.run(box.call("c", "add_comment", "{}")).result == held
    assert held in (HANDBOOK / "agents-and-prompts.md").read_text(encoding="utf-8")
    note = block(WRITES_PAGE, "expected", "writes-note")
    frozen = {"config": {"tools_mode": "selected", "tool_names": "add_comment"}}
    assert board_tools(frozen, object(), prefix="Board", label="Board") == (
        [],
        [note.removeprefix("Note: ")],
    )
    assert "There is no tool named" not in text and "`Error: there is no tool named NAME`" in text


# ── agent runtimes ───────────────────────────────────────────────────

RUNTIME_PAGE = "agent-tools-runtime"
EXTERNAL_PAGE = "agent-tools-runtime-external"
ENGLISH = json.loads(
    (Path(__file__).parent.parent / "openartifact" / "i18n" / "locales" / "en.json").read_text(
        encoding="utf-8"
    )
)


def test_the_runtime_page_names_the_runtimes_the_settings_and_the_environment_of_the_code() -> None:
    from openartifact.agents import runtimes
    from openartifact.config import Settings

    meta(RUNTIME_PAGE, 1207)
    text = page_text(RUNTIME_PAGE)
    assert runtimes.RUNTIMES == ("internal", "claude_code", "opencode")
    assert (
        ENGLISH["agents.runtime.internal"] == "OpenArtifact (internal)"
        and runtimes.LABELS["claude_code"] == "Claude Code"
    )
    for key, label in runtimes.LABELS.items():
        shown = ENGLISH["agents.runtime.internal"] if key == "internal" else label
        assert f"| **{shown}** | `{key}` |" in text
    assert (
        ENGLISH["common.runtime_and_limits"] == "Runtime & Limits"
        and "**Runtime & Limits**" in text
    )
    assert f"section **{ENGLISH['agents.runtime.title']}**" in text
    names = {n for n in re.findall(r"`OPENARTIFACT_([A-Z_]+)`", text)}
    assert names == {
        "CODE_NODES_ENABLED",
        "API_TOKEN",
        "CODE_RUNTIME",
        "CODE_NETWORK_ALLOWED",
        "LLM_ALLOW_PRIVATE_NETWORKS",
        "HTTP_ALLOW_PRIVATE_NETWORKS",
    }
    fields = Settings.model_fields
    for name in names - {"API_TOKEN"}:
        assert name.lower() in fields, name
    assert (
        fields["code_nodes_enabled"].default is False
        and fields["code_runtime"].default == "sandbox"
    )
    assert "api_token" in fields and "Off by default" in text and "(the default)" in text


def test_the_settings_and_figures_of_the_external_runtime_page_are_the_ones_of_the_code() -> None:
    from openartifact.agents import runtimes
    from openartifact.agents.external import opencode
    from openartifact.config import Settings
    from openartifact.runtime.runner import RunnerSettings

    meta(EXTERNAL_PAGE, 1208)
    text = page_text(EXTERNAL_PAGE)
    for key in (*runtimes.EXTERNAL_ONLY, "model", "runtime"):
        assert f"`{key}`" in text, key
    labels = {
        "ext_provider": "provider",
        "ext_secret": "model_secret",
        "ext_gateway": "gateway",
        "push": "push",
        "git_secret": "git_secret",
        "max_turns": "max_turns",
        "timeout_seconds": "timeout_seconds",
        "bare": "bare",
        "repo": "repo",
        "base": "base",
        "branch": "branch",
        "branch_missing": "branch_missing",
        "target": "target",
        "bring_in": "bring_in",
    }
    ENGLISH["agents.runtime.provider"] = ENGLISH["common.provider"]
    assert set(labels) == set(runtimes.EXTERNAL_ONLY)
    for key, name in labels.items():
        assert f"**{ENGLISH[f'agents.runtime.{name}']}**" in text, key
    assert (runtimes.DEFAULT_MAX_TURNS, runtimes.MAX_TURNS_MIN, runtimes.MAX_TURNS_MAX) == (
        20,
        1,
        200,
    ) and "1 to 200, default 20" in text
    assert (runtimes.DEFAULT_TIMEOUT_SECONDS, runtimes.TIMEOUT_MIN, runtimes.TIMEOUT_MAX) == (
        900,
        1,
        3600,
    ) and "1 to 3600 seconds, default 900" in text
    assert runtimes.DEFAULT_BASE == "main" and "(default `main`)" in text
    # ADR-116, update of 2026-12-13: the last provider of each runtime is the one of the operator's own gateway
    assert list(runtimes.PROVIDERS["claude_code"]) == ["anthropic", "anthropic-bearer"] and list(
        runtimes.PROVIDERS["opencode"]
    ) == [*opencode.KEY_VARIABLES, "openai-compatible"]
    assert (
        "Claude Code: `anthropic` or `anthropic-bearer`. OpenCode: `opencode` (free models without a key), "
        "`openrouter`, `anthropic`, `openai` or `openai-compatible`."
    ) in text
    assert RunnerSettings().agent_timeout_max_seconds == 1800 and "1800 seconds" in text
    assert RunnerSettings().max_parallel == 4 and "2048 MiB" in text
    assert Settings.model_fields["external_agents_network_allowed"].default is False
    for name in (
        "EXTERNAL_AGENTS_NETWORK_ALLOWED",
        "EXTERNAL_CLAUDE_CODE_VERSION",
        "EXTERNAL_OPENCODE_VERSION",
    ):
        assert f"`OPENARTIFACT_{name}" in text and name.lower() in Settings.model_fields
    for key in ("state_not_installed", "state_up_to_date", "install", "update_to", "back_to"):
        assert ENGLISH[f"settings.runtimes.{key}"].split("{")[0].strip() in text, key
    assert (
        "Settings, Personal, Runtimes" in text
        and ENGLISH["settings.personal_page.tab_runtimes"] == "Runtimes"
    )


def test_the_messages_of_the_external_runtime_page_are_the_ones_the_application_gives() -> None:
    from openartifact.agents import runtimes
    from openartifact.agents.external.management import not_installed_message
    from openartifact.agents.freeze import tools_problem
    from openartifact.engine.external_runner import NO_RUNNER

    text = page_text(EXTERNAL_PAGE)
    assert block(EXTERNAL_PAGE, "expected", "external-no-runner") == NO_RUNNER
    assert tools_problem({"runtime": "claude_code", "tools": [{"kind": "http_tool"}]}) == block(
        EXTERNAL_PAGE, "expected", "external-tools"
    )
    assert not_installed_message("claude-code") == block(
        EXTERNAL_PAGE, "expected", "external-not-installed"
    )
    saved = runtimes.runtime_problems(
        {"runtime": "claude_code", "max_iterations": 5, "ext_provider": "openai"}
    )
    assert saved == [
        "max_iterations is a setting of the internal runtime and does not apply to Claude Code: leave it empty",
        "The provider openai is not available for Claude Code (one of anthropic, anthropic-bearer)",
    ]
    published = runtimes.runtime_problems(
        {
            "runtime": "claude_code",
            "ext_provider": "anthropic",
            "push": True,
            "repo": "https://github.com/acme/tool",
        },
        complete=True,
    )
    assert (
        "A run that pushes needs a git credential (git_secret): choose it or switch pushing off"
        in published
    )
    assert "Name the secret that holds the model key" in published
    pushing = runtimes.runtime_problems(
        {"runtime": "claude_code", "ext_provider": "anthropic"}, complete=True
    )
    assert (
        "A run that pushes needs a repository: set the repository or switch pushing off" in pushing
    )
    for shown in (*saved, *published[:2], pushing[0]):
        assert shown in text
    assert (
        "The repository REPOSITORY resolved to an empty text: the card has no value for it" in text
    )
    from openartifact.agents.external.token_host import withheld_message

    assert withheld_message("https://api.github.com").replace("github.com", "HOST") in text


def test_a_coding_agent_cannot_run_without_a_runner_and_takes_no_tool_nodes(
    api: TestClient, llm: FakeLlm
) -> None:
    from openartifact.engine.external_runner import dry_run_text
    from tests.helpers import make_task, post, wait_for_run

    make_provider(api, llm)
    put_secret(api, "ANTHROPIC_KEY", "sk-ant-test-key")
    draft = {
        "user_prompt": "Fix the typo in README.md",
        "inputs": [],
        "runtime": "claude_code",
        "ext_provider": "anthropic",
        "model": "sonnet",
        "ext_secret": "ANTHROPIC_KEY",
        "push": False,
    }
    created = api.post("/api/agents", json={"name": "Coder", "draft": draft})
    assert created.status_code == 201, created.text
    agent = api.post(f"/api/agents/{created.json()['id']}/publish").json()["agent"]
    plain = tool_flow(api, agent, [], inputs="")
    step, _ = run_and_step(api, plain, "failed")
    assert (step["reason"], step["error_kind"]) == (
        block(EXTERNAL_PAGE, "expected", "external-no-runner"),
        "unavailable",
    )
    with_tool = tool_flow(api, agent, [("http_tool", "Web", {})], inputs="")
    step, _ = run_and_step(api, with_tool, "failed")
    assert (step["reason"], step["error_kind"]) == (
        block(EXTERNAL_PAGE, "expected", "external-tools"),
        "invalid_input",
    )
    task = make_task(api)
    post(api, f"/api/tasks/{task['id']}/run", pipeline_id=plain["id"], dry_run=True)
    run = wait_for_run(api, task, "done", timeout=30)
    dry = next(s for s in run["node_results"] if s["kind"] == "agent")
    assert dry["reason"] == "Dry run: would have run Claude Code" and dry["data"]["dry_run"] is True
    assert (
        dry_run_text(
            {
                "agent": {
                    "settings": {"runtime": "claude_code", "repo": "https://github.com/acme/tool"}
                }
            }
        )
        == "run Claude Code on the repository https://github.com/acme/tool and push a new branch"
    )
    assert "`Dry run: would have run Claude Code`" in page_text(EXTERNAL_PAGE)
