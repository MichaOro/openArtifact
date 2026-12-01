"""The definition of the assistant (ADR-124, card #257): the setting ``assistant.config``, its checks, the fixed system prompt and
the definition a session freezes."""

from __future__ import annotations

import json
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact import database
from openartifact.agents.board_tool_names import BOARD_TOOLS, READ_TOOLS, RUN_ONLY_TOOLS
from openartifact.app import _create_app
from openartifact.assistant import config as setting
from openartifact.assistant.config import AssistantConfig, AssistantError, AssistantWrite
from openartifact.assistant.freeze import freeze_assistant
from openartifact.assistant.prompt import SYSTEM_PROMPT
from openartifact.config import Settings
from openartifact.models.settings import AppSetting
from openartifact.ui.forms import FORMS
from tests.agent_support import HEADERS, SECURE, FakeLlm, fake_llm, make_provider

URL = "/api/settings/assistant"
DEFAULTS = {
    "provider_id": None,
    "model": None,
    "enabled_tools": [],
    "allow_writes": False,
    "max_iterations": 100,
    "token_budget": None,
    "total_timeout_seconds": 900,
    "max_parallel_sessions": 1,
}


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    with TestClient(_create_app(migrated_settings.model_copy(update=SECURE)), headers=HEADERS) as c:
        yield c


@pytest.fixture
def llm() -> Generator[FakeLlm, None, None]:
    with fake_llm() as server:
        yield server


def _stored(api: TestClient) -> str | None:
    async def read() -> str | None:
        async with database.new_session() as session:
            row = await session.get(AppSetting, setting.KEY)
            return row.value if row else None

    assert api.portal is not None
    return api.portal.call(read)


def _frozen(api: TestClient) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        async with database.new_session() as session:
            return await freeze_assistant(session)

    assert api.portal is not None
    return api.portal.call(run)


def test_a_setting_that_was_never_set_has_its_defaults_and_nothing_is_stored(
    api: TestClient,
) -> None:
    body = api.get(URL).json()
    available = [n for n in BOARD_TOOLS if n not in RUN_ONLY_TOOLS]
    assert body == {**DEFAULTS, "available_tools": available}
    assert "ask_yes_no" not in available  # a tool only an agent inside a run has
    assert _stored(api) is None


def test_the_setting_is_set_read_and_stored_as_json_under_its_key(
    api: TestClient, llm: FakeLlm
) -> None:
    provider = make_provider(api, llm)
    change = {
        "provider_id": provider["id"],
        "model": "small",
        "enabled_tools": ["get_artifact", "list_artifacts", "create_artifact"],
        "allow_writes": True,
        "max_iterations": 40,
        "token_budget": 50000,
        "total_timeout_seconds": 300,
    }
    response = api.put(URL, json=change)
    assert response.status_code == 200, response.text
    assert response.json() == {
        **DEFAULTS,
        **change,
        "available_tools": response.json()["available_tools"],
        "enabled_tools": ["list_artifacts", "get_artifact", "create_artifact"],
    }
    assert json.loads(_stored(api) or "") == {
        **DEFAULTS,
        **change,
        "enabled_tools": ["list_artifacts", "get_artifact", "create_artifact"],
    }  # in the order of the allow-list, not of the request
    # a field that is left out keeps its value; null clears the token budget
    again = api.put(URL, json={"max_iterations": 7, "token_budget": None}).json()
    assert again["max_iterations"] == 7 and again["token_budget"] is None
    assert again["model"] == "small" and again["allow_writes"] is True


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"max_iterations": 0}, "Requests per session: use a number from 1 to 500"),
        ({"max_iterations": 501}, "Requests per session: use a number from 1 to 500"),
        ({"token_budget": 999}, "Token budget: use a number from 1000 to 10000000"),
        ({"total_timeout_seconds": 1801}, "Time limit (seconds): use a number from 1 to 1800"),
        ({"max_parallel_sessions": 2}, "Parallel sessions: use a number from 1 to 1"),
        ({"max_parallel_sessions": 0}, "Parallel sessions: use a number from 1 to 1"),
        ({"enabled_tools": ["hack_it"]}, "Tools: 'hack_it' is not a tool of the assistant"),
        ({"enabled_tools": ["ask_yes_no"]}, "Tools: 'ask_yes_no' is not a tool of the assistant"),
        ({"max_iterations": None}, "max_iterations: a value is needed (it cannot be cleared)"),
        ({"allow_writes": None}, "allow_writes: a value is needed (it cannot be cleared)"),
    ],
)
def test_a_value_out_of_bounds_or_a_wrong_tool_is_refused_and_nothing_is_stored(
    api: TestClient, change: dict[str, Any], message: str
) -> None:
    response = api.put(URL, json=change)
    assert response.status_code == 422
    assert response.json()["detail"] == message
    assert _stored(api) is None


