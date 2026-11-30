"""The Code Tool: built from the frozen tool node, called by the model (ADR-040). The HTTP Request Tool is in test_http_request_tool.py (ADR-117)."""

from __future__ import annotations

import json
import re
from types import SimpleNamespace
from typing import Any

import pytest

from openartifact.agents.local_tools import build_code_tool, build_keenable_search_tool
from openartifact.agents.tools import ToolContext
from openartifact.engine.context import NodeIndex, RunContext, RunView
from openartifact.engine.executors import Limits

VIEW = RunView(RunContext({"vars": {"units": "metric"}}), NodeIndex())
SECRETS = {"API_TOKEN": "tok-SECRET-123", "OTHER": "never-sent"}


def _context(*, private: bool = True, **limits: Any) -> ToolContext:
    return ToolContext(SECRETS, private, limits=Limits(**limits), view=VIEW)


# ── Code Tool ────────────────────────────────────────────────────────


def _code(code: str, language: str = "python", **config: Any) -> dict[str, Any]:
    base = {
        "language": language,
        "code": code,
        "secrets": "API_TOKEN",
        "parameters": "a: first\nb: second",
        "timeout_seconds": 10,
        **config,
    }
    return {"node_id": "t2", "name": "Sum", "kind": "code_tool", "tool_name": "add", "config": base}


SUM = """
import json, os
data = json.load(open("context.json"))
print(data["input"]["a"] + data["input"]["b"], data["vars"]["units"], os.environ.get("API_TOKEN") == "tok-SECRET-123", "OTHER" in os.environ)
"""


async def test_the_code_tool_reads_the_arguments_as_input_and_prints_its_answer() -> None:
    tool = build_code_tool(_code(SUM), _context())
    assert tool.name == "add" and list(tool.parameters["properties"]) == ["a", "b"]
    assert await tool.run({"a": 2, "b": 3}) == "5 metric True False"


async def test_a_failing_code_tool_is_an_error_for_the_model() -> None:
    tool = build_code_tool(_code("import sys\nprint('half')\nsys.exit(3)"), _context())
    answer = await tool.run({"a": 1, "b": 1})
    assert answer.startswith("Error: Exit code 3") and "half" in answer


@pytest.mark.parametrize(
    ("limits", "message"),
    [
        (
            {"code_nodes_enabled": False},
            "switched off on this instance: set OPENARTIFACT_CODE_NODES_ENABLED=true",
        ),
        ({"code_blocked_in_open_mode": True}, "Execute Command nodes need OPENARTIFACT_API_TOKEN"),
    ],
)
def test_the_code_tool_keeps_the_rules_of_the_code_node(
    limits: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        build_code_tool(_code(SUM), _context(**limits))


def test_a_tool_without_parameters_takes_an_empty_object() -> None:
    tool = build_code_tool(_code("print(1)", parameters=""), _context())
    assert tool.parameters == {"type": "object", "properties": {}, "required": []}
    assert json.dumps(tool.parameters)


def test_the_code_tool_has_no_default_limits_to_fall_back_on() -> None:
    """A Limits() of its own would run the code switched on and unsandboxed (the independent review): it is refused."""
    from openartifact.agents.tools import ToolContext as Context

    frozen = {"node_id": "c1", "kind": "code_tool", "tool_name": "x", "config": {"code": "echo hi"}}
    with pytest.raises(ValueError, match="needs the limits of the run"):
        build_code_tool(frozen, Context({}, False, limits=None))


# ── Keenable Search Tool ─────────────────────────────────────────────


def _keenable(**config: Any) -> dict[str, Any]:
    base = {"secret": "API_TOKEN", "parameters": "", "timeout_seconds": 5, **config}
    return {
        "node_id": "k1",
        "name": "Keenable Search",
        "kind": "keenable_search",
        "tool_name": "Keenable_Search",
        "config": base,
    }


def test_the_keenable_tool_always_shows_mode_as_a_required_choice_even_without_declared_parameters() -> (
    None
):
    schema = build_keenable_search_tool(_keenable(), _context()).parameters
    assert schema["required"] == ["mode"]
    assert schema["properties"]["mode"]["enum"] == ["search", "read"]
    assert {"query", "url"} <= set(schema["properties"])


def test_declared_lines_reword_or_add_but_never_remove_or_retype_mode() -> None:
    declared = "mode: my words\nlang: language"
    schema = build_keenable_search_tool(_keenable(parameters=declared), _context()).parameters
    assert schema["properties"]["mode"]["description"] == "my words"
    assert schema["properties"]["mode"]["enum"] == ["search", "read"]
    assert "lang" in schema["properties"] and schema["required"] == ["mode"]


@pytest.mark.parametrize("arguments", [{}, {"mode": ""}, {"mode": "browse"}])
async def test_a_keenable_call_without_a_valid_mode_is_told_how_to_call_again(
    arguments: dict[str, Any],
) -> None:
    tool = build_keenable_search_tool(_keenable(), _context())
    answer = await tool.run(arguments)
    assert re.match(
        r'Error: mode must be "search" or "read", got ".*"\. Call again with mode "search"', answer
    )


async def test_a_keenable_search_with_a_valid_mode_reaches_the_service(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    async def fake(
        method: str, url: str, headers: dict[str, str], body: bytes | None, **_: Any
    ) -> Any:
        seen.update(method=method, url=url, body=body, auth=headers["Authorization"])
        return SimpleNamespace(text=json.dumps({"results": [{"url": "https://example.org/a"}]}))

    monkeypatch.setattr("openartifact.agents.local_tools.guarded_exchange", fake)
    tool = build_keenable_search_tool(_keenable(), _context())
    answer = await tool.run({"mode": "search", "query": "ai news"})
    assert seen["method"] == "POST" and seen["url"].endswith("/search")
    assert json.loads(seen["body"]) == {"q": "ai news"} and seen["auth"] == "Bearer tok-SECRET-123"
    assert "example.org" in answer
