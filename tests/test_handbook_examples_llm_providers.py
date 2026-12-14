"""The chapter 13 of the handbook (``llm-providers*.md``): its front matter follows the contract, and the messages and rules the pages state are
what the application does, with a fake model (a small OpenAI-compatible server that answers from a script; no real model, no network)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.agents import completion as completion_module
from openartifact.agents.client import _STATUS_TEXT
from openartifact.agents.resolve import ProviderInfo, pick_provider
from tests.agent_support import (
    HEADERS,
    FakeLlm,
    completion,
    make_agent,
    make_provider,
    put_secret,
)
from tests.handbook_examples import Block, check_page, parse_blocks, split_front_matter
from tests.test_agent_node import _ask, _flow, _run, _step, quick_retries
from tests.test_for_each import api, llm
from tests.test_provider_zen import zen

__all__ = ["api", "llm", "quick_retries", "zen"]  # fixtures used by name

HANDBOOK = Path(__file__).parent.parent / "docs" / "handbook"
PAGES = {
    "llm-providers": 1300,
    "llm-providers-setup": 1310,
    "llm-providers-models": 1320,
    "llm-providers-errors": 1330,
}
TEXTS = {
    name: split_front_matter((HANDBOOK / f"{name}.md").read_text(encoding="utf-8"))[1]
    for name in PAGES
}
BLOCKS: dict[str, list[Block]] = {name: parse_blocks(text) for name, text in TEXTS.items()}


def expected(page: str, name: str) -> str:
    """The text of the block ``expected=NAME`` of the page."""
    (block,) = [b for b in BLOCKS[page] if b.attrs.get("expected") == name]
    return block.text.strip("\n")


@pytest.mark.parametrize("name", list(PAGES))
def test_the_front_matter_follows_the_contract_of_the_handbook(name: str) -> None:
    meta = check_page(HANDBOOK / f"{name}.md")
    assert (meta["id"], meta["order"], meta["since"]) == (name, PAGES[name], "0.1.0")


def create(api: TestClient, llm: FakeLlm, **changes: Any) -> Any:
    body = {
        "kind": "openai_compatible",
        "name": "Local",
        "base_url": llm.url(),
        "secret_name": "LLM_KEY",
        "allow_http": True,
        **changes,
    }
    return api.post("/api/providers", json=body, headers=HEADERS)


def detail(response: Any) -> str:
    assert response.status_code in (409, 422, 502), response.text
    return str(response.json()["detail"])


# ── adding a provider ────────────────────────────────────────────────


def test_the_refusals_of_the_dialog_are_the_messages_of_the_page(
    api: TestClient, llm: FakeLlm
) -> None:
    put_secret(api)
    assert detail(create(api, llm, allow_http=False)) == expected("llm-providers-setup", "err-http")
    assert detail(create(api, llm, base_url="ftp://x")) == expected(
        "llm-providers-setup", "err-address"
    )
    assert detail(create(api, llm, base_url="http://u:p@x/v1")) == expected(
        "llm-providers-setup", "err-address-user"
    )
    assert detail(create(api, llm, secret_name="NOPE")) == expected(
        "llm-providers-setup", "err-secret-missing"
    )
    assert detail(create(api, llm, base_url=llm.url("/denied"))) == expected(
        "llm-providers-setup", "err-key-refused"
    )
    assert detail(create(api, llm, base_url=llm.url("/nomodels"))) == expected(
        "llm-providers-setup", "err-no-models"
    )
    assert detail(create(api, llm, base_url=llm.url("/html"))) == expected(
        "llm-providers-setup", "err-no-models"
    ), "a web page is no model list"
    assert detail(create(api, llm, secret_name="lower case")) == (
        "A secret name has capitals, digits and underscores and starts with a letter"
    )
    assert create(api, llm, name="x" * 61).status_code == 422, "a name has at most 60 characters"


def test_openrouter_needs_a_secret_has_a_fixed_address_and_only_one(
    api: TestClient, llm: FakeLlm
) -> None:
    put_secret(api)
    page = "llm-providers-setup"
    no_secret = api.post(
        "/api/providers", json={"kind": "openrouter", "name": "OR"}, headers=HEADERS
    )
    assert detail(no_secret) == expected(page, "err-openrouter-secret")
    with_address = api.post(
        "/api/providers",
        json={"kind": "openrouter", "name": "OR", "secret_name": "LLM_KEY", "base_url": "http://x"},
        headers=HEADERS,
    )
    assert detail(with_address) == expected(page, "err-openrouter-address")
    with_models = api.post(
        "/api/providers",
        json={
            "kind": "openrouter",
            "name": "OR",
            "secret_name": "LLM_KEY",
            "models": [{"model_id": "m"}],
        },
        headers=HEADERS,
    )
    assert with_models.status_code == 422
    settings = api.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        db.execute(
            "INSERT INTO llm_providers (id, kind, name, secret_name, allow_http, is_default,"
            " created_at, updated_at) VALUES ('or', 'openrouter', 'Router', 'LLM_KEY', 0, 0,"
            " CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        )
    twice = api.post(
        "/api/providers",
        json={"kind": "openrouter", "name": "OR2", "secret_name": "LLM_KEY"},
        headers=HEADERS,
    )
    assert detail(twice) == expected(page, "err-openrouter-twice")


def test_the_section_opencode_zen_is_what_the_application_says_and_does(
    api: TestClient, zen: FakeLlm
) -> None:
    """The refusals of the section, and the one step of the test that OpenRouter does not have: a completion of one token to a model of the service's list."""
    from tests.test_provider_zen import CHEAPEST

    page = "llm-providers-setup"
    put_secret(api, "ZEN_KEY")
    base = {"kind": "opencode_zen", "name": "Zen"}

    def post(**changes: Any) -> Any:
        return api.post("/api/providers", json={**base, **changes}, headers=HEADERS)

    assert detail(post()) == expected(page, "err-zen-secret")
    assert detail(post(secret_name="ZEN_KEY", base_url="https://x.example")) == expected(
        page, "err-zen-address"
    )
    assert detail(post(secret_name="ZEN_KEY", interfaces=_messages_of(zen))) == expected(
        page, "err-zen-interfaces"
    )
    assert detail(post(secret_name="ZEN_KEY", is_default=True)) == expected(page, "err-zen-default")
    created = post(secret_name="ZEN_KEY")
    assert created.status_code == 201, created.text
    assert detail(post(name="Second", secret_name="ZEN_KEY")) == expected(page, "err-zen-twice")
    tested = api.post(
        "/api/providers/test", json={**base, "secret_name": "ZEN_KEY"}, headers=HEADERS
    )
    assert [s["name"] for s in tested.json()["steps"]] == ["secret", "models", "completion"]
    call = zen.completions()[-1]["json"]
    assert (call["model"], call["max_tokens"]) == (CHEAPEST, 1)


