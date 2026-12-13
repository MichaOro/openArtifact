"""The draft tools of the assistant for agents and guards (card #270, ADR-125 addendum): merging into the draft, the same validation as
the REST routes, the change log with the author ``assistant`` and names only, no secrets and no external connection, nothing published,
attached or activated, and no tool that could."""

from __future__ import annotations

import json
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact import database
from openartifact.app import _create_app
from openartifact.assistant import config as setting
from openartifact.assistant import registry, tools_defs_edit
from openartifact.assistant import session as run
from openartifact.assistant.freeze import freeze_assistant
from openartifact.config import Settings
from tests.agent_support import HEADERS, SECURE, FakeLlm, fake_llm, make_agent, make_provider
from tests.helpers import post

URL = "/api/settings/assistant"
TOOLS = ("set_agent_draft", "set_guard_draft")
GUARD = {
    "name": "Cap",
    "trigger": {"type": "event", "events": ["enter"]},
    "when": {
        "type": "group",
        "mode": "all",
        "items": [{"type": "condition", "field": "runs", "op": "at_least", "value": 1}],
    },
    "consequence": "continue",
}
STORED = "stored-credential-value-4711"
TOKEN = "ghp_" + "a1B2c3D4e5" * 3


@pytest.fixture
def llm() -> Generator[FakeLlm, None, None]:
    with fake_llm() as server:
        yield server


@pytest.fixture
def api(migrated_settings: Settings, llm: FakeLlm) -> Generator[TestClient, None, None]:
    with TestClient(_create_app(migrated_settings.model_copy(update=SECURE)), headers=HEADERS) as c:
        provider = make_provider(c, llm)
        response = c.put(
            URL,
            json={
                "provider_id": provider["id"],
                "model": "small",
                "enabled_tools": list(TOOLS),
                "allow_writes": True,
            },
        )
        assert response.status_code == 200, response.text
        yield c


def use(api: TestClient, name: str, arguments: dict[str, Any]) -> tuple[bool, Any]:
    async def work() -> tuple[bool, Any]:
        async with database.new_session() as db:
            frozen = await freeze_assistant(db)
        record = await run.build_toolbox(api.app, frozen).call(  # type: ignore[arg-type]
            "c1", name, json.dumps(arguments)
        )
        return record.error, record.result if record.error else json.loads(record.result)

    assert api.portal is not None
    result: tuple[bool, Any] = api.portal.call(work)
    return result


def log(api: TestClient, kind: str, object_id: str) -> list[dict[str, Any]]:
    response = api.get(f"/api/{kind}/{object_id}/changes")
    assert response.status_code == 200, response.text
    return list(reversed(response.json()["items"]))


def draft_of(api: TestClient, agent_id: str) -> dict[str, Any]:
    return dict(api.get(f"/api/agents/{agent_id}").json()["draft"])


# ── the registry ─────────────────────────────────────────────────────


def test_the_registry_has_the_two_draft_tools_and_nothing_that_publishes_or_activates() -> None:
    names = registry.write_names()
    first = names.index(TOOLS[0])
    # after the draft tools of graphs (card #260) and before the start tool (card #271)
    assert first == 6 and names[first : first + len(TOOLS)] == TOOLS
    assert names[first + len(TOOLS) :] == ("start_pipeline",)
    assert set(TOOLS) <= set(setting.write_tools())
    bad = ("publish", "activate", "attach", "detach", "delete", "restore", "discard", "enable")
    # the tools of graphs (card #260) have their own checks: delete_node deletes a node of a draft, not an object
    assert [t.name for t in tools_defs_edit.TOOLS if any(word in t.name for word in bad)] == []
    assert all(t.writes for t in registry.ASSISTANT_WRITE_TOOLS)
    for tool in tools_defs_edit.TOOLS:
        assert tool.description.split(".")[0].endswith("; the user publishes it")
        assert tool.description.startswith("Edits the draft")


