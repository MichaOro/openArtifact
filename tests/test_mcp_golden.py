"""The MCP server of the host is identical to what it was before its tools became the slot ``mcp.tools`` of the core (ADR-131,
addendum 28): the answer to ``initialize`` (server name, instructions), ``tools/list`` byte for byte (names, their order,
descriptions, input schemas), a read and a write tool called, and the refusals at the gate (no token, a wrong token).
``tests/fixtures/mcp_golden.json`` changes only with a deliberate change of the server, in the same commit
(``MCP_GOLDEN_WRITE=1 pytest tests/test_mcp_golden.py`` writes it)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings

GOLDEN = Path(__file__).parent / "fixtures" / "mcp_golden.json"
TOKEN = "golden-token-" + "x" * 30
HEADERS = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json, text/event-stream"}


def _rpc(client: TestClient, method: str, params: dict[str, Any], **kw: Any) -> Any:
    return client.post(
        "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, **kw
    )


def observed(settings: Settings) -> dict[str, Any]:
    app = _create_app(settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40}))
    with TestClient(app, headers=HEADERS) as client:
        init = _rpc(
            client,
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "t", "version": "1"},
            },
        )
        listed = _rpc(client, "tools/list", {})
        read = _rpc(client, "tools/call", {"name": "get_stop_switch", "arguments": {}})
        write = _rpc(
            client, "tools/call", {"name": "set_stop_switch", "arguments": {"active": False}}
        )
        unknown = _rpc(client, "tools/call", {"name": "no_such_tool", "arguments": {}})
        bare = TestClient(app)
        no_token = _rpc(bare, "tools/list", {}, headers={"Accept": HEADERS["Accept"]})
        wrong = _rpc(
            bare,
            "tools/list",
            {},
            headers={"Accept": HEADERS["Accept"], "Authorization": "Bearer nope"},
        )
    return {
        "initialize": init.json()["result"] | {"protocolVersion": "<varies>"},
        "tools_list_text": listed.text,
        "tools_list_headers": listed.headers.get("content-type"),
        "read_call": read.text,
        "write_call": write.text,
        "unknown_call": unknown.text,
        "no_token": [no_token.status_code, no_token.text],
        "wrong_token": [wrong.status_code, wrong.text],
    }


def test_the_mcp_server_is_what_it_was(migrated_settings: Settings) -> None:
    now = json.loads(json.dumps(observed(migrated_settings)))
    if os.environ.get("MCP_GOLDEN_WRITE"):
        GOLDEN.write_text(json.dumps(now, indent=1) + "\n", encoding="utf-8")
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    for part in golden:
        assert now[part] == golden[part], part
    assert set(now) == set(golden)
