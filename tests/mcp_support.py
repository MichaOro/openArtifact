"""A small MCP server for the tool tests: three tools behind a bearer token, served by uvicorn in a thread."""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import uvicorn
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

TOKEN = "ghp_test_token_0123456789"
CALLS: list[tuple[str, dict[str, Any]]] = []
#: Every HTTP request that reached the server (method and path), listings included.
REQUESTS: list[tuple[str, str]] = []
#: The value of the ``X-MCP-Readonly`` header of every request that had one.
READONLY_HEADERS: list[str] = []
#: The value of the ``X-OpenArtifact-Origin`` header of every request that had one (ADR-110: the marker of an agent's tool).
ORIGIN_HEADERS: list[str] = []


#: The answer of ``get_issue`` (a test may set another text, e.g. the handbook's pages, which may not carry a hash sign before digits).
ISSUE_TEXT = "Issue #{number}: Login is broken"


def _github_tools(mcp: MCPServer) -> None:
    """The tools of GitHub's server that the GitHub node looks at (names and parameters as the real server has them): the repository
    ``nothing`` is one GitHub answers with 404; a search answers the query it was given."""

    def missing(owner: str, repo: str) -> None:
        if repo == "nothing":
            raise ToolError(f"GET https://api.github.com/repos/{owner}/{repo}: 404 Not Found []")

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    def get_me() -> str:
        """The user of the token."""
        CALLS.append(("get_me", {}))
        return '{"login": "octo", "id": 7}'

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    def get_file_contents(owner: str, repo: str, path: str = "") -> str:
        """Read a file or a directory of a repository."""
        CALLS.append(("get_file_contents", {"owner": owner, "repo": repo, "path": path}))
        missing(owner, repo)
        return f"{owner}/{repo}:{path}"

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    def list_branches(owner: str, repo: str, perPage: int = 30) -> str:  # noqa: N803 - GitHub's name
        """List the branches of a repository."""
        CALLS.append(("list_branches", {"owner": owner, "repo": repo, "perPage": perPage}))
        missing(owner, repo)
        return '[{"name": "main"}]'

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    def search_code(query: str) -> str:
        """Search code."""
        CALLS.append(("search_code", {"query": query}))
        return f"code for {query}"

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    def search_issues(query: str, owner: str = "", repo: str = "") -> str:
        """Search issues."""
        CALLS.append(("search_issues", {"query": query, "owner": owner, "repo": repo}))
        return f"issues for {query}"

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    def search_repositories(query: str) -> str:
        """Search repositories."""
        CALLS.append(("search_repositories", {"query": query}))
        return f"repositories for {query}"


def _server(github: bool = False) -> Any:
    mcp = MCPServer("Test GitHub")
    if github:
        _github_tools(mcp)

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    def get_issue(number: int) -> str:
        """Read one issue by its number."""
        CALLS.append(("get_issue", {"number": number}))
        return ISSUE_TEXT.format(number=number)

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    def list_issues(state: str = "open") -> str:
        """List the issues."""
        CALLS.append(("list_issues", {"state": state}))
        return "#1 Login is broken\n#2 Slow search"

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=False))
    def create_issue(title: str) -> str:
        """Create an issue."""
        CALLS.append(("create_issue", {"title": title}))
        return "Created #3"

    @mcp.tool()
    def explode() -> str:
        """Always fails."""
        raise ValueError("the server could not do it")

    app = mcp.streamable_http_app(stateless_http=True, json_response=True, host="0.0.0.0")

    async def guarded(scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            REQUESTS.append((scope["method"], scope["path"]))
            headers = dict(scope.get("headers") or [])
            if b"x-mcp-readonly" in headers:
                READONLY_HEADERS.append(headers[b"x-mcp-readonly"].decode())
            if b"x-openartifact-origin" in headers:
                ORIGIN_HEADERS.append(headers[b"x-openartifact-origin"].decode())
            if headers.get(b"authorization") != f"Bearer {TOKEN}".encode():
                await send(
                    {
                        "type": "http.response.start",
                        "status": 401,
                        "headers": [(b"content-type", b"text/plain")],
                    }
                )
                await send({"type": "http.response.body", "body": b"unauthorized"})
                return
        await app(scope, receive, send)

    return guarded


@contextmanager
def mcp_server(github: bool = False) -> Iterator[str]:
    """The endpoint URL of a running test MCP server; with ``github`` it has the tools the GitHub node looks at besides the three."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(
            _server(github), host="127.0.0.1", port=port, log_level="warning", lifespan="on"
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.02)
    CALLS.clear()
    try:
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        server.should_exit = True
        thread.join(timeout=5)