def test_write_tools_are_not_offered_without_allow_writes(api: TestClient) -> None:
    assert api.put(URL, json={"allow_writes": False}).status_code == 200

    async def names() -> list[str]:
        async with database.new_session() as db:
            frozen = await freeze_assistant(db)
        return list(run.build_toolbox(api.app, frozen)._tools)  # type: ignore[arg-type]

    assert api.portal is not None
    assert api.portal.call(names) == []
    error, text = use(api, "set_agent_draft", {"agent": "x", "fields": {"model": "m"}})
    assert error and text == "Error: there is no tool named set_agent_draft"
    options = {t["name"]: t["kind"] for t in api.get(f"{URL}/options").json()["tools"]}
    assert options["set_agent_draft"] == "write" and options["set_guard_draft"] == "write"


# ── set_agent_draft ──────────────────────────────────────────────────


def test_an_agent_draft_is_merged_and_other_fields_stay(api: TestClient) -> None:
    agent = make_agent(api, "Triage", system_prompt="Be brief.", system_prompt_enabled=True)
    before = draft_of(api, agent["id"])
    error, answer = use(
        api,
        "set_agent_draft",
        {"agent": "Triage", "fields": {"user_prompt": "New: ${input.ticket}"}},
    )
    assert not error, answer
    after = draft_of(api, agent["id"])
    assert after["user_prompt"] == "New: ${input.ticket}"
    assert {k: v for k, v in after.items() if k != "user_prompt"} == {
        k: v for k, v in before.items() if k != "user_prompt"
    }
    assert after["system_prompt"] == "Be brief." and len(after["inputs"]) == 2
    assert answer["changed_fields"] == ["user_prompt"] and answer["published_version"] == 1
    assert answer["draft_changed"] is True
    # the published version is as it was, nothing was activated
    detail = api.get(f"/api/agents/{agent['id']}").json()
    assert detail["published"]["user_prompt"].startswith("Analyse:")
    assert detail["active"] is True and detail["published_number"] == 1


def test_an_invalid_draft_is_a_tool_error_and_changes_nothing(api: TestClient) -> None:
    agent = make_agent(api, "Triage")
    before = draft_of(api, agent["id"])
    error, text = use(
        api,
        "set_agent_draft",
        {"agent": agent["id"], "fields": {"user_prompt": "changed", "temperature": 7}},
    )
    assert error and text.startswith("Error: invalid: temperature: ")
    assert "less than or equal to 2" in text and text.endswith("Nothing was changed")
    assert draft_of(api, agent["id"]) == before
    assert [e["kind"] for e in log(api, "agents", agent["id"])] == ["created", "published"]
    error, text = use(api, "set_agent_draft", {"agent": "Triage", "fields": {"colour": "red"}})
    assert error and "unknown field colour; the fields are:" in text
    error, text = use(api, "set_agent_draft", {"agent": "Nobody", "fields": {"model": "m"}})
    assert error and text == "Error: not_found: Agent not found"
    error, text = use(api, "set_agent_draft", {"agent": "Triage", "fields": {}})
    assert error and "fields is needed" in text


def test_one_entry_per_call_with_the_author_assistant_and_names_only(api: TestClient) -> None:
    agent = make_agent(api, "Triage")
    fields = {"user_prompt": "Hidden plan ${input.ticket}", "max_tokens": 300}
    assert not use(api, "set_agent_draft", {"agent": "Triage", "fields": fields})[0]
    assert not use(api, "set_agent_draft", {"agent": "Triage", "fields": {"max_tokens": 300}})[0]
    entries = log(api, "agents", agent["id"])
    saved = [e for e in entries if e["kind"] == "draft_saved"]
    assert len(saved) == 1  # the second call changed nothing
    assert saved[0]["actor_kind"] == "assistant" and saved[0]["actor_name"] == "Assistant"
    assert saved[0]["data"] == {"fields": ["max_tokens", "user_prompt"]}
    assert "Hidden plan" not in json.dumps(entries)


def test_a_plaintext_secret_is_refused_and_a_reference_is_accepted(api: TestClient) -> None:
    agent = make_agent(api, "Triage")
    assert api.put("/api/secrets/KEY", json={"value": STORED}).status_code in (200, 201)
    error, text = use(
        api, "set_agent_draft", {"agent": "Triage", "fields": {"system_prompt": f"use {TOKEN}"}}
    )
    assert error and "system_prompt looks like it holds a GitHub token" in text
    assert "${secret:NAME}" in text and TOKEN not in text
    error, text = use(
        api, "set_agent_draft", {"agent": "Triage", "fields": {"system_prompt": f"key {STORED}"}}
    )
    assert error and "the value of a stored credential" in text and STORED not in text
    assert draft_of(api, agent["id"])["system_prompt"] == ""
    error, answer = use(
        api,
        "set_agent_draft",
        {"agent": "Triage", "fields": {"system_prompt": "send with ${secret:KEY}"}},
    )
    assert not error, answer
    assert draft_of(api, agent["id"])["system_prompt"] == "send with ${secret:KEY}"


