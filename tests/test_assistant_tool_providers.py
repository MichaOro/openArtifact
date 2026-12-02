"""The provider of every tool of the assistant (card 292, ADR-125 addendum): the settings page groups the tools by provider and access,
so every tool on the allow-list names its provider, from the registry and not from the page."""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.assistant import config as setting
from openartifact.assistant import registry, tools_github
from openartifact.config import Settings
from tests.agent_support import HEADERS, SECURE

OPTIONS = "/api/settings/assistant/options"


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    with TestClient(_create_app(migrated_settings.model_copy(update=SECURE)), headers=HEADERS) as c:
        yield c


def test_every_allowed_tool_has_a_known_provider() -> None:
    names = setting.allowed_tools()
    assert names
    providers = {name: registry.provider_of(name) for name in names}
    assert all(providers.values()), [n for n, p in providers.items() if not p]
    assert set(providers.values()) <= set(registry.PROVIDERS)


def test_the_github_tools_are_github_and_the_rest_is_openartifact() -> None:
    github = {tool.name for tool in tools_github.TOOLS}
    assert github
    for name in setting.allowed_tools():
        assert registry.provider_of(name) == ("github" if name in github else "openartifact")


def test_a_name_that_is_no_tool_has_no_provider() -> None:
    with pytest.raises(KeyError, match="no_such_tool"):
        registry.provider_of("no_such_tool")


def test_the_options_carry_the_provider_of_each_tool(api: TestClient) -> None:
    tools = api.get(OPTIONS).json()["tools"]
    assert [t["name"] for t in tools] == list(setting.allowed_tools())
    assert {t["provider"] for t in tools} == {"openartifact", "github"}
    assert all(t["provider"] == registry.provider_of(t["name"]) for t in tools)
    assert all(
        t["provider"] == "github" and t["kind"] == "read"
        for t in tools
        if t["name"].startswith("github_")
    )
