"""A short network failure does not end an MCP tool: the request is tried again after growing pauses, a permanent refusal is not, and
what was done is told (the trace of the call, the note of the node, the reason of the failure)."""

from __future__ import annotations

import asyncio
import ssl
from collections.abc import Iterator
from typing import Any

import httpx2
import pytest

from openartifact.agents import mcp_client
from openartifact.agents.mcp_client import McpToolError, open_mcp
from openartifact.agents.tools import Tool, Toolbox, ToolCallRecord, ToolContext, open_toolbox
from openartifact.engine.http_runner import (
    AddressRefusedError,
    HostNotResolvedError,
    vetted_addresses,
)
from tests.mcp_support import CALLS, REQUESTS, TOKEN, mcp_server

PAUSES: list[float] = []


@pytest.fixture(scope="module")
def endpoint() -> Iterator[str]:
    with mcp_server() as url:
        yield url


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    """The pauses are recorded, not waited for."""
    PAUSES.clear()

    async def sleep(seconds: float) -> None:
        PAUSES.append(seconds)

    monkeypatch.setattr(mcp_client, "_sleep", sleep)


def _config(url: str, **more: object) -> dict[str, object]:
    return {"url": url, "tools_mode": "all", "tool_names": "", "timeout_seconds": 10, **more}


LOOKUP = "The host name 'mcp.example' could not be resolved (getaddrinfo: EAI_NONAME, Name or service not known)"


def fail_lookup(
    monkeypatch: pytest.MonkeyPatch, times: int, error: Exception | None = None
) -> list[int]:
    """The first ``times`` lookups of a host fail; returns the count of lookups made."""
    real = (
        vetted_addresses  # the function the client imported: the one it calls until the patch below
    )
    seen = [0]

    async def vetted(host: str, port: int, allow_private: bool) -> Any:
        seen[0] += 1
        if seen[0] <= times:
            raise error or HostNotResolvedError(LOOKUP)
        return await real(host, port, allow_private)

    monkeypatch.setattr(mcp_client, "vetted_addresses", vetted)
    return seen


def test_the_pauses_grow_and_are_bounded() -> None:
    assert mcp_client.RETRY_PAUSES == (3.0, 5.0, 10.0, 15.0)
    assert sum(mcp_client.RETRY_PAUSES) == 33


