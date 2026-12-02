"""The area of every OpenArtifact tool of the assistant (ADR-125 addendum, follow-up of card #292): the settings page groups the tools of
OpenArtifact by access and then by area (cards, pipelines, agents, guards, handbook), so every one of them names its area, from the
registry and not from the page. A provider without areas (GitHub) has none."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.assistant import config as setting
from openartifact.assistant import registry, tools_github
from openartifact.assistant.tool import AssistantTool
from openartifact.config import Settings
from tests.agent_support import HEADERS, SECURE

OPTIONS = "/api/settings/assistant/options"


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    with TestClient(_create_app(migrated_settings.model_copy(update=SECURE)), headers=HEADERS) as c:
        yield c


def _openartifact_tools() -> list[str]:
    return [n for n in setting.allowed_tools() if registry.provider_of(n) == "openartifact"]


def test_every_openartifact_tool_has_a_known_area() -> None:
    names = _openartifact_tools()
    assert names
    areas = {name: registry.area_of(name) for name in names}
    assert all(areas.values()), [n for n, a in areas.items() if not a]
    assert set(areas.values()) <= set(registry.AREAS)


def test_every_area_has_a_tool() -> None:
    assert {registry.area_of(n) for n in _openartifact_tools()} == set(registry.AREAS)


def test_the_github_tools_have_no_area() -> None:
    assert tools_github.TOOLS
    for tool in tools_github.TOOLS:
        assert tool.area is None
        assert registry.area_of(tool.name) is None


def test_a_name_that_is_no_tool_has_no_area() -> None:
    with pytest.raises(KeyError, match="no_such_tool"):
        registry.area_of("no_such_tool")


async def _handler(ctx: Any, args: dict[str, Any]) -> dict[str, Any]:
    return {}


def test_a_tool_without_an_area_or_with_a_wrong_one_is_refused() -> None:
    with pytest.raises(ValueError, match="needs an area"):
        AssistantTool("x", "d", {}, _handler, area=None)
    with pytest.raises(ValueError, match="unknown area 'nowhere'"):
        AssistantTool("x", "d", {}, _handler, area="nowhere")
    with pytest.raises(ValueError, match="has no areas"):
        AssistantTool("x", "d", {}, _handler, provider="github", area="cards")


def test_known_assignments() -> None:
    expected = {
        "get_artifact": "cards",
        "add_comment": "cards",
        "list_pipelines": "pipelines",
        "get_graph": "pipelines",
        "dry_run_graph": "pipelines",
        "start_pipeline": "pipelines",
        "get_agent": "agents",
        "set_agent_draft": "agents",
        "get_guard": "guards",
        "set_guard_draft": "guards",
        "search_docs": "handbook",
        "read_doc": "handbook",
        "check_updates": "handbook",
    }
    assert {name: registry.area_of(name) for name in expected} == expected


def test_the_options_carry_the_area_of_each_tool(api: TestClient) -> None:
    tools = api.get(OPTIONS).json()["tools"]
    assert [t["name"] for t in tools] == list(setting.allowed_tools())
    assert all(t["area"] == registry.area_of(t["name"]) for t in tools)
    assert all(t["area"] is None for t in tools if t["provider"] == "github")
    assert all(t["area"] in registry.AREAS for t in tools if t["provider"] == "openartifact")