def test_the_address_the_page_shows_for_opencode_zen_is_the_fixed_one_of_the_code() -> None:
    from openartifact.agents.client import OPENCODE_ZEN_URL

    assert expected("llm-providers-setup", "zen-address") == OPENCODE_ZEN_URL


def _messages_of(llm: FakeLlm) -> dict[str, Any]:
    return {"anthropic_messages": {"base_url": llm.base(), "key_header": "bearer"}}


def test_the_sentence_for_another_runtime_is_the_one_of_the_page() -> None:
    from tests.test_provider_zen import NOT_FOR_OTHERS, ZEN_ONLY

    provider, _, problems = pick_provider({"provider_id": "z1", "model": "kimi-k3"}, None, ZEN_ONLY)
    assert provider is not None
    assert problems == [expected("llm-providers-setup", "err-zen-other")] == [NOT_FOR_OTHERS]


def test_the_connection_test_has_the_steps_the_page_lists(api: TestClient, llm: FakeLlm) -> None:
    put_secret(api)
    body = {
        "kind": "openai_compatible",
        "name": "t",
        "base_url": llm.url(),
        "secret_name": "LLM_KEY",
        "allow_http": True,
    }
    result = api.post("/api/providers/test", json=body, headers=HEADERS).json()
    assert [(s["name"], s["message"]) for s in result["steps"]] == [
        ("secret", "Secret LLM_KEY is stored"),
        ("models", "/models lists 2 models in the OpenAI format"),
    ]
    assert result["ok"] is True
    assert result["warnings"] == [
        "The address uses http: the API key and every prompt travel unencrypted. Use it only for an"
        " endpoint on this host or in a network you trust."
    ]
    assert not llm.completions(), "a list of models needs no chat request"
    by_hand = {
        **body,
        "base_url": llm.url("/nomodels"),
        "models": [{"model_id": "m1"}],
    }
    llm.hits.clear()
    result = api.post("/api/providers/test", json=by_hand, headers=HEADERS).json()
    assert [s["name"] for s in result["steps"]] == ["secret", "models", "completion"]
    assert result["steps"][2]["message"] == (
        'A minimal chat completion with model "m1" was answered in the OpenAI format'
    )
    (hit,) = llm.completions()
    assert hit["json"]["max_tokens"] == 1 and hit["json"]["model"] == "m1"
    assert (
        api.post("/api/providers/test", json={**body, "name": "n"}, headers=HEADERS).status_code
        == 200
    ), "a test saves nothing"
    assert api.get("/api/providers").json() == []


