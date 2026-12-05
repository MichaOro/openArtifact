"""The MCP server is a host of the core (ADR-131, addendum 28): with no distribution it exists with no tool and is not served; a
distribution that needs only the core adds tools to ``mcp.tools`` and a gate to ``mcp.gate``; the core never serves without a gate;
a name that is taken is refused; the gate of distribution 0 cannot be hidden; the tools of distribution 0 and of other distributions
are one list."""

from __future__ import annotations

import gc
import subprocess
import sys
import weakref
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.types import ASGIApp, Receive, Scope, Send

from openartifact.agents.tool_slot import ToolSpec
from openartifact.api.mcp import _board_of
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.distribution import build_core
from openartifact_core import (
    MCP_GATE_SLOT,
    MCP_TOOLS_SLOT,
    Distribution,
    DistributionContext,
    McpError,
    McpTool,
    McpToolSet,
    Tool,
    build_mcp_app,
    contribute_gate,
    contribute_tool,
    format_tree,
    install_mcp,
    load,
    new_registry,
)
from openartifact_core import mcp as core_mcp

ACCEPT = {"Accept": "application/json, text/event-stream"}
KEY = {"X-Key": "open-sesame", **ACCEPT}


def keyed(app: FastAPI, inner: ASGIApp) -> ASGIApp:
    """A gate: a request needs the header X-Key."""

    async def gate(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and dict(scope["headers"]).get(b"x-key") != b"open-sesame":
            await send({"type": "http.response.start", "status": 401, "headers": []})
            await send({"type": "http.response.body", "body": b"no key"})
            return
        await inner(scope, receive, send)

    return gate


def never_asks_twice(app: FastAPI, inner: ASGIApp) -> ASGIApp:
    """A second gate: refuses a request that has the header X-Deny."""

    async def gate(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and b"x-deny" in dict(scope["headers"]):
            await send({"type": "http.response.start", "status": 403, "headers": []})
            await send({"type": "http.response.body", "body": b"denied"})
            return
        await inner(scope, receive, send)

    return gate


def make_double(app: FastAPI) -> Callable[..., Any]:
    async def double(number: int) -> int:
        """Twice the number."""
        return number * 2

    return double


def tool_dist(
    name: str = "extra",
    tools: tuple[McpTool, ...] = (McpTool("double", make_double),),
    gates: tuple[Callable[..., Any], ...] = (),
    sets: tuple[McpToolSet, ...] = (),
) -> Distribution:
    """A distribution that needs only the core."""

    def register(ctx: DistributionContext) -> None:
        for number, tool in enumerate(tools, start=1):
            contribute_tool(ctx, tool, order=number * 100)
        for number, tool_set in enumerate(sets, start=1):
            ctx.contribute(MCP_TOOLS_SLOT, f"set{number}", tool_set, order=900 + number)
        for number, gate in enumerate(gates, start=1):
            contribute_gate(ctx, f"gate{number}", gate, order=number * 100)

    return Distribution(name, "0.1", register)


def served(*distributions: Distribution) -> tuple[FastAPI, Any]:
    """An application of the bare core: the registry with ``distributions``, the server built and installed (as the host does)."""
    registry = new_registry()
    load(registry, list(distributions))
    mcp_app = build_mcp_app(FastAPI(title="Test Host"), registry)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        async with mcp_app.router.lifespan_context(mcp_app):
            yield

    app = FastAPI(lifespan=lifespan)
    app.state.registry = registry
    install_mcp(app, registry, mcp_app)
    return app, registry


def rpc(client: TestClient, method: str, params: dict[str, Any] | None = None, **kw: Any) -> Any:
    return client.post(
        "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, **kw
    )


def test_a_core_with_no_distribution_has_a_server_with_no_tool_and_serves_nothing() -> None:
    registry = new_registry()
    load(registry, [])
    app = FastAPI(title="Bare")
    mcp_app = build_mcp_app(app, registry)  # the server exists
    assert core_mcp.tools_of(app, registry) == []
    assert install_mcp(app, registry, mcp_app) is None  # fail closed: no gate, no route
    assert all(getattr(r, "path", "") != "/mcp" for r in app.router.routes)
    with TestClient(
        mcp_app, raise_server_exceptions=False
    ) as direct:  # the ungated server itself: zero tools
        assert rpc(direct, "tools/list", headers=ACCEPT).json()["result"]["tools"] == []
    assert "NOT served" in core_mcp.status(registry)


def test_the_registry_text_says_that_the_server_is_not_served_without_a_gate() -> None:
    core = build_core()  # distribution 0 provides the gate
    assert "served at /mcp behind 1 gate(s) from openartifact" in core_mcp.status(core)
    bare = new_registry()
    load(bare, [tool_dist()])  # a tool is no gate
    assert "NOT served" in core_mcp.status(bare)
    assert MCP_GATE_SLOT in format_tree(bare.describe())


def test_a_distribution_with_needs_nothing_adds_a_tool_and_a_gate() -> None:
    app, registry = served(tool_dist(gates=(keyed,)))
    assert [(c.key, c.distribution) for c in registry.contributions(MCP_TOOLS_SLOT)] == [
        ("double", "extra")
    ]
    with TestClient(app) as client:
        assert rpc(client, "tools/list", headers=ACCEPT).status_code == 401  # the gate
        listed = rpc(client, "tools/list", headers=KEY).json()["result"]["tools"]
        assert [t["name"] for t in listed] == ["double"]
        assert listed[0]["description"] == "Twice the number."
        assert listed[0]["inputSchema"]["required"] == ["number"]
        called = rpc(
            client, "tools/call", {"name": "double", "arguments": {"number": 21}}, headers=KEY
        ).json()["result"]
        assert called["structuredContent"] == {"result": 42}


def test_every_gate_applies_and_the_first_is_outermost() -> None:
    app, _ = served(tool_dist(gates=(keyed, never_asks_twice)))
    with TestClient(app) as client:
        assert rpc(client, "tools/list", headers=ACCEPT).status_code == 401
        assert rpc(client, "tools/list", headers={**KEY, "X-Deny": "1"}).status_code == 403
        assert rpc(client, "tools/list", headers=KEY).status_code == 200


def test_the_tools_are_listed_in_the_order_of_the_slot_and_a_set_names_its_tools_late() -> None:
    def many(app: FastAPI) -> list[Tool]:
        return [Tool("zeta", make_double(app)), Tool("alpha", make_double(app), "Shown instead")]

    first = McpTool("beta", make_double)
    app, _ = served(tool_dist(tools=(first,), sets=(McpToolSet(many),), gates=(keyed,)))
    with TestClient(app) as client:
        listed = rpc(client, "tools/list", headers=KEY).json()["result"]["tools"]
    assert [t["name"] for t in listed] == ["beta", "zeta", "alpha"]
    assert listed[2]["description"] == "Shown instead"


def test_a_tool_that_makes_nothing_is_left_out() -> None:
    app, _ = served(
        tool_dist(
            tools=(McpTool("gone", lambda app: None), McpTool("double", make_double)),
            gates=(keyed,),
        )
    )
    with TestClient(app) as client:
        listed = rpc(client, "tools/list", headers=KEY).json()["result"]["tools"]
    assert [t["name"] for t in listed] == ["double"]


def test_a_name_taken_by_another_distribution_is_refused_by_the_registry() -> None:
    registry = new_registry()
    load(registry, [tool_dist("one"), tool_dist("two")])
    assert [c.distribution for c in registry.contributions(MCP_TOOLS_SLOT)] == ["one"]
    assert [r.name for r in registry.refused] == ["two"]
    assert "double" in registry.refused[0].reason


def test_a_set_with_a_name_that_is_taken_names_the_distribution_that_came_second() -> None:
    registry = new_registry()
    load(
        registry,
        [
            tool_dist("one"),
            tool_dist(
                "two", tools=(), sets=(McpToolSet(lambda app: [Tool("double", make_double(app))]),)
            ),
        ],
    )
    with pytest.raises(
        McpError, match="'double' of two refused: the name is taken by one"
    ) as caught:
        build_mcp_app(FastAPI(), registry)
    assert caught.value.distribution == "two"


def test_a_tool_that_cannot_be_made_or_is_of_the_wrong_kind_names_its_distribution() -> None:
    def broken(app: FastAPI) -> Callable[..., Any]:
        raise RuntimeError("no database")

    registry = new_registry()
    load(registry, [tool_dist("one", tools=(McpTool("bad", broken),))])
    with pytest.raises(McpError, match="cannot be made") as caught:
        core_mcp.tools_of(FastAPI(), registry)
    assert caught.value.distribution == "one"

    registry = new_registry()
    load(registry, [Distribution("two", "0.1", lambda ctx: ctx.contribute(MCP_TOOLS_SLOT, "x", 5))])
    with pytest.raises(McpError, match="neither an McpTool nor an McpToolSet") as caught:
        core_mcp.tools_of(FastAPI(), registry)
    assert caught.value.distribution == "two"


def test_a_gate_that_is_no_function_or_fails_is_refused_as_a_whole() -> None:
    registry = new_registry()
    load(registry, [Distribution("one", "0.1", lambda ctx: ctx.contribute(MCP_GATE_SLOT, "g", 5))])
    with pytest.raises(McpError, match="not a function") as caught:
        install_mcp(FastAPI(), registry, object())
    assert caught.value.distribution == "one"

    def failing(app: FastAPI, inner: ASGIApp) -> ASGIApp:
        raise RuntimeError("cannot")

    registry = new_registry()
    load(registry, [tool_dist("two", tools=(), gates=(failing,))])
    with pytest.raises(McpError, match="cannot be made") as caught:
        install_mcp(FastAPI(), registry, object())
    assert caught.value.distribution == "two"


def test_the_name_of_a_tool_has_a_shape() -> None:
    registry = new_registry()
    load(registry, [tool_dist("one", tools=(McpTool("Bad-Name", make_double),))])
    assert [r.name for r in registry.refused] == ["one"]
    assert "Bad-Name" in registry.refused[0].reason


def test_the_core_loads_without_the_mcp_library() -> None:
    code = (
        "import sys\n"
        "import openartifact_core\n"
        "from openartifact_core import load, new_registry\n"
        "r = new_registry(); load(r, [])\n"
        "assert 'mcp' not in sys.modules, 'the library was imported'\n"
        "assert 'mcp.server' not in sys.modules\n"
    )
    done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


# ── with distribution 0 ──────────────────────────────────────────────────────────────────────────────────────


def test_the_gate_of_distribution_0_is_locked_and_the_layout_cannot_hide_it() -> None:
    core = build_core(hide={MCP_GATE_SLOT: ["api-token"]})
    assert [c.key for c in core.contributions(MCP_GATE_SLOT)] == ["api-token"]  # still there
    assert core.hidden(MCP_GATE_SLOT) == []
    assert [(h.slot, h.key) for h in core.hide_refused] == [(MCP_GATE_SLOT, "api-token")]
    # the finding the host shows: the gate's slot is not arrangeable at all (and the gate itself is locked, below)
    assert "the slot is not arrangeable" in core.hide_refused[0].reason
    assert core.contributions(MCP_GATE_SLOT)[0].adapt == "locked"


def test_the_tools_of_distribution_0_are_in_the_slot_in_hundreds() -> None:
    core = build_core()
    tools = core.contributions(MCP_TOOLS_SLOT)
    assert {c.distribution for c in tools} == {"openartifact"}
    assert [c.order for c in tools] == [100 * i for i in range(1, len(tools) + 1)]
    keys = [c.key for c in tools]
    assert keys[:2] == ["list_pipelines", "list_lanes"] and keys[-1] == "agent-tools"
    assert keys.index("get_stop_switch") < keys.index("heartbeat") < keys.index("agent-tools")


def host(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, *extra: Distribution
) -> tuple[FastAPI, dict[str, str]]:
    token = "slots-token-" + "x" * 30
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: list(extra))
    app = _create_app(settings.model_copy(update={"api_token": token, "secret_key": "k" * 40}))
    return app, {"Authorization": f"Bearer {token}", **ACCEPT}


def test_a_tool_of_another_distribution_joins_the_tools_of_distribution_0_behind_its_gate(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, headers = host(
        migrated_settings, monkeypatch, tool_dist("extra", gates=(never_asks_twice,))
    )
    with TestClient(app) as client:
        assert rpc(client, "tools/list").status_code == 401  # the API token of distribution 0
        listed = rpc(client, "tools/list", headers=headers).json()["result"]["tools"]
        names = [t["name"] for t in listed]
        assert (
            names[0] == "double"
        )  # order 100 of the tool, first: distribution 0's start at 100 too, then by name
        assert "list_pipelines" in names and "get_stop_switch" in names
        assert len(names) == len(set(names))
        assert rpc(client, "tools/list", headers={**headers, "X-Deny": "1"}).status_code == 403
        called = rpc(
            client, "tools/call", {"name": "double", "arguments": {"number": 4}}, headers=headers
        ).json()["result"]
        assert called["structuredContent"] == {"result": 8}


def test_a_tool_that_cannot_be_made_refuses_its_distribution_and_the_rest_works(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(app: FastAPI) -> Callable[..., Any]:
        raise RuntimeError("no way")

    app, headers = host(
        migrated_settings, monkeypatch, tool_dist("extra", tools=(McpTool("bad", broken),))
    )
    assert [r.name for r in app.state.core.refused] == ["extra"]
    with TestClient(app) as client:
        names = [
            t["name"] for t in rpc(client, "tools/list", headers=headers).json()["result"]["tools"]
        ]
    assert "bad" not in names and "list_pipelines" in names


def test_the_mcp_surface_of_the_agent_tools_slot_is_one_source_per_tool(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def make(env: Any) -> Callable[..., Any]:
        async def shout(text: str) -> str:
            """Shout."""
            return text.upper()

        return shout

    def register(ctx: DistributionContext) -> None:
        ctx.contribute(
            "openartifact.agent-tools", "shout", ToolSpec("shout", "read", ("mcp",), "Shout.", make)
        )

    both = Distribution("extra", "0.1", register, needs=("openartifact",))
    app, headers = host(migrated_settings, monkeypatch, both)
    with TestClient(app) as client:
        names = [
            t["name"] for t in rpc(client, "tools/list", headers=headers).json()["result"]["tools"]
        ]
        assert names[-1] == "shout"
        called = rpc(
            client, "tools/call", {"name": "shout", "arguments": {"text": "a"}}, headers=headers
        )
        assert called.json()["result"]["structuredContent"] == {"result": "A"}

    def register_twice(ctx: DistributionContext) -> None:
        register(ctx)
        contribute_tool(ctx, McpTool("shout", make_double))

    twice = Distribution("extra", "0.1", register_twice, needs=("openartifact",))
    app, _ = host(migrated_settings, monkeypatch, twice)
    assert [r.name for r in app.state.core.refused] == ["extra"]
    assert "taken in mcp.tools" in app.state.core.refused[0].reason


def test_a_finished_application_is_not_kept_alive_by_the_board_tools(
    migrated_settings: Settings,
) -> None:
    """The board tools are one set per application, and their services reach the application again (the engine's closures): a
    module-level cache keyed by the application, even a weak one, would keep every finished application alive, and a suite of
    hundreds of applications would grow to gigabytes (the cache of ``openartifact.api.mcp`` did, 2026-12-04)."""
    from tests.conftest import forget_framework_caches

    app = _create_app(migrated_settings)
    with TestClient(app):
        first = _board_of(app)
        assert _board_of(app) is first  # one set per application, as before
    finished = weakref.ref(app)
    del app, first
    forget_framework_caches()
    gc.collect()
    assert finished() is None, (
        "the finished application is still referenced: something outside it holds its services"
    )