async def test_a_name_lookup_that_fails_twice_is_tried_again_when_the_connection_opens(
    endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = fail_lookup(monkeypatch, 2)
    async with open_mcp(_config(endpoint), TOKEN, allow_private=True) as server:
        assert server.tools[0].name == "get_issue"
    assert PAUSES == [3.0, 5.0]
    assert seen[0] >= 3


async def test_a_call_in_the_middle_of_a_run_is_tried_again_and_answers(
    endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with open_mcp(_config(endpoint), TOKEN, allow_private=True) as server:
        seen = fail_lookup(monkeypatch, 2)
        assert await server.call("get_issue", {"number": 5}) == "Issue #5: Login is broken"
    assert PAUSES == [3.0, 5.0]
    assert seen[0] == 3
    assert ("get_issue", {"number": 5}) in CALLS


async def test_a_name_lookup_that_never_works_fails_with_the_reason_after_four_retries(
    endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = fail_lookup(monkeypatch, 99)
    with pytest.raises(McpToolError) as caught:
        async with open_mcp(_config(endpoint), TOKEN, allow_private=True):
            pass
    assert caught.value.message == f"{LOOKUP}; tried again 4 times"
    assert PAUSES == [3.0, 5.0, 10.0, 15.0]
    assert seen[0] == 5
    assert TOKEN not in caught.value.message


async def test_a_call_in_the_middle_of_a_run_that_never_works_names_the_reason_and_the_label(
    endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(McpToolError) as caught:
        async with open_mcp(
            _config(endpoint), TOKEN, allow_private=True, label="GitHub MCP"
        ) as server:
            fail_lookup(monkeypatch, 99)
            await asyncio.wait_for(server.call("get_issue", {"number": 1}), 5)
    assert str(caught.value) == f"Tool GitHub MCP: {LOOKUP}; tried again 4 times"
    assert PAUSES == [3.0, 5.0, 10.0, 15.0]


async def test_a_refused_token_is_not_tried_again(endpoint: str) -> None:
    REQUESTS.clear()
    with pytest.raises(McpToolError) as caught:
        async with open_mcp(_config(endpoint), "wrong", allow_private=True):
            pass
    assert caught.value.message == "The MCP server refused the token (HTTP 401)"
    assert PAUSES == []
    assert len(REQUESTS) == 1


async def test_an_address_that_is_not_allowed_is_not_tried_again(endpoint: str) -> None:
    with pytest.raises(McpToolError, match=r"^The address is not allowed \(private network"):
        async with open_mcp(_config(endpoint), TOKEN, allow_private=False):
            pass
    assert PAUSES == []


async def test_a_tool_that_is_not_offered_or_fails_is_not_tried_again(endpoint: str) -> None:
    async with open_mcp(
        _config(endpoint, tools_mode="all_except", tool_names="create_issue"),
        TOKEN,
        allow_private=True,
    ) as server:
        assert (await server.call("create_issue", {"title": "x"})).startswith("Error: the tool")
        assert (await server.call("explode", {})).startswith("Error:")
    assert PAUSES == []


async def test_a_refused_connection_is_tried_again_and_a_certificate_problem_is_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    refused = httpx2.ConnectError("refused")
    refused.__cause__ = ConnectionRefusedError()
    assert mcp_client._transient(refused) is not None
    bad = httpx2.ConnectError("certificate")
    bad.__cause__ = ssl.SSLCertVerificationError("bad certificate")
    assert mcp_client._transient(bad) is None
    assert mcp_client._transient(AddressRefusedError("The address is not allowed (x)")) is None
    assert mcp_client._transient(HostNotResolvedError(LOOKUP)) is not None


async def test_a_tool_that_changes_something_is_not_sent_again_after_it_may_have_been_received(
    endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A read timeout of ``create_issue`` could mean it ran: the request is not sent again, the failure is told as it is."""
    sent = [0]

    async def slow(self: Any, request: httpx2.Request) -> httpx2.Response:
        sent[0] += 1
        raise httpx2.ReadTimeout("slow")

    with pytest.raises(McpToolError) as caught:
        async with open_mcp(_config(endpoint), TOKEN, allow_private=True) as server:
            monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", slow)
            await asyncio.wait_for(server.call("create_issue", {"title": "x"}), 5)
    assert caught.value.message == "The MCP server could not be reached (timeout)"
    assert sent[0] == 1
    assert PAUSES == []


async def test_a_tool_the_server_announces_as_read_only_is_sent_again_after_a_read_timeout(
    endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = [0]

    async def slow(self: Any, request: httpx2.Request) -> httpx2.Response:
        sent[0] += 1
        raise httpx2.ReadTimeout("slow")

    with pytest.raises(McpToolError) as caught:
        async with open_mcp(_config(endpoint), TOKEN, allow_private=True) as server:
            monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", slow)
            await asyncio.wait_for(server.call("get_issue", {"number": 1}), 5)
    assert (
        caught.value.message == "The MCP server could not be reached (timeout); tried again 4 times"
    )
    assert sent[0] == 5
    assert PAUSES == [3.0, 5.0, 10.0, 15.0]


async def test_a_pause_stops_at_once_when_the_run_is_stopped(
    endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = asyncio.Event()

    async def hang(seconds: float) -> None:
        started.set()
        await asyncio.sleep(3600)

    monkeypatch.setattr(mcp_client, "_sleep", hang)
    fail_lookup(monkeypatch, 99)

    async def connect() -> None:
        async with open_mcp(_config(endpoint), TOKEN, allow_private=True):
            pass

    task = asyncio.create_task(connect())
    await asyncio.wait_for(started.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 5)


async def test_a_call_that_was_tried_again_says_so_in_its_record(
    endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with open_mcp(_config(endpoint), TOKEN, allow_private=True) as server:
        box = Toolbox([])

        async def run(arguments: dict[str, Any]) -> str:
            return await server.call("get_issue", arguments)

        box.add(Tool("get_issue", "", {"type": "object"}, run))
        fail_lookup(monkeypatch, 2)
        record: ToolCallRecord = await box.call("c1", "get_issue", '{"number": 2}')
    assert record.result == "Issue #2: Login is broken"
    data = record.to_data()
    assert data["retries"] == [
        {"attempt": 1, "of": 4, "pause": 3, "reason": LOOKUP},
        {"attempt": 2, "of": 4, "pause": 5, "reason": LOOKUP},
    ]


async def test_a_call_that_needed_no_retry_has_no_retries_in_its_record(endpoint: str) -> None:
    async with open_mcp(_config(endpoint), TOKEN, allow_private=True) as server:

        async def run(arguments: dict[str, Any]) -> str:
            return await server.call("get_issue", arguments)

        box = Toolbox([])
        box.add(Tool("get_issue", "", {"type": "object"}, run))
        record = await box.call("c1", "get_issue", '{"number": 2}')
    assert "retries" not in record.to_data()


async def test_a_retry_while_the_tools_open_is_a_note_of_the_node(
    endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    fail_lookup(monkeypatch, 1)
    frozen = [
        {
            "kind": "mcp_tool",
            "name": "Issues",
            "tool_name": "",
            "node_id": "n1",
            "config": _config(endpoint, allow_private=True, secret="tok"),
        }
    ]
    context = ToolContext({"tok": TOKEN}, allow_private_networks=True)
    async with open_toolbox(frozen, context) as box:
        assert box.notes == [
            f"Tool Issues: connection failed ({LOOKUP}), trying again in 3 s (attempt 1 of 4)"
        ]


def test_the_text_of_a_retry_names_the_reason_the_pause_and_the_attempt() -> None:
    event = {"attempt": 2, "of": 4, "pause": 5, "reason": "the connection failed"}
    assert (
        mcp_client.retry_text(event)
        == "connection failed (the connection failed), trying again in 5 s (attempt 2 of 4)"
    )


def test_a_lookup_failure_is_told_apart_from_a_refused_address() -> None:
    assert issubclass(HostNotResolvedError, AddressRefusedError)