def test_the_litellm_example_of_the_page_is_two_addresses_of_one_host_and_the_provider_takes_both(
    api: TestClient, llm: FakeLlm
) -> None:
    """The two lines of the page are run against the stand-in, which answers both interfaces on one host and port as a LiteLLM does:
    the addresses of the page with ``litellm:4000`` replaced by the stand-in's, the provider is saved and each interface is called at
    its own path."""
    page = "llm-providers-setup"
    lines = [line.split() for line in expected(page, "litellm-example").splitlines()]
    openai = next(parts[-1] for parts in lines if parts[:2] == ["OpenAI", "chat"])
    messages = next(parts[-1] for parts in lines if parts[:2] == ["Anthropic", "Messages"])
    assert (openai, messages) == ("http://litellm:4000/v1", "http://litellm:4000")
    assert openai == messages + "/v1", "the first is the second with its /v1"
    here = f"127.0.0.1:{llm.port}"
    put_secret(api)
    made = create(
        api,
        llm,
        base_url=openai.replace("litellm:4000", here),
        interfaces={"anthropic_messages": {"base_url": messages.replace("litellm:4000", here)}},
    )
    assert made.status_code == 201, made.text
    assert made.json()["interfaces"] == {
        "anthropic_messages": {"base_url": f"http://{here}", "key_header": "bearer"}
    }
    assert [(h["method"], h["path"]) for h in llm.hits] == [
        ("GET", "/v1/models"),
        ("POST", "/v1/messages"),
    ], "the Base URL has its /v1, the second address gets /v1/messages added"


def test_the_refusals_and_steps_of_a_second_interface_are_the_messages_of_the_page(
    api: TestClient, llm: FakeLlm
) -> None:
    page = "llm-providers-setup"
    put_secret(api)
    state = {"anthropic_messages": {"base_url": llm.base()}}
    # the step the page lists
    result = api.post(
        "/api/providers/test", json={**_page_body(llm), "interfaces": state}, headers=HEADERS
    ).json()
    assert [s["name"] for s in result["steps"]] == ["secret", "models", "messages"]
    assert result["steps"][2]["message"] == (
        'A minimal request to /v1/messages with model "small" was answered in the Anthropic Messages format'
    )
    assert 'A minimal request to /v1/messages with model "small" was answered' in TEXTS[page]
    # the key form that is not accepted, the address that is not found
    llm.messages_wants = "x-api-key"
    assert detail(create(api, llm, interfaces=state)) == expected(page, "err-messages-key")
    llm.messages_wants = None
    llm.messages_status = 404
    assert detail(create(api, llm, interfaces=state)) == expected(page, "err-messages-address")
    # OpenRouter offers its own interface only
    refused = api.post(
        "/api/providers",
        json={"kind": "openrouter", "name": "OR", "secret_name": "LLM_KEY", "interfaces": state},
        headers=HEADERS,
    )
    assert detail(refused) == expected(page, "err-openrouter-interfaces")
    assert api.get("/api/providers").json() == []


def _page_body(llm: FakeLlm) -> dict[str, Any]:
    return {
        "kind": "openai_compatible",
        "name": "t",
        "base_url": llm.url(),
        "secret_name": "LLM_KEY",
        "allow_http": True,
    }


