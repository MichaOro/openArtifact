"""The tools of the assistant, of the agents and of the MCP server are identical to what they were before they became a slot of
distribution 0 (ADR-131, addendum 16): per surface the names in their order, the descriptions, the input schemas and the
classification. ``tests/fixtures/agent_tools_golden.json`` changes only with a deliberate change of a tool, in the same commit
(``AGENT_TOOLS_GOLDEN_WRITE=1 pytest tests/test_agent_tools_golden.py`` writes it)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from openartifact.agents import board_tool_names as names
from openartifact.agents.board_toolbox import board_tools
from openartifact.app import _create_app
from openartifact.assistant import config as setting
from openartifact.assistant import registry
from openartifact.assistant.session import build_toolbox
from openartifact.config import Settings

GOLDEN = Path(__file__).parent / "fixtures" / "agent_tools_golden.json"
TOKEN = "golden-token-" + "x" * 30
HEADERS = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json, text/event-stream"}


def _shown(tools: Any) -> list[dict[str, Any]]:
    return [
        {
            "name": t.name,
            "description": t.description,
            "parameters": t.parameters,
            "writes": t.writes,
        }
        for t in tools
    ]


def observed(settings: Settings) -> dict[str, Any]:
    app = _create_app(settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40}))
    board = app.state.assistant_board("Golden")
    every = {
        "node_id": "n",
        "config": {"tools_mode": "all", "allow_write": True},
    }
    agent_tools, _ = board_tools(every, board, prefix="p", label="l")
    frozen = {"tools": list(setting.allowed_tools()), "allow_writes": True}
    toolbox = build_toolbox(app, frozen)
    with TestClient(app, headers=HEADERS) as client:
        listed = client.post(
            "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        ).json()["result"]["tools"]
    return {
        "constants": {
            "READ_TOOLS": list(names.READ_TOOLS),
            "WRITE_TOOLS": list(names.WRITE_TOOLS),
            "BOARD_TOOLS": list(names.BOARD_TOOLS),
            "RUN_ONLY_TOOLS": list(names.RUN_ONLY_TOOLS),
            "ASSISTANT_EXCLUDED_TOOLS": list(names.ASSISTANT_EXCLUDED_TOOLS),
        },
        "assistant": {
            "allowed": list(setting.allowed_tools()),
            "writes": list(setting.write_tools()),
            "registry_read": list(registry.read_names()),
            "registry_write": list(registry.write_names()),
            "kinds": {
                n: [registry.provider_of(n), registry.area_of(n)] for n in setting.allowed_tools()
            },
            "toolbox": _shown(toolbox._tools.values()),
        },
        "agents": _shown(agent_tools),
        "mcp": [
            {"name": t["name"], "description": t.get("description"), "schema": t["inputSchema"]}
            for t in listed
        ],
    }


def _canonical(data: dict[str, Any]) -> Any:
    return json.loads(json.dumps(data, sort_keys=False))


def test_the_tools_of_every_surface_are_what_they_were(migrated_settings: Settings) -> None:
    now = _canonical(observed(migrated_settings))
    if os.environ.get("AGENT_TOOLS_GOLDEN_WRITE"):
        GOLDEN.write_text(json.dumps(now, indent=1) + "\n", encoding="utf-8")
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    for part in ("constants", "agents", "mcp", "assistant"):
        assert now[part] == golden[part], part