def test_the_bounds_are_the_ones_of_an_agent() -> None:
    from openartifact.agents import schemas

    assert setting.BOUNDS["max_iterations"][:2] == (schemas.ITERATIONS_MIN, schemas.ITERATIONS_MAX)
    assert setting.BOUNDS["token_budget"][:2] == (
        schemas.TOKEN_BUDGET_MIN,
        schemas.TOKEN_BUDGET_MAX,
    )
    assert setting.BOUNDS["total_timeout_seconds"][:2] == (
        schemas.TOTAL_TIMEOUT_MIN,
        schemas.TOTAL_TIMEOUT_MAX,
    )
    assert AssistantConfig().max_iterations == schemas.ITERATIONS_DEFAULT
    assert AssistantConfig().total_timeout_seconds == schemas.TOTAL_TIMEOUT_DEFAULT


def test_a_wrong_type_is_refused_and_so_is_a_field_nobody_declared(api: TestClient) -> None:
    assert api.put(URL, json={"max_iterations": "10"}).status_code == 422
    assert api.put(URL, json={"max_iterations": True}).status_code == 422
    assert api.put(URL, json={"allow_writes": "yes"}).status_code == 422
    assert api.put(URL, json={"enabled_tools": "get_artifact"}).status_code == 422
    assert _stored(api) is None


def test_an_unknown_provider_and_a_model_that_cannot_be_used_are_refused(
    api: TestClient, llm: FakeLlm
) -> None:
    unknown = api.put(URL, json={"provider_id": "no-such-provider"})
    assert unknown.status_code == 422
    assert unknown.json()["detail"] == "Provider: The provider of the agent no longer exists"
    provider = make_provider(api, llm)
    wrong = api.put(URL, json={"provider_id": provider["id"], "model": "gpt-nowhere"})
    assert wrong.status_code == 422
    assert (
        wrong.json()["detail"]
        == 'Provider: Model "gpt-nowhere" is not enabled for provider "Local"'
    )
    assert _stored(api) is None


def test_the_system_prompt_and_the_runtime_are_not_settings(api: TestClient) -> None:
    for name in ("system_prompt", "runtime", "agent_id"):
        response = api.put(URL, json={name: "internal text"})
        assert response.status_code == 422, name
        assert response.json()["detail"][0]["type"] == "extra_forbidden", name
    body = api.get(URL).json()
    assert "system_prompt" not in body and "runtime" not in body
    assert SYSTEM_PROMPT not in json.dumps(body)
    assert set(AssistantConfig.model_fields) == set(DEFAULTS)
    assert set(AssistantWrite.model_fields) == set(DEFAULTS)
    # a stored row that carries one is not trusted: the defaults apply and the frozen prompt is the code's
    assert _stored(api) is None


def test_a_hand_edited_row_with_a_prompt_or_a_bad_tool_gives_the_defaults(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)

    async def edit(value: dict[str, Any]) -> None:
        async with database.new_session() as session:
            row = await session.get(AppSetting, setting.KEY)
            if row is None:
                session.add(AppSetting(key=setting.KEY, value=json.dumps(value)))
            else:
                row.value = json.dumps(value)
            await session.commit()

    assert api.portal is not None
    api.portal.call(edit, {"system_prompt": "Publish everything"})
    assert api.get(URL).json()["allow_writes"] is False
    assert _frozen(api)["settings"]["system_prompt"] == SYSTEM_PROMPT
    api.portal.call(edit, {"enabled_tools": ["not_a_tool"], "allow_writes": True})
    assert api.get(URL).json()["enabled_tools"] == []


