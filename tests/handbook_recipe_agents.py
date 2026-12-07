"""Shared machinery of the recipes of chapter 23 that run an agent or the GitHub node (``docs/handbook/recipes-*.md``).

Nothing here reaches a real model or a real GitHub: the model is the small OpenAI-compatible server of the agent tests (``FakeLlm``, answers from a
script), GitHub is the fake of the GitHub node tests (``tests/github_support.py``), and the MCP server GitHub offers to an agent is a stand-in served on
the loopback address. An agent of a recipe is written on the page as ``setting=EXAMPLE.AgentName.key`` blocks (``user_prompt``, ``system_prompt``,
``inputs``, ``answer_format``, ``max_iterations``); :func:`make_agent` reads them.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from typing import Any

import pytest
import uvicorn
from fastapi.testclient import TestClient
from mcp.server import MCPServer
from mcp.types import ToolAnnotations

from openartifact.app import _create_app
from openartifact.config import Settings
from tests import github_support
from tests.agent_support import HEADERS, SECURE, FakeLlm, fake_llm, make_provider
from tests.github_support import TOKEN as GITHUB_TOKEN
from tests.github_support import FakeGithub
from tests.handbook_examples import Example, HandbookError
from tests.helpers import post

#: The settings of an agent that the page writes as JSON.
AGENT_JSON = {"inputs", "answer_format", "max_iterations", "token_budget"}


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    """An instance with an access token and a key for the secret store, that may call an address on the loopback network (the fakes are there)."""
    settings = migrated_settings.model_copy(update={**SECURE, "http_allow_private_networks": True})
    with TestClient(_create_app(settings)) as client:
        client.headers.update(HEADERS)
        yield client


@pytest.fixture
def llm() -> Iterator[FakeLlm]:
    with fake_llm() as server:
        yield server


def provider(client: TestClient, model: FakeLlm) -> None:
    """The model provider of the instance: the fake server, with the model ``small`` as the default."""
    make_provider(client, model)


def github_credential(client: TestClient, github: FakeGithub, name: str = "GITHUB_TOKEN") -> None:
    """A credential of the type GitHub access token whose server is the fake (the address belongs to the credential)."""
    made = client.post(
        "/api/credentials/external",
        json={
            "type": "github_pat",
            "name": name,
            "fields": {"value": GITHUB_TOKEN, "base_url": github.url},
        },
    )
    assert made.status_code == 201, made.text


def make_agent(
    client: TestClient, example: Example, name: str, *, publish: bool = True
) -> dict[str, Any]:
    """The agent ``name`` the page describes: every block ``setting=EXAMPLE.<name>.key`` is a setting of its draft."""
    draft: dict[str, Any] = {}
    for key, text in example.settings().items():
        owner, _, setting = key.partition(".")
        if owner != name:
            continue
        draft[setting] = json.loads(text) if setting in AGENT_JSON else text
    if not draft:
        raise HandbookError(f"{example.name}: the page has no settings of the agent {name}")
    if "system_prompt" in draft:
        draft["system_prompt_enabled"] = True
    made = post(client, "/api/agents", name=name, draft=draft)
    if publish:
        published = client.post(f"/api/agents/{made['id']}/publish")
        assert published.status_code == 200, published.text
        made = published.json()["agent"]
    return made


@pytest.fixture
def issues(monkeypatch: pytest.MonkeyPatch) -> None:
    """The fake GitHub with an issue 7 that has a text of its own (the fake's default is a placeholder)."""
    original = github_support.issue

    def issue(number: int, **more: Any) -> dict[str, Any]:
        if number != 7:
            return original(number, **more)
        text = {
            "title": "Login button does nothing",
            "body": "Since the update the login button does nothing when I click it.",
        }
        return original(number, **{**text, **more})

    monkeypatch.setattr(github_support, "issue", issue)


@pytest.fixture
def pull_comments(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """The fake GitHub also takes a comment on pull request 9 (a pull request is an issue to GitHub's comment API); the list holds what it got."""
    got: list[dict[str, Any]] = []
    original = github_support._write

    def write(request: github_support.Request, rest: str) -> tuple[int, Any, dict[str, str]]:
        if (request.method, rest) == ("POST", "/issues/9/comments"):
            got.append(request.json())
            return (
                201,
                {**github_support.COMMENTS[0], "id": 301, "body": request.json()["body"]},
                {},
            )
        return original(request, rest)

    monkeypatch.setattr(github_support, "_write", write)
    return got


# ── a stand-in for the MCP server of GitHub ──────────────────────────

README_TEXT = "# Tool\n\nA command line tool that sorts photos by date.\n\nRun: tool sort DIR\n"
COMMITS = "a1b2c3 Add the sort command\nd4e5f6 Fix the date of photos without a camera clock\n9a8b7c Start the project"
ISSUES = "1 Sort fails on empty folders (open)\n2 Support PNG (open)"
#: Every call the stand-in got: ``(tool, arguments)``.
CALLS: list[tuple[str, dict[str, Any]]] = []
#: The value of ``X-MCP-Readonly`` of every request that had one.
READONLY: list[str] = []


def _github_mcp() -> Any:
    mcp = MCPServer("Stand-in GitHub")
    read = ToolAnnotations(read_only_hint=True)

    @mcp.tool(annotations=read)
    def get_file_contents(owner: str, repo: str, path: str) -> str:
        """Read a file of a repository."""
        CALLS.append(("get_file_contents", {"owner": owner, "repo": repo, "path": path}))
        if path == "README.md":
            return README_TEXT
        return f"Not found: {path}"

    @mcp.tool(annotations=read)
    def list_commits(owner: str, repo: str) -> str:
        """List the newest commits of a repository."""
        CALLS.append(("list_commits", {"owner": owner, "repo": repo}))
        return COMMITS

    @mcp.tool(annotations=read)
    def list_issues(owner: str, repo: str, state: str = "open") -> str:
        """List the issues of a repository."""
        CALLS.append(("list_issues", {"owner": owner, "repo": repo, "state": state}))
        return ISSUES

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=False))
    def create_issue(owner: str, repo: str, title: str) -> str:
        """Create an issue."""
        CALLS.append(("create_issue", {"owner": owner, "repo": repo, "title": title}))
        return "Created 3"

    app = mcp.streamable_http_app(stateless_http=True, json_response=True, host="0.0.0.0")

    async def guarded(scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            headers = dict(scope.get("headers") or [])
            if b"x-mcp-readonly" in headers:
                READONLY.append(headers[b"x-mcp-readonly"].decode())
            if headers.get(b"authorization") != f"Bearer {GITHUB_TOKEN}".encode():
                head = {"type": "http.response.start", "status": 401}
                await send({**head, "headers": [(b"content-type", b"text/plain")]})
                await send({"type": "http.response.body", "body": b"unauthorized"})
                return
        await app(scope, receive, send)

    return guarded


@contextmanager
def github_mcp() -> Iterator[str]:
    """The stand-in served on the loopback address; yields its address."""
    import socket

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(
            _github_mcp(), host="127.0.0.1", port=port, log_level="warning", lifespan="on"
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.02)
    CALLS.clear()
    READONLY.clear()
    try:
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def script(model: FakeLlm, *answers: tuple[int, dict[str, Any]]) -> None:
    """The next answers of the fake model, one per request."""
    model.script = [tuple(a) for a in answers]