def test_a_saved_provider_is_tested_again_changed_and_deleted_as_the_page_says(
    api: TestClient, llm: FakeLlm
) -> None:
    page = "llm-providers-setup"
    provider = make_provider(api, llm)
    assert provider["check_ok"] is True and provider["is_default"] is True
    assert provider["warnings"], "an http address keeps its warning"
    again = api.post(f"/api/providers/{provider['id']}/test", headers=HEADERS)
    assert again.status_code == 200 and again.json()["ok"] is True
    assert detail(create(api, llm, name="Local")) == 'A provider named "Local" exists already'
    second = create(api, llm, name="Second", is_default=True)
    assert second.status_code == 201
    flags = {p["name"]: p["is_default"] for p in api.get("/api/providers").json()}
    assert flags == {"Local": False, "Second": True}, "one default provider at most"
    # a changed secret is tested before it is saved
    refused = api.patch(
        f"/api/providers/{second.json()['id']}", json={"secret_name": "NOPE"}, headers=HEADERS
    )
    assert detail(refused) == expected(page, "err-secret-missing")
    # a provider named by an agent cannot be deleted
    make_agent(api, "Triage", provider_id=provider["id"])
    blocked = api.delete(f"/api/providers/{provider['id']}", headers=HEADERS)
    assert detail(blocked) == expected(page, "err-in-use")
    assert api.delete(f"/api/providers/{second.json()['id']}", headers=HEADERS).status_code == 204


def test_the_limits_of_the_page_are_the_limits_of_the_code() -> None:
    from openartifact.agents.schemas import MAX_MODELS_PER_PROVIDER, MAX_PROVIDERS, MODEL_ID_MAX

    assert (MAX_PROVIDERS, MAX_MODELS_PER_PROVIDER, MODEL_ID_MAX) == (50, 2000, 200)
    assert "At most 50 providers" in TEXTS["llm-providers-setup"]
    assert "at most 2000 models" in TEXTS["llm-providers-setup"]
    assert "200 characters" in TEXTS["llm-providers-models"]
    from openartifact.agents.providers import CHECK_TIMEOUT_SECONDS

    assert CHECK_TIMEOUT_SECONDS == 45 and "at most 45 seconds" in TEXTS["llm-providers-setup"]


def test_the_labels_of_the_dialog_are_the_ones_the_page_names() -> None:
    en = json.loads(
        (Path(__file__).parent.parent / "openartifact" / "i18n" / "locales" / "en.json").read_text(
            encoding="utf-8"
        )
    )
    shown = set(en.values())
    for label in (
        "New provider",
        "OpenAI-compatible endpoint",
        "Base URL",
        "Secret with the API key",
        "API key",
        "Models defined by hand",
        "Test connection",
        "Test and save",
        "Refresh models",
        "Make default",
        "Add model",
        "Filter models",
        "Connection tested",
        "Last test failed",
        "No longer listed",
        "By hand",
        "LLM providers",
        "Default",
        "Test",
        "OpenCode Zen",
        "Address (fixed)",
        "Interfaces",
        "OpenAI chat",
        "Anthropic Messages",
        "Key form for Anthropic Messages",
        "Authorization: Bearer",
        "x-api-key",
    ):
        assert label in shown, label
    assert any(text.startswith("Allow unencrypted connection (HTTP)") for text in shown), (
        "the tick of the dialog"
    )
    assert en["agents.providers_page.use_model_model_id"] == "Use model {model_id}"
    assert en["agents.providers_page.models_enabled_length_switched"] == (
        "Models: {enabled} of {length} switched on"
    )
    assert en["agents.view.provider_name"] == "Provider: {name}"
    assert en["agents.providers_page.name_secret_api_key_stored"] == (
        "Name the secret the API key is stored in."
    )
    assert en["nav.providers.label"] == "LLM providers" and en["nav.settings.label"] == "Settings"


# ── models ───────────────────────────────────────────────────────────


def models(provider: dict[str, Any]) -> dict[str, tuple[bool, bool, str]]:
    return {m["model_id"]: (m["enabled"], m["available"], m["source"]) for m in provider["models"]}