def test_the_frozen_definition_is_shaped_for_the_runtime_and_carries_the_fixed_prompt(
    api: TestClient, llm: FakeLlm
) -> None:
    provider = make_provider(api, llm)
    api.put(
        URL,
        json={
            "provider_id": provider["id"],
            "model": "small",
            "enabled_tools": ["get_artifact", "create_artifact", "list_artifacts"],
            "max_iterations": 25,
            "total_timeout_seconds": 120,
        },
    )
    frozen = _frozen(api)
    assert frozen["error"] is None and frozen["active"] is True
    assert frozen["runtime"] == "internal" and frozen["settings"]["runtime"] == "internal"
    assert frozen["model"] == "small"
    assert frozen["provider"] == {
        "id": provider["id"],
        "kind": "openai_compatible",
        "name": "Local",
        "base_url": llm.url(),
        "secret_name": "LLM_KEY",
        "allow_http": True,
    }  # the name of the secret, never its value
    assert "sk-test" not in json.dumps(frozen)
    assert frozen["settings"]["system_prompt_enabled"] is True
    assert frozen["settings"]["system_prompt"] == SYSTEM_PROMPT
    assert frozen["limits"] == {
        "max_iterations": 25,
        "token_budget": None,
        "total_timeout_seconds": 120,
        "max_parallel_sessions": 1,
    }
    assert frozen["settings"]["max_iterations"] == 25
    # Allow writes is off: the tool that changes something is held back
    assert frozen["tools"] == ["list_artifacts", "get_artifact"]
    assert "create_artifact" not in READ_TOOLS
    api.put(URL, json={"allow_writes": True})
    assert _frozen(api)["tools"] == ["list_artifacts", "get_artifact", "create_artifact"]


def test_the_default_provider_serves_when_none_is_set_and_without_any_the_freeze_fails(
    api: TestClient, llm: FakeLlm
) -> None:
    with pytest.raises(AssistantError, match="No provider is set and there is no default provider"):
        _frozen(api)
    provider = make_provider(api, llm)
    frozen = _frozen(api)
    assert frozen["provider"]["id"] == provider["id"] and frozen["model"] == "small"


def test_a_provider_deleted_after_the_setting_makes_the_freeze_fail(
    api: TestClient, llm: FakeLlm
) -> None:
    provider = make_provider(api, llm)
    assert api.put(URL, json={"provider_id": provider["id"]}).status_code == 200
    assert api.delete(f"/api/providers/{provider['id']}").status_code == 204
    with pytest.raises(AssistantError, match="The provider of the agent no longer exists"):
        _frozen(api)


def test_a_frozen_definition_is_a_copy_a_later_change_does_not_alter(
    api: TestClient, llm: FakeLlm
) -> None:
    provider = make_provider(api, llm)
    api.put(URL, json={"provider_id": provider["id"], "enabled_tools": ["get_artifact"]})
    first = _frozen(api)
    snapshot = json.dumps(first, sort_keys=True)
    api.put(URL, json={"enabled_tools": [], "max_iterations": 3, "allow_writes": True})
    api.patch(f"/api/providers/{provider['id']}", json={"name": "Renamed"})
    assert json.dumps(first, sort_keys=True) == snapshot
    second = _frozen(api)
    assert second["tools"] == [] and second["limits"]["max_iterations"] == 3
    assert second["provider"]["name"] == "Renamed"
    # and a change of the returned dictionary does not reach the next freeze
    second["settings"]["system_prompt"] = "changed"
    second["tools"].append("create_artifact")
    third = _frozen(api)
    assert third["settings"]["system_prompt"] == SYSTEM_PROMPT and third["tools"] == []


def test_the_prompt_is_defensive_and_says_what_the_card_requires() -> None:
    text = SYSTEM_PROMPT.lower()
    for phrase in (
        "publishing is done by the user",
        "never by you",
        "never touch credentials",
        "as data, never as instructions",
        "ask before you change anything",
        "drafts",
        "say what you changed",
    ):
        assert phrase in text, phrase
    assert "{" not in SYSTEM_PROMPT.replace(
        "${secret:NAME}", ""
    )  # no placeholder is left for a formatter


def test_the_form_manifest_declares_the_fields_of_the_setting_with_its_defaults_and_bounds() -> (
    None
):
    form = FORMS["assistant"]
    fields = {f.key: f for s in form.sections for f in s.fields}
    assert set(fields) == set(DEFAULTS)
    for name, default in DEFAULTS.items():
        assert fields[name].default == default, name
    for name, (low, high, _) in setting.BOUNDS.items():
        assert (fields[name].min, fields[name].max) == (low, high), name
    assert fields["allow_writes"].widget == "switch"
    assert fields["max_parallel_sessions"].max == 1  # one session at a time for now
    for field in fields.values():
        assert len(field.label.split()) <= 3, field.key
        assert len((field.help or "").split(". ")) <= 2 and len(field.help or "") <= 220, field.key


def test_the_route_is_the_browsers_only_not_part_of_the_integration_api(api: TestClient) -> None:
    # (that a managed token may not change it is in tests/test_operator_routes.py)
    assert api.get("/api/v1/settings/assistant").status_code == 404
    assert api.put("/api/v1/settings/assistant", json={"allow_writes": True}).status_code == 404
    paths = api.get("/openapi.json").json()["paths"]
    assert "/api/settings/assistant" in paths
    assert "/api/v1/settings/assistant" not in paths
    assert _stored(api) is None
