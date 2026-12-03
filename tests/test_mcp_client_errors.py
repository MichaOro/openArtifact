"""What an MCP Client node tells when a server cannot be used (ADR-110): the reason is told in words that never hold a header or the token, an
error nested in the SDK's task groups is handed on as itself, and a call that fails says why. The whole client against a server is in
``test_mcp_tool.py``."""

from __future__ import annotations

import httpx2
import pytest
from mcp.shared.exceptions import MCPError

from openartifact.agents import mcp_client
from openartifact.agents.mcp_client import McpToolError, ResponseTooLargeError
from openartifact.engine.http_runner import AddressRefusedError


def _status(code: int) -> httpx2.HTTPStatusError:
    request = httpx2.Request("POST", "https://mcp.example/mcp")
    return httpx2.HTTPStatusError(
        "failed", request=request, response=httpx2.Response(code, request=request)
    )


def test_the_errors_inside_nested_task_groups_are_found_one_by_one() -> None:
    first, second, third = ValueError("a"), KeyError("b"), RuntimeError("c")
    group = BaseExceptionGroup("outer", [first, ExceptionGroup("inner", [second, third])])
    assert mcp_client._leaves(group) == [first, second, third]
    assert mcp_client._leaves(first) == [first]


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (AddressRefusedError("The address is private"), "The address is private"),
        (
            ResponseTooLargeError("The answer is larger than 1 MiB"),
            "The answer is larger than 1 MiB",
        ),
        (_status(401), "refused the token (HTTP 401)"),
        (_status(403), "refused the token (HTTP 403)"),
        (_status(502), "HTTP 502"),
        (httpx2.ReadTimeout("slow"), "timeout"),
        (httpx2.ConnectError("no route to 10.0.0.1 with Bearer s3cret"), "the connection failed"),
        (ValueError("secret detail"), "ValueError"),  # the type only, never the message
        (ExceptionGroup("g", [KeyError("k"), _status(404)]), "HTTP 404"),
    ],
)
def test_the_reason_a_call_failed_is_told_without_a_header_or_the_token(
    error: BaseException, reason: str
) -> None:
    assert mcp_client._reason(error) == reason


@pytest.mark.parametrize(
    ("error", "status", "message"),
    [
        (ValueError("x"), 401, "The MCP server refused the token (HTTP 401)"),
        (ValueError("x"), 403, "The MCP server refused the token (HTTP 403)"),
        (ValueError("x"), 500, "The MCP server could not be reached (HTTP 500)"),
        (AddressRefusedError("The address is private"), 500, "The address is private"),
        (AddressRefusedError("The address is private"), None, "The address is private"),
        (
            ResponseTooLargeError("The answer is larger than 1 MiB"),
            None,
            "The answer is larger than 1 MiB",
        ),
        (_status(401), None, "The MCP server refused the token (HTTP 401)"),
        (
            httpx2.ConnectError("x"),
            None,
            "The MCP server could not be reached (the connection failed)",
        ),
        (ValueError("x"), None, "The MCP server could not be reached (ValueError)"),
    ],
)
def test_a_server_that_cannot_be_used_is_told_by_its_status_or_its_reason(
    error: BaseException, status: int | None, message: str
) -> None:
    failure = mcp_client._failure(error, status)
    assert isinstance(failure, McpToolError) and str(failure) == message


def test_only_a_failure_of_the_transport_is_a_failure_of_the_connection() -> None:
    assert mcp_client._is_transport_error(AddressRefusedError("x")) is True
    assert mcp_client._is_transport_error(httpx2.ConnectError("x")) is True
    assert mcp_client._is_transport_error(MCPError(-1, "x")) is True
    assert mcp_client._is_transport_error(ValueError("x")) is False


async def test_an_endpoint_that_is_not_there_or_not_an_address_is_refused_before_any_connection() -> (
    None
):
    with pytest.raises(McpToolError, match=r"^The MCP Client has no endpoint$"):
        async with mcp_client.open_mcp({"url": "  "}, None, allow_private=False):
            pass
    with pytest.raises(
        McpToolError, match=r"^The address must be an http or https URL with a host$"
    ):
        async with mcp_client.open_mcp({"url": "ftp://x.example"}, None, allow_private=False):
            pass
    with pytest.raises(
        McpToolError, match=r"^The address must not contain a user name or password$"
    ):
        async with mcp_client.open_mcp(
            {"url": "https://user:pw@x.example/mcp"}, None, allow_private=False
        ):
            pass