def test_fetched_models_start_off_refresh_adds_them_off_and_keeps_the_gone_ones(
    api: TestClient, llm: FakeLlm
) -> None:
    page = "llm-providers-models"
    provider = make_provider(api, llm, default_model=None)
    assert models(provider) == {
        "small": (False, True, "fetched"),
        "large": (False, True, "fetched"),
    }
    assert provider["default_model"] is None
    llm.models = {"data": [{"id": "small"}, {"id": "huge"}]}
    refreshed = api.post(f"/api/providers/{provider['id']}/models/refresh", headers=HEADERS).json()
    assert models(refreshed) == {
        "small": (False, True, "fetched"),
        "huge": (False, True, "fetched"),
        "large": (False, False, "fetched"),
    }, "a new model is off, a gone one stays and is no longer listed"
    # models by hand
    added = api.post(
        f"/api/providers/{provider['id']}/models", json={"model_id": "hand"}, headers=HEADERS
    )
    assert models(added.json())["hand"] == (True, True, "manual")
    again = api.post(
        f"/api/providers/{provider['id']}/models", json={"model_id": "hand"}, headers=HEADERS
    )
    assert detail(again) == expected(page, "err-model-exists")
    fetched = next(m for m in refreshed["models"] if m["model_id"] == "small")
    refused = api.delete(f"/api/providers/{provider['id']}/models/{fetched['id']}", headers=HEADERS)
    assert detail(refused) == expected(page, "err-model-fetched")
    # a default model switches nothing by itself on in the dialog, but is a model of the provider
    wrong = api.patch(
        f"/api/providers/{provider['id']}", json={"default_model": "zzz"}, headers=HEADERS
    )
    assert detail(wrong) == '"zzz" is not a model of the provider'
    assert detail(create(api, llm, name="Other", default_model="zzz")) == expected(
        page, "err-default-not-model"
    )
    manual = next(m for m in added.json()["models"] if m["model_id"] == "hand")
    api.patch(f"/api/providers/{provider['id']}", json={"default_model": "hand"}, headers=HEADERS)
    named = api.delete(f"/api/providers/{provider['id']}/models/{manual['id']}", headers=HEADERS)
    assert detail(named).startswith("The model is in use: ")
    api.patch(f"/api/providers/{provider['id']}", json={"default_model": None}, headers=HEADERS)
    gone = api.delete(f"/api/providers/{provider['id']}/models/{manual['id']}", headers=HEADERS)
    assert gone.status_code == 204


def test_a_server_without_a_model_list_cannot_refresh(api: TestClient, llm: FakeLlm) -> None:
    put_secret(api)
    made = create(api, llm, base_url=llm.url("/nomodels"), models=[{"model_id": "m1"}])
    assert made.status_code == 201
    refused = api.post(f"/api/providers/{made.json()['id']}/models/refresh", headers=HEADERS)
    assert detail(refused) == (
        "HTTP 404: the endpoint has no /models. Define the models of this provider by hand."
    )
    assert (
        "HTTP 404: the endpoint has no /models. Define the models" in TEXTS["llm-providers-models"]
    )


def test_who_decides_the_provider_and_the_model_is_the_table_of_the_page() -> None:
    def provider(key: str, default: str, ids: tuple[str, ...]) -> ProviderInfo:
        return ProviderInfo(
            key, "openai_compatible", key.upper(), f"http://{key}/v1", None, False, default,
            key == "a", frozenset(ids),
        )  # fmt: skip

    providers = {
        "a": provider("a", "a-def", ("a-def", "a-own", "shared")),
        "b": provider("b", "b-def", ("b-def", "shared")),
    }

    def chosen(
        agent: dict[str, Any], node: dict[str, Any] | None = None
    ) -> tuple[str | None, str | None]:
        found, model, problems = pick_provider(agent, node, providers)
        assert not problems, problems
        return (found.id if found else None, model)

    assert chosen({}) == ("a", "a-def"), "nothing set: the default provider and its default model"
    assert chosen({"model": "a-own"}) == ("a", "a-own"), "the model of the agent"
    assert chosen({"provider_id": "b"}) == ("b", "b-def")
    assert chosen({"provider_id": "b", "model": "shared"}) == ("b", "shared")
    assert chosen({"provider_id": "b", "model": "shared"}, {"model": "b-def"}) == ("b", "b-def"), (
        "the node's model wins"
    )
    assert chosen({"provider_id": "b", "model": "shared"}, {"provider_id": "a"}) == (
        "a",
        "a-def",
    ), "a node that sets a provider only does not inherit the agent's model"
    assert chosen({"provider_id": "a", "model": "a-own"}, {"provider_id": "a"}) == ("a", "a-own")
    assert chosen({"provider_id": "a", "model": "a-own"}, {"model": "shared"}) == ("a", "shared"), (
        "a node that sets a model only uses the agent's provider"
    )
    assert chosen({"model": "a-own"}, {"provider_id": "b"}) == ("b", "b-def"), (
        "no provider on the agent means the default one, so the agent's model does not follow to b"
    )


