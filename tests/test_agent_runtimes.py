"""The runtime of an agent (ADR-116, addendum 2): which settings apply to which runtime, what is refused with which text, what a
published version freezes and how a node overrides the runtime."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.agents import runtimes
from openartifact.agents.resolve import freeze
from openartifact.agents.schemas import OVERRIDABLE, AgentConfig
from openartifact.app import _create_app
from openartifact.config import Settings
from tests.agent_support import HEADERS, SECURE, make_agent
from tests.test_agent_render import PROVIDERS

CLAUDE: dict[str, Any] = {
    "runtime": "claude_code",
    "ext_provider": "anthropic",
    "ext_secret": "ANTHROPIC_KEY",
    "model": "sonnet",
    "repo": "https://github.com/acme/site",
    "git_secret": "GITHUB_TOKEN",
}
OPEN: dict[str, Any] = {
    "runtime": "opencode",
    "ext_provider": "opencode",
    "model": "opencode/deepseek-v4.1-flash-free",
    "push": False,
}


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    with TestClient(_create_app(migrated_settings.model_copy(update=SECURE))) as client:
        client.headers.update(HEADERS)
        yield client


def _draft(api: TestClient, **fields: Any) -> Any:
    agent = api.post(
        "/api/agents", json={"name": "Coder", "draft": {"user_prompt": "Do it"}}
    ).json()
    return api.put(
        f"/api/agents/{agent['id']}/draft", json={"user_prompt": "Do it", **fields}
    ), agent


# ── what applies to which runtime ───────────────────────────────────


def test_every_new_field_is_a_node_override_and_the_default_runtime_is_internal() -> None:
    assert {"runtime", *runtimes.EXTERNAL_ONLY} <= set(OVERRIDABLE)
    config = AgentConfig()
    assert config.runtime == "internal" and config.limits_on is False
    assert all(getattr(config, key) is None for key in runtimes.EXTERNAL_ONLY)


@pytest.mark.parametrize("key", runtimes.INTERNAL_ONLY)
def test_an_external_runtime_refuses_each_setting_of_the_internal_one(key: str) -> None:
    value: Any = {
        "provider_id": "p1",
        "fallback_provider_id": "p2",
        "fallback_model": "gpt-x",
        "on_limit": "fail",
        "temperature": 1.0,
        "tool_result_chars": 1000,
        "token_budget": 5000,
        "answer_format": [{"name": "x", "type": "text"}],
        "retries": 2,
    }.get(key, 5)
    with pytest.raises(ValueError, match=f"{key} is a setting of the internal runtime"):
        AgentConfig(**{**OPEN, key: value})


def test_the_internal_runtime_refuses_a_setting_of_the_external_ones() -> None:
    with pytest.raises(ValueError, match="repo is a setting of the external runtimes"):
        AgentConfig(repo="https://github.com/acme/site")


def test_a_provider_of_another_runtime_a_bad_model_and_a_bad_address_are_refused_with_the_adapters_words() -> (
    None
):
    with pytest.raises(
        ValueError, match="The provider openrouter is not available for Claude Code"
    ):
        AgentConfig(runtime="claude_code", ext_provider="openrouter")
    with pytest.raises(ValueError, match="The model is a name such as claude-sonnet-4-5"):
        AgentConfig(**{**CLAUDE, "model": "not a model"})
    with pytest.raises(ValueError, match="The model is provider/name, such as opencode/big-pickle"):
        AgentConfig(**{**OPEN, "model": "plain"})
    with pytest.raises(ValueError, match="starts with opencode/"):
        AgentConfig(**{**OPEN, "model": "openrouter/x"})
    with pytest.raises(ValueError, match="plain address without credentials"):
        AgentConfig(**{**CLAUDE, "ext_gateway": "https://user:pw@proxy.example"})
    with pytest.raises(ValueError, match="plain https address without credentials"):
        AgentConfig(**{**CLAUDE, "repo": "git@github.com:acme/site.git"})
    with pytest.raises(ValueError, match="NAME of a stored secret"):
        AgentConfig(**{**CLAUDE, "ext_secret": "sk-ant-api03-thekeyitself"})


def test_a_reference_in_the_repository_is_not_checked_as_an_address_before_the_run() -> None:
    assert AgentConfig(**{**CLAUDE, "repo": "${card.repository}"}).repo == "${card.repository}"


def test_what_a_run_needs_is_asked_when_publishing_not_when_saving() -> None:
    draft = {"runtime": "claude_code"}
    assert runtimes.runtime_problems(draft) == []
    assert runtimes.runtime_problems(draft, complete=True) == [
        "Choose the provider of the model",
        "A run that pushes needs a repository: set the repository or switch pushing off",
        "Name the secret that holds the model key",
    ]
    assert runtimes.runtime_problems({**CLAUDE, "git_secret": None}, complete=True) == [
        "A run that pushes needs a git credential (git_secret): choose it or switch pushing off"
    ]


def test_a_repository_that_is_only_read_needs_no_git_credential() -> None:
    read_only = {**CLAUDE, "git_secret": None, "push": False}
    assert runtimes.runtime_problems(read_only, complete=True) == []
    # no repository at all is a run too (research), as long as it does not push
    assert runtimes.runtime_problems({**read_only, "repo": None}, complete=True) == []
    assert runtimes.runtime_problems({**read_only, "repo": None, "push": True}, complete=True) == [
        "A run that pushes needs a repository: set the repository or switch pushing off"
    ]


def test_only_a_free_model_of_opencodes_own_provider_needs_no_key() -> None:
    assert runtimes.runtime_problems(OPEN, complete=True) == []
    assert (
        runtimes.runtime_problems(
            {"runtime": "opencode", "ext_provider": "opencode", "push": False}, complete=True
        )
        == []
    )
    paid = {**OPEN, "model": "opencode/big-pickle"}
    assert runtimes.runtime_problems(paid, complete=True) == [
        "Name the secret that holds the model key"
    ]
    other = {**OPEN, "ext_provider": "openrouter", "model": None}
    assert (
        "The provider openrouter needs a model such as openrouter/name"
        in runtimes.runtime_problems(other, complete=True)
    )


# ── the API ─────────────────────────────────────────────────────────


def test_saving_a_draft_with_a_setting_that_does_not_apply_is_a_422_with_the_reason(
    api: TestClient,
) -> None:
    saved, _ = _draft(api, **{**CLAUDE, "max_iterations": 3})
    assert saved.status_code == 422
    assert (
        "max_iterations is a setting of the internal runtime and does not apply to Claude Code"
        in saved.text
    )


def test_publishing_an_unfinished_external_agent_is_a_422_and_a_finished_one_is_frozen_with_its_runtime(
    api: TestClient,
) -> None:
    saved, agent = _draft(api, runtime="opencode", ext_provider="openrouter")
    assert saved.status_code == 200
    assert (
        "The provider openrouter needs a model such as openrouter/name" in saved.json()["problems"]
    )
    refused = api.post(f"/api/agents/{agent['id']}/publish")
    assert refused.status_code == 422 and "Name the secret that holds the model key" in refused.text
    done = api.put(f"/api/agents/{agent['id']}/draft", json={"user_prompt": "Do it", **CLAUDE})
    assert done.status_code == 200 and done.json()["problems"] == []
    published = api.post(f"/api/agents/{agent['id']}/publish").json()
    version = api.get(f"/api/agents/{agent['id']}/versions/1").json()
    assert (
        version["config"]["runtime"] == "claude_code"
        and version["config"]["repo"] == CLAUDE["repo"]
    )
    assert published["agent"]["runtime"] == "claude_code"
    assert api.get("/api/agents").json()[0]["runtime"] == "claude_code"
    # the secret is only a name
    assert "sk-" not in api.get(f"/api/agents/{agent['id']}").text


def test_a_node_may_override_the_runtime_and_the_preview_names_the_runtime_without_asking_a_provider(
    api: TestClient,
) -> None:
    agent = make_agent(api, "Coder")
    action = api.post("/api/actions", json={"name": "Code it"}).json()
    from tests.helpers import node

    made = node(api, action, "agent", name="Code", config={"agent_id": agent["id"], **CLAUDE})
    preview = api.post(
        f"/api/agents/{agent['id']}/preview",
        json={"source": "published", "node_id": made["id"], "values": {"ticket": "T"}},
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["provider"] == "Claude Code" and body["model"] == "sonnet"
    # the agent's own provider and limits do not apply to Claude Code: nothing here asks for them
    assert body["problems"] == []


# ── freezing for a run ──────────────────────────────────────────────

INTERNAL_AGENT = {"id": "a1", "name": "Triage", "active": True, "version": 2}


def _agent(config: dict[str, Any]) -> dict[str, Any]:
    return {**INTERNAL_AGENT, "config": AgentConfig(**config).model_dump()}


def test_a_node_that_overrides_an_external_runtime_freezes_it_without_a_provider_of_openartifact() -> (
    None
):
    agent = _agent({"user_prompt": "x"})
    frozen = freeze(agent, {"agent_id": "a1", **CLAUDE}, {})  # no provider exists at all
    assert frozen["error"] is None and frozen["runtime"] == "claude_code"
    assert frozen["provider"] is None and frozen["model"] == "sonnet"
    assert frozen["settings"]["ext_secret"] == "ANTHROPIC_KEY"  # a name, never a key
    assert set(frozen["overrides"]) == set(CLAUDE)


def test_the_internal_setting_of_an_agent_a_node_moves_to_an_external_runtime_is_refused_not_ignored() -> (
    None
):
    agent = _agent({"user_prompt": "x", "limits_enabled": True, "temperature": 0.2})
    frozen = freeze(agent, {"agent_id": "a1", **CLAUDE}, PROVIDERS)
    assert frozen["error"] is not None
    assert (
        "temperature is a setting of the internal runtime and does not apply to Claude Code"
        in frozen["error"]
    )


def test_a_node_that_makes_an_external_agent_internal_is_refused_while_the_external_settings_stay() -> (
    None
):
    agent = _agent({"user_prompt": "x", **CLAUDE})
    frozen = freeze(agent, {"agent_id": "a1", "runtime": "internal"}, PROVIDERS)
    assert frozen["error"] is not None
    assert (
        "ext_secret is a setting of the external runtimes: leave it empty with the runtime internal"
        in frozen["error"]
    )


def test_an_internal_agent_is_frozen_as_before_with_its_runtime_named() -> None:
    frozen = freeze(
        _agent({"user_prompt": "x", "provider_id": "p1", "model": "m1"}),
        {"agent_id": "a1"},
        PROVIDERS,
    )
    assert (
        frozen["error"] is None
        and frozen["runtime"] == "internal"
        and frozen["provider"]["id"] == "p1"
    )


def test_tool_nodes_connected_to_an_external_agent_are_refused_not_ignored() -> None:
    from openartifact.agents.freeze import tools_problem

    frozen = freeze(_agent({"user_prompt": "x"}), {"agent_id": "a1", **CLAUDE}, {})
    assert tools_problem(frozen) is None
    frozen["tools"] = [{"node_id": "t1", "name": "Search"}]
    assert tools_problem(frozen) == (
        "The runtime Claude Code cannot use tool nodes: "
        "remove the nodes connected to the Tools port or use the internal runtime"
    )
    internal = freeze(
        _agent({"user_prompt": "x", "provider_id": "p1", "model": "m1"}),
        {"agent_id": "a1"},
        PROVIDERS,
    )
    internal["tools"] = [{"node_id": "t1"}]
    assert tools_problem(internal) is None


def test_the_catalog_lists_the_fixed_runtimes_with_the_key_variable_of_each_provider(
    api: TestClient,
) -> None:
    found = api.get("/api/agents/runtime-catalog")
    assert found.status_code == 200, found.text
    kinds = {kind["key"]: kind for kind in found.json()["runtimes"]}
    assert list(kinds) == ["internal", "claude_code", "opencode"]
    assert kinds["internal"]["providers"] == [] and kinds["internal"]["cli"] is None
    assert [
        (p["key"], p["key_variable"], p["keyless"]) for p in kinds["claude_code"]["providers"]
    ] == [("anthropic", "ANTHROPIC_API_KEY", False)]
    opencode = {p["key"]: p for p in kinds["opencode"]["providers"]}
    assert list(opencode) == ["opencode", "openrouter", "anthropic", "openai"]
    assert (
        opencode["opencode"]["keyless"] is True
        and opencode["openrouter"]["key_variable"] == "OPENROUTER_API_KEY"
    )
    assert "opencode/deepseek-v4.1-flash-free" in opencode["opencode"]["models"]
    assert kinds["claude_code"]["providers"][0]["models"][:3] == ["sonnet", "opus", "haiku"]