@pytest.mark.parametrize(
    "field,value",
    [
        ("runtime", "claude_code"),
        ("ext_provider", "anthropic"),
        ("ext_secret", "ANTHROPIC_KEY"),
        ("ext_gateway", "https://gateway.example.org"),
        ("git_secret", "GIT_TOKEN"),
        ("repo", "https://github.com/a/b"),
        ("branch", "export-csv"),
        ("branch_missing", "fail"),
        ("target", "integration/export"),
        ("bring_in", True),
    ],
)
def test_runtime_and_external_fields_are_refused(api: TestClient, field: str, value: Any) -> None:
    agent = make_agent(api, "Triage")
    before = draft_of(api, agent["id"])
    error, text = use(
        api, "set_agent_draft", {"agent": "Triage", "fields": {"user_prompt": "x", field: value}}
    )
    assert error and text.startswith(f"Error: {field} cannot be set by the assistant")
    assert draft_of(api, agent["id"]) == before


# ── set_guard_draft ──────────────────────────────────────────────────


def test_a_guard_draft_changes_only_the_given_fields_and_leaves_attachments(
    api: TestClient,
) -> None:
    guard = api.post("/api/guards", json=GUARD).json()
    pipeline = post(api, "/api/pipelines", name="Holder")
    attached = api.post(
        "/api/guard-attachments",
        json={"guard_id": guard["id"], "graph_id": pipeline["id"], "scope_type": "pipeline"},
    ).json()
    api.put(f"/api/guard-attachments/{attached['id']}/enabled", json={"enabled": False})
    api.post(f"/api/guards/{guard['id']}/publish")
    error, answer = use(
        api,
        "set_guard_draft",
        {"guard": "Cap", "fields": {"description": "Watches runs", "fire": "once"}},
    )
    assert not error, answer
    assert answer["changed_fields"] == ["description", "fire"] and answer["attached_to"] == 1
    assert answer["draft_changed"] is True and answer["published_version"] == 1
    now = api.get(f"/api/guards/{guard['id']}").json()
    assert now["description"] == "Watches runs" and now["fire"] == "once"
    assert now["when"] == guard["when"] and now["trigger"] == guard["trigger"]
    assert [(a["id"], a["enabled"]) for a in now["attachments"]] == [(attached["id"], False)]
    entries = [e for e in log(api, "guards", guard["id"]) if e["kind"] == "settings_changed"]
    assert len(entries) == 1 and entries[0]["actor_kind"] == "assistant"
    assert entries[0]["data"] == {"fields": ["description", "fire"]}
    assert "Watches runs" not in json.dumps(entries)


def test_a_guard_error_changes_nothing_and_run_action_needs_an_action(api: TestClient) -> None:
    guard = api.post("/api/guards", json=GUARD).json()
    error, text = use(
        api, "set_guard_draft", {"guard": guard["id"], "fields": {"consequence": "teleport"}}
    )
    assert error and text.startswith("Error: invalid: consequence")
    error, text = use(
        api, "set_guard_draft", {"guard": "Cap", "fields": {"consequence": "run_action"}}
    )
    assert error and "consequence run_action needs an action_id" in text
    error, text = use(api, "set_guard_draft", {"guard": "Cap", "fields": {"enabled": True}})
    assert error and "unknown field enabled" in text
    error, text = use(api, "set_guard_draft", {"guard": "Nope", "fields": {"fire": "once"}})
    assert error and text == "Error: not_found: No guard 'Nope'"
    error, text = use(api, "set_guard_draft", {"guard": "Cap", "fields": {"description": TOKEN}})
    assert error and "description looks like it holds a GitHub token" in text
    assert api.get(f"/api/guards/{guard['id']}").json()["consequence"] == "continue"
    assert [e["kind"] for e in log(api, "guards", guard["id"])] == ["created"]