def test_a_node_that_cannot_get_a_model_fails_with_the_reason_of_the_page_and_asks_nobody(
    api: TestClient, llm: FakeLlm
) -> None:
    page = "llm-providers-models"
    provider = make_provider(api, llm)
    large = next(m for m in provider["models"] if m["model_id"] == "large")
    api.patch(f"/api/providers/{provider['id']}/models/{large['id']}", json={"enabled": True})
    agent = make_agent(api, model="large")
    pipeline = _flow(api, agent)
    llm.hits.clear()
    assert _ask(_run(api, pipeline))["outcome"] == "pass"
    assert llm.completions()[0]["json"]["model"] == "large"
    api.patch(f"/api/providers/{provider['id']}/models/{large['id']}", json={"enabled": False})
    llm.hits.clear()
    step = _ask(_run(api, pipeline, "failed"))
    assert step["reason"] == expected(page, "err-model-not-enabled")
    assert llm.completions() == []
    # a model that is no longer listed fails the same way
    api.patch(f"/api/providers/{provider['id']}/models/{large['id']}", json={"enabled": True})
    llm.models = {"data": [{"id": "small"}]}
    api.post(f"/api/providers/{provider['id']}/models/refresh", headers=HEADERS)
    assert _ask(_run(api, pipeline, "failed"))["reason"] == expected(page, "err-model-not-enabled")


def test_no_default_model_and_no_provider_are_the_messages_of_the_page(
    api: TestClient, llm: FakeLlm
) -> None:
    page = "llm-providers-models"
    provider = make_provider(api, llm, name="Bare", default_model=None)
    agent = make_agent(api)
    assert _ask(_run(api, _flow(api, agent), "failed"))["reason"] == expected(
        page, "err-no-default-model"
    )
    api.patch(f"/api/providers/{provider['id']}", json={"is_default": False}, headers=HEADERS)
    assert _ask(_run(api, _flow(api, agent), "failed"))["reason"] == expected(
        page, "err-no-provider"
    )
    assert llm.completions() == []


def test_a_fallback_without_a_main_model_is_the_message_of_the_page(api: TestClient) -> None:
    agent = make_agent(
        api, publish=False, fallback_model="large"
    )  # no provider exists: no main model
    refused = api.post(f"/api/agents/{agent['id']}/publish", headers=HEADERS)
    assert refused.status_code == 422
    assert refused.json()["detail"] == expected("llm-providers-models", "err-fallback-without-main")


def test_temperature_and_max_tokens_are_sent_only_when_set(api: TestClient, llm: FakeLlm) -> None:
    make_provider(api, llm)
    llm.hits.clear()
    _run(api, _flow(api, make_agent(api)))
    assert set(llm.completions()[0]["json"]) == {"model", "messages", "stream"}
    llm.hits.clear()
    _run(api, _flow(api, make_agent(api, "Warm", temperature=0.5, max_tokens=64)))
    sent = llm.completions()[0]["json"]
    assert (sent["temperature"], sent["max_tokens"]) == (0.5, 64)


# ── errors ───────────────────────────────────────────────────────────


def test_the_texts_of_the_status_table_are_the_ones_the_application_adds() -> None:
    page = TEXTS["llm-providers-errors"]
    for status, text in _STATUS_TEXT.items():
        assert f"`{text}`" in page, (status, text)
    for text in ("the provider failed", "the provider rejected the request"):
        assert f"`{text}`" in page


def test_a_permanent_error_fails_at_once_and_a_wrong_model_is_a_404(
    api: TestClient, llm: FakeLlm
) -> None:
    page = "llm-providers-errors"
    make_provider(api, llm)
    agent = make_agent(api)
    llm.script = [(401, {"error": {"message": "bad key"}})]
    step = _ask(_run(api, _flow(api, agent), "failed"))
    assert (step["reason"], step["error_kind"]) == (expected(page, "err-401"), "permission_denied")
    llm.script = [(404, {"error": {"message": "model not found"}})]
    step = _ask(_run(api, _flow(api, agent), "failed"))
    assert (step["reason"], step["error_kind"]) == (expected(page, "err-404"), "not_found")
    llm.script = [(400, {"error": {"message": "context too long"}})]
    llm.hits.clear()
    step = _ask(_run(api, _flow(api, agent), "failed"))
    assert (step["reason"], step["error_kind"]) == (expected(page, "err-400"), "refused")
    assert len(llm.completions()) == 1, "a 4xx is not tried again"
    llm.script = [(200, {"id": "x", "choices": []})]
    step = _ask(_run(api, _flow(api, agent), "failed"))
    assert (step["reason"], step["error_kind"]) == (expected(page, "err-no-choices"), "refused")


def test_a_rate_limit_is_tried_again_four_times_and_then_gives_up(
    api: TestClient, llm: FakeLlm, quick_retries: None
) -> None:
    make_provider(api, llm)
    agent = make_agent(api)
    llm.script = [(429, {"error": {"message": "Rate limit reached"}})] * 5
    llm.hits.clear()
    step = _ask(_run(api, _flow(api, agent), "failed"))
    assert step["reason"] == expected("llm-providers-errors", "err-429-gave-up")
    assert (step["error_kind"], len(llm.completions())) == ("unavailable", 4)
    llm.script = [(500, {"error": {"message": "oops"}}), (200, completion("fine"))]
    run = _run(api, _flow(api, agent))
    attempts = _step(api, run)["detail"]["attempts"]
    assert [(a["number"], a["http_status"]) for a in attempts] == [(1, 500), (2, 200)]


def test_retries_zero_makes_one_request_and_the_waits_are_3_10_30_60() -> None:
    assert completion_module.BACKOFF_SECONDS == (3.0, 10.0, 30.0, 60.0)
    assert (
        completion_module.TIMEOUT_GROWTH == 1.5 and completion_module.ATTEMPT_TIMEOUT_CAP == 300.0
    )
    from openartifact.agents.client import RETRY_AFTER_MAX_SECONDS

    assert RETRY_AFTER_MAX_SECONDS == 3600.0
    page = TEXTS["llm-providers-errors"]
    for text in ("**3, 10, 30 and 60 seconds**", "1.5 times as long", "at most one hour"):
        assert text in page, text


def test_a_slow_server_ends_in_the_timeout_messages_of_the_page(
    api: TestClient, llm: FakeLlm
) -> None:
    page = "llm-providers-errors"
    make_provider(api, llm)
    agent = make_agent(api)
    llm.script = [(200, completion(), None, 3.0)]
    step = _ask(_run(api, _flow(api, agent, request_timeout_seconds=1, retries=0), "failed"))
    assert (step["reason"], step["error_kind"]) == (expected(page, "err-timeout"), "timeout")
    llm.script = [(200, completion(), None, 3.0)]
    step = _ask(
        _run(api, _flow(api, agent, request_timeout_seconds=30, total_timeout_seconds=1), "failed")
    )
    assert step["reason"].startswith(expected(page, "err-wait-too-long"))


def test_a_missing_secret_fails_before_any_request(api: TestClient, llm: FakeLlm) -> None:
    make_provider(api, llm)
    agent = make_agent(api)
    pipeline = _flow(api, agent)
    api.delete("/api/secrets/LLM_KEY")
    llm.hits.clear()
    assert _ask(_run(api, pipeline, "failed"))["reason"] == expected(
        "llm-providers-errors", "err-secret"
    )
    assert llm.completions() == []


def test_the_tokens_of_a_step_are_what_the_provider_reported(api: TestClient, llm: FakeLlm) -> None:
    page = "llm-providers-errors"
    (block,) = [b for b in BLOCKS[page] if b.attrs.get("expected-data") == "usage"]
    make_provider(api, llm)
    agent = make_agent(api)
    step = _step(api, _run(api, _flow(api, agent)))
    assert step["data"]["usage"] == json.loads(block.text)
    llm.script = [(200, completion("no numbers", usage=None))]
    silent = _step(api, _run(api, _flow(api, agent)))
    assert silent["data"]["usage"] == {
        "prompt_tokens": None,
        "completion_tokens": None,
        "total_tokens": None,
    }, "never a 0 the provider did not say"
    llm.script = [(200, completion("cut", finish="length"))]
    cut = _step(api, _run(api, _flow(api, agent)))
    assert cut["outcome"] == "pass" and cut["reason"] == expected(page, "note-length")
    assert cut["data"]["finish_reason"] == "length"
    assert not [k for k in step["data"] if "cost" in k or "price" in k]


def test_the_providers_of_the_page_are_the_kinds_of_the_code() -> None:
    from openartifact.models import ProviderKind

    assert {k.value for k in ProviderKind} == {"openai_compatible", "openrouter", "opencode_zen"}
    assert (
        "**OpenAI-compatible endpoint**, **OpenRouter** or **OpenCode Zen**"
        in TEXTS["llm-providers-setup"]
    )
    assert "There are three" in TEXTS["llm-providers"]


# ── the fallback model ───────────────────────────────────────────────

GATE = [{"name": "verdict", "type": "choice", "required": True, "choices": ["ship", "fix"]}]
SLOW = (
    200,
    completion(),
    None,
    3.0,
)  # the server answers after 3 s, the request timeout of the example is 1 s


def _gate(api: TestClient, llm: FakeLlm, **draft: Any) -> dict[str, Any]:
    """The agent of the example: a main model ``small`` and a fallback ``large`` of the same provider, a request timeout of 1 s and no retries."""
    from tests.test_agent_fallback import _enable_large

    provider = make_provider(api, llm)
    _enable_large(api, provider)
    return make_agent(api, "Gate", answer_format=GATE, fallback_model="large", retries=0, **draft)


def _verdict() -> tuple[Any, ...]:
    from tests.test_agent_tools_run import tool_answer

    return (200, tool_answer(("c1", "report_result", {"verdict": "ship"})))


def test_a_gate_agent_whose_main_model_times_out_is_answered_by_its_fallback_as_the_page_shows(
    api: TestClient, llm: FakeLlm
) -> None:
    page = "llm-providers-errors"
    agent = _gate(api, llm)
    llm.script = [SLOW, _verdict()]
    llm.hits.clear()
    step = _step(api, _run(api, _flow(api, agent, request_timeout_seconds=1)))
    assert [r["json"]["model"] for r in llm.completions()] == ["small", "large"]
    (block,) = [b for b in BLOCKS[page] if b.attrs.get("expected-data") == "gate-data"]
    shown = {
        key: step["data"][key]
        for key in ("fallback", "fallback_used", "model", "provider", "verdict")
    }
    assert shown == json.loads(block.text)
    # the line the step shows is built from the two texts of the languages files
    texts = json.loads(
        (Path(__file__).parent.parent / "openartifact/i18n/locales/en.json").read_text("utf-8")
    )
    (skipped,) = step["data"]["fallback"]
    line = texts["agents.model.fallback_used"].format(
        answered=f"{step['data']['provider']}/{step['data']['model']}",
        skipped=texts["agents.model.fallback_skipped"].format(
            model=f"{skipped['provider']}/{skipped['model']}", reason=skipped["reason"]
        ),
    )
    assert line == expected(page, "gate-line")
    assert [t["model"] for t in step["detail"]["turns"]] == ["large"]
    assert step["detail"]["turns"][0]["attempts"][0]["model"] == "Local/small"


def test_a_gate_agent_whose_fallback_times_out_too_fails_with_both_models_named(
    api: TestClient, llm: FakeLlm
) -> None:
    agent = _gate(api, llm)
    llm.script = [SLOW, SLOW]
    run = _run(api, _flow(api, agent, request_timeout_seconds=1), "failed")
    step = _step(api, run)
    assert (step["error_kind"], step["reason"]) == (
        "timeout",
        "main Local/small: Timeout after 1 s; fallback Local/large: Timeout after 1 s",
    )
    assert TEXTS["llm-providers-errors"].count("fallback Local/large: Timeout after 1 s") == 1
    assert [f["model"] for f in step["data"]["fallback"]] == ["small"]
    assert step["data"]["fallback_used"] is True


def test_a_quota_switches_at_once_and_a_wrong_model_does_not_as_the_pages_say(
    api: TestClient, llm: FakeLlm
) -> None:
    agent = _gate(api, llm)
    pipeline = _flow(api, agent, retries=3)
    llm.script = [(402, {"error": {"message": "insufficient credit"}}), _verdict()]
    llm.hits.clear()
    step = _step(api, _run(api, pipeline))
    assert [r["json"]["model"] for r in llm.completions()] == ["small", "large"], (
        "no retry after 402"
    )
    assert (
        step["data"]["fallback"][0]["error_kind"] == "refused"
    )  # a 402 is a refusal that another model may cure
    llm.script = [(404, {"error": {"message": "model not found"}}), _verdict()]
    llm.hits.clear()
    failed = _step(api, _run(api, pipeline, "failed"))
    assert [r["json"]["model"] for r in llm.completions()] == ["small"], (
        "a 404 is not cured by another model"
    )
    assert failed["error_kind"] == "not_found"
    assert failed["data"]["fallback_used"] is False and "fallback" not in failed["data"]
    page = TEXTS["llm-providers-models"]
    for words in ("`402`", "`404`", "**at once**", "`data.fallback_used`", "`data.fallback`"):
        assert words in page, words


def test_the_step_of_an_agent_without_a_fallback_has_no_key_of_the_fallback(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    step = _step(api, _run(api, _flow(api, make_agent(api))))
    assert "fallback" not in step["data"] and "fallback_used" not in step["data"]
