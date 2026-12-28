"""LLM providers through the API: the connection test, models, the two permissions for private networks,
references, the three ways in."""

from __future__ import annotations

import json
import socket
import sqlite3
from collections.abc import Callable, Generator, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.agents import client as llm_client
from openartifact.agents import providers as providers_module
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import http_runner
from openartifact.exceptions import ArtifactError
from tests.agent_support import (
    API_KEY,
    HEADERS,
    SECURE,
    FakeLlm,
    completion,
    fake_llm,
    make_agent,
    make_provider,
    put_secret,
)
from tests.helpers import node as _node
from tests.helpers import post as _post

Make = Callable[..., TestClient]


@pytest.fixture
def make_api(migrated_settings: Settings) -> Generator[Make, None, None]:
    stack: list[TestClient] = []

    def make(**overrides: Any) -> TestClient:
        settings = migrated_settings.model_copy(update={**SECURE, **overrides})
        client = TestClient(_create_app(settings))
        client.__enter__()
        client.headers.update(HEADERS)
        stack.append(client)
        return client

    yield make
    for client in stack:
        client.__exit__(None, None, None)


@pytest.fixture
def api(make_api: Make) -> TestClient:
    return make_api()


@pytest.fixture
def llm() -> Iterator[FakeLlm]:
    with fake_llm() as server:
        yield server


def _body(llm: FakeLlm, mount: str = "", **changes: Any) -> dict[str, Any]:
    return {
        "kind": "openai_compatible",
        "name": "Local",
        "base_url": llm.url(mount),
        "secret_name": "LLM_KEY",
        "allow_http": True,
        **changes,
    }


def _steps(result: dict[str, Any]) -> list[tuple[str, bool]]:
    return [(s["name"], s["ok"]) for s in result["steps"]]


# ── creating a custom provider ───────────────────────────────────────


def test_a_provider_with_a_model_list_is_tested_and_saved_with_its_models(
    api: TestClient, llm: FakeLlm
) -> None:
    put_secret(api)
    response = api.post("/api/providers", json=_body(llm, default_model="small", is_default=True))
    assert response.status_code == 201, response.text
    provider = response.json()
    assert (provider["kind"], provider["name"], provider["base_url"]) == (
        "openai_compatible",
        "Local",
        llm.url(),
    )
    assert (provider["secret_name"], provider["secret_exists"]) == ("LLM_KEY", True)
    assert provider["allow_http"] is True and "private_effective" not in provider
    assert provider["check_ok"] is True and provider["checked_at"]
    assert provider["check_message"] == "/models lists 2 models in the OpenAI format"
    models = {m["model_id"]: m for m in provider["models"]}
    assert models["small"] == {
        **models["small"],
        "label": "Small model",
        "source": "fetched",
        "enabled": True,
        "available": True,
    }
    assert (
        models["large"]["enabled"] is False
    )  # fetched models start switched off; the default is switched on
    assert provider["warnings"] == [providers_module.HTTP_WARNING]
    assert API_KEY not in json.dumps(provider)
    assert llm.hits[0]["headers"]["authorization"] == f"Bearer {API_KEY}"
    assert api.get(f"/api/providers/{provider['id']}").json() == provider
    assert api.get("/api/providers/local").json()["id"] == provider["id"]
    assert [p["id"] for p in api.get("/api/providers").json()] == [provider["id"]]


def test_the_test_alone_saves_nothing_and_lists_its_steps(api: TestClient, llm: FakeLlm) -> None:
    put_secret(api)
    result = api.post("/api/providers/test", json=_body(llm)).json()
    assert (
        result["ok"] is True
        and result["lists_models"] is True
        and result["models"] == ["small", "large"]
    )
    assert _steps(result) == [("secret", True), ("models", True)]
    assert result["warnings"] == [providers_module.HTTP_WARNING]
    assert api.get("/api/providers").json() == []


def test_an_endpoint_without_a_model_list_needs_a_model_and_one_probe_completion(
    api: TestClient, llm: FakeLlm
) -> None:
    put_secret(api)
    without = api.post("/api/providers/test", json=_body(llm, "/nomodels")).json()
    assert without["ok"] is False and _steps(without) == [
        ("secret", True),
        ("models", True),
        ("completion", False),
    ]
    assert without["steps"][2]["message"] == (
        "The endpoint lists no models: define a model by hand, it is used for the test"
    )
    assert api.post("/api/providers", json=_body(llm, "/nomodels")).status_code == 422
    llm.hits.clear()
    body = _body(
        llm,
        "/nomodels",
        models=[{"model_id": "my-model", "label": "Mine"}],
        default_model="my-model",
    )
    response = api.post("/api/providers", json=body)
    assert response.status_code == 201, response.text
    probe = llm.completions()[0]["json"]
    assert probe == {
        "model": "my-model",
        "messages": [{"role": "user", "content": "ping"}],
        "stream": False,
        "max_tokens": 1,
    }
    provider = response.json()
    assert provider["check_message"].startswith(
        'A minimal chat completion with model "my-model" was answered'
    )
    assert provider["models"] == [
        {
            "id": provider["models"][0]["id"],
            "model_id": "my-model",
            "label": "Mine",
            "source": "manual",
            "enabled": True,
            "available": True,
        }
    ]


@pytest.mark.parametrize(
    ("script", "message"),
    [
        (
            (200, b"<html>hello</html>"),
            "The answer is not an OpenAI-compatible chat completion (no choices)",
        ),
        (
            (200, {"ok": True}),
            "The answer is not an OpenAI-compatible chat completion (no choices)",
        ),
        (
            (404, {"error": {"message": "model not found"}}),
            "HTTP 404: not found (check the address and the model): model not found",
        ),
        (
            (401, {"error": {"message": "bad key"}}),
            "HTTP 401: the provider did not accept the API key: bad key",
        ),
    ],
)
def test_a_success_status_alone_is_not_enough_for_the_probe(
    api: TestClient, llm: FakeLlm, script: tuple[Any, ...], message: str
) -> None:
    put_secret(api)
    llm.script = [script]
    body = _body(llm, "/nomodels", models=[{"model_id": "my-model"}])
    refused = api.post("/api/providers", json=body)
    assert refused.status_code == 422
    assert refused.json()["detail"] == f'The connection test failed: Model "my-model": {message}'
    assert api.get("/api/providers").json() == []


def test_an_endpoint_that_answers_with_a_web_page_is_refused(api: TestClient, llm: FakeLlm) -> None:
    put_secret(api)
    # /models is a page (not a model list), so a model is probed: the page is no chat completion either
    result = api.post(
        "/api/providers/test", json=_body(llm, "/html", models=[{"model_id": "m"}])
    ).json()
    assert result["ok"] is False and _steps(result)[-1] == ("completion", False)
    assert (
        api.post("/api/providers", json=_body(llm, "/html", models=[{"model_id": "m"}])).status_code
        == 422
    )


def test_a_refused_key_fails_the_test(api: TestClient, llm: FakeLlm) -> None:
    put_secret(api)
    result = api.post("/api/providers/test", json=_body(llm, "/denied")).json()
    assert result["ok"] is False
    assert result["steps"][-1] == {
        "name": "models",
        "ok": False,
        "message": "HTTP 401: the provider did not accept the API key: Invalid API key",
    }


def test_a_secret_that_does_not_exist_fails_the_test_before_any_request(
    api: TestClient, llm: FakeLlm
) -> None:
    result = api.post("/api/providers/test", json=_body(llm)).json()
    assert result["ok"] is False and result["steps"] == [
        {"name": "secret", "ok": False, "message": "Secret LLM_KEY does not exist"}
    ]
    assert llm.hits == []
    refused = api.post("/api/providers", json=_body(llm))
    assert refused.json()["detail"] == "The connection test failed: Secret LLM_KEY does not exist"


def test_a_provider_without_a_key_sends_none(api: TestClient, llm: FakeLlm) -> None:
    provider = api.post("/api/providers", json=_body(llm, secret_name=None)).json()
    assert provider["secret_name"] is None and provider["secret_exists"] is False
    assert "authorization" not in llm.hits[0]["headers"]


@pytest.mark.parametrize(
    ("change", "detail"),
    [
        ({"base_url": None}, "The address must be an http or https URL with a host"),
        ({"base_url": "ftp://x/v1"}, "The address must be an http or https URL with a host"),
        ({"base_url": "http://"}, "The address must be an http or https URL with a host"),
        ({"base_url": "http://[::1"}, "The address must be an http or https URL with a host"),
        (
            {"base_url": "https://user:pw@llm.example/v1"},
            "The address must not contain a user name or password",
        ),
        (
            {"base_url": "https://llm.example/v1?key=1"},
            "The address must not have a query or a fragment",
        ),
        (
            {"secret_name": "lower"},
            "A secret name has capitals, digits and underscores and starts with a letter",
        ),
    ],
)
def test_an_address_or_secret_name_that_cannot_be_used_is_refused_before_the_test(
    api: TestClient, llm: FakeLlm, change: dict[str, Any], detail: str
) -> None:
    for path in ("/api/providers", "/api/providers/test"):
        refused = api.post(path, json=_body(llm, **change))
        assert refused.status_code == 422 and refused.json()["detail"] == detail
    assert llm.hits == []


def test_names_are_unique_and_the_default_model_must_be_a_model(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    assert api.post("/api/providers", json=_body(llm, name="LOCAL")).status_code == 409
    refused = api.post("/api/providers", json=_body(llm, name="Second", default_model="nope"))
    assert (
        refused.status_code == 422
        and refused.json()["detail"] == 'The default model "nope" is not a model of the provider'
    )
    assert api.post("/api/providers", json=_body(llm, name="  ")).status_code == 422
    assert api.post("/api/providers", json={**_body(llm), "extra": 1}).status_code == 422


# ── the address: any address, http only when it is ticked ─────────────


def test_a_local_address_needs_no_permission_of_the_operator(make_api: Make, llm: FakeLlm) -> None:
    """The address of a provider is just an address: a local one works without the operator's switch."""
    closed = make_api(llm_allow_private_networks=False)
    put_secret(closed)
    response = closed.post("/api/providers", json=_body(llm))
    assert response.status_code == 201, response.text
    assert response.json()["check_ok"] is True and llm.hits


def test_an_http_address_needs_the_tick_for_unencrypted_connections(
    api: TestClient, llm: FakeLlm
) -> None:
    put_secret(api)
    refused = api.post("/api/providers", json=_body(llm, allow_http=False))
    assert refused.status_code == 422
    assert refused.json()["detail"] == llm_client.UNENCRYPTED_REFUSED
    tested = api.post("/api/providers/test", json=_body(llm, allow_http=False))
    assert tested.status_code == 422  # the test refuses it before any request, too
    assert llm.hits == []


def test_https_needs_no_tick() -> None:
    providers_module.check_encryption("https://llm.example/v1", False)
    providers_module.check_encryption("http://10.0.0.5/v1", True)
    with pytest.raises(ArtifactError, match="unencrypted"):
        providers_module.check_encryption("http://10.0.0.5/v1", False)


def test_the_permission_for_providers_does_not_open_http_nodes(api: TestClient) -> None:
    limits = api.app.state.engine._limits  # type: ignore[attr-defined]
    assert limits.llm_allow_private_networks is True and limits.http_allow_private_networks is False


def test_a_metadata_address_is_refused_with_both_permissions(api: TestClient) -> None:
    body = {
        "kind": "openai_compatible",
        "name": "Meta",
        "base_url": "http://169.254.169.254/v1",
        "allow_http": True,
    }
    result = api.post("/api/providers/test", json=body).json()
    assert result["ok"] is False
    assert result["steps"][-1]["message"] == "The address is not allowed (cloud metadata address)"


def test_a_redirecting_endpoint_is_not_followed(api: TestClient, llm: FakeLlm) -> None:
    result = api.post("/api/providers/test", json=_body(llm, "/redirect", secret_name=None)).json()
    assert result["ok"] is False and result["steps"][-1]["message"].startswith("HTTP 302")
    assert len(llm.hits) == 1


def test_a_test_that_takes_too_long_fails(
    api: TestClient, llm: FakeLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(providers_module, "CHECK_TIMEOUT_SECONDS", 0.3)
    llm.script = [(200, completion(), None, 2.0)]
    body = _body(llm, "/nomodels", secret_name=None, models=[{"model_id": "m"}])
    result = api.post("/api/providers/test", json=body).json()
    assert result == {
        "ok": False,
        "steps": [{"name": "time", "ok": False, "message": "The test took longer than 0.3 s"}],
        "warnings": [],
        "models": [],
        "lists_models": False,
        "detected_interfaces": {},
    }


# ── OpenRouter ───────────────────────────────────────────────────────


@pytest.fixture
def openrouter(llm: FakeLlm, monkeypatch: pytest.MonkeyPatch) -> FakeLlm:
    """OpenRouter's fixed address points at the local server, which the test alone may reach."""
    monkeypatch.setattr(llm_client, "OPENROUTER_URL", llm.url())
    real = http_runner.address_problem
    monkeypatch.setattr(
        http_runner,
        "address_problem",
        lambda address, allow: None if address.is_loopback else real(address, allow),
    )
    return llm


def test_openrouter_has_a_fixed_address_fetches_its_models_and_checks_the_key(
    api: TestClient, openrouter: FakeLlm
) -> None:
    put_secret(api, "OPENROUTER_KEY")
    body = {
        "kind": "openrouter",
        "name": "OpenRouter",
        "secret_name": "OPENROUTER_KEY",
        "allow_http": True,
    }
    response = api.post("/api/providers", json=body)
    assert response.status_code == 201, response.text
    provider = response.json()
    assert (
        provider["base_url"] == openrouter.url()
        and provider["check_message"] == "The API key is accepted"
    )
    assert provider["allow_http"] is False  # its address is fixed and https: never for OpenRouter
    assert (
        [h["path"] for h in openrouter.hits]
        == [
            "/v1/models",
            "/v1/key",
            "/v1/messages",  # the detection of the Messages interface: one empty probe, this stand-in does not validate it
        ]
    )
    assert {m["model_id"] for m in provider["models"]} == {"small", "large"}
    assert all(m["enabled"] is False for m in provider["models"])
    again = api.post("/api/providers", json={**body, "name": "Second"})
    assert again.status_code == 409 and again.json()["detail"] == "OpenRouter is set up already"
    changed = api.patch(
        f"/api/providers/{provider['id']}", json={"base_url": "https://elsewhere.example/v1"}
    )
    assert (
        changed.status_code == 422 and changed.json()["detail"] == "OpenRouter has a fixed address"
    )
    assert (
        api.post(f"/api/providers/{provider['id']}/models", json={"model_id": "own"}).status_code
        == 409
    )


def test_openrouter_needs_a_secret_takes_no_address_and_no_models_by_hand(
    api: TestClient, openrouter: FakeLlm
) -> None:
    base = {"kind": "openrouter", "name": "OpenRouter"}
    assert (
        api.post("/api/providers", json=base).json()["detail"]
        == "OpenRouter needs the secret that holds its API key"
    )
    with_url = api.post(
        "/api/providers", json={**base, "secret_name": "K", "base_url": "https://x.example"}
    )
    assert with_url.json()["detail"] == "OpenRouter has a fixed address: leave base_url out"
    put_secret(api, "K")
    with_models = api.post(
        "/api/providers", json={**base, "secret_name": "K", "models": [{"model_id": "m"}]}
    )
    assert (
        with_models.status_code == 422
        and with_models.json()["detail"] == "OpenRouter's models come from its own list"
    )


def test_openrouter_with_a_refused_key_or_without_its_model_list_is_not_saved(
    api: TestClient, openrouter: FakeLlm
) -> None:
    put_secret(api, "K")
    body = {"kind": "openrouter", "name": "OpenRouter", "secret_name": "K"}
    openrouter.key_status = 401
    refused = api.post("/api/providers", json=body)
    assert refused.status_code == 422
    assert (
        refused.json()["detail"]
        == "The connection test failed: HTTP 401: the provider did not accept the API key: No auth"
    )
    openrouter.models = {"oops": 1}
    result = api.post("/api/providers/test", json=body).json()
    assert result["ok"] is False and _steps(result) == [("secret", True), ("models", False)]


# ── changing a provider ──────────────────────────────────────────────


def test_plain_changes_are_saved_without_a_test(
    api: TestClient, llm: FakeLlm, published: list[str]
) -> None:
    provider = make_provider(api, llm, is_default=False, default_model=None)
    llm.hits.clear()
    published.clear()
    changed = api.patch(
        f"/api/providers/{provider['id']}",
        json={"name": "Renamed", "default_model": "large", "is_default": True},
    )
    assert changed.status_code == 200, changed.text
    body = changed.json()
    assert (body["name"], body["default_model"], body["is_default"]) == ("Renamed", "large", True)
    assert next(m for m in body["models"] if m["model_id"] == "large")["enabled"] is True
    assert llm.hits == [] and published == ["providers.changed"]
    assert (
        api.patch(f"/api/providers/{provider['id']}", json={"default_model": "nope"}).status_code
        == 422
    )
    cleared = api.patch(
        f"/api/providers/{provider['id']}", json={"default_model": "", "is_default": False}
    ).json()
    assert cleared["default_model"] is None and cleared["is_default"] is False


def test_only_one_provider_is_the_default(api: TestClient, llm: FakeLlm) -> None:
    first = make_provider(api, llm)
    second = api.post("/api/providers", json=_body(llm, name="Second", is_default=True)).json()
    assert second["is_default"] is True
    assert api.get(f"/api/providers/{first['id']}").json()["is_default"] is False
    api.patch(f"/api/providers/{first['id']}", json={"is_default": True})
    assert [p["is_default"] for p in api.get("/api/providers").json()] == [True, False]


def test_a_new_address_or_secret_is_tested_before_it_is_saved(
    api: TestClient, llm: FakeLlm
) -> None:
    provider = make_provider(api, llm)
    refused = api.patch(f"/api/providers/{provider['id']}", json={"base_url": llm.url("/denied")})
    assert refused.status_code == 422 and "HTTP 401" in refused.json()["detail"]
    assert api.get(f"/api/providers/{provider['id']}").json()["base_url"] == llm.url()
    assert (
        api.patch(f"/api/providers/{provider['id']}", json={"secret_name": "MISSING"}).status_code
        == 422
    )
    assert (
        api.patch(f"/api/providers/{provider['id']}", json={"allow_http": False}).status_code == 422
    )
    assert (
        api.patch(f"/api/providers/{provider['id']}", json={"base_url": "nope"}).status_code == 422
    )
    put_secret(api, "OTHER_KEY", "another-key-value")
    llm.models = {"data": [{"id": "small"}, {"id": "brand-new"}]}
    llm.hits.clear()
    moved = api.patch(f"/api/providers/{provider['id']}", json={"secret_name": "OTHER_KEY"})
    assert moved.status_code == 200, moved.text
    assert llm.hits[0]["headers"]["authorization"] == "Bearer another-key-value"
    models = {m["model_id"]: m for m in moved.json()["models"]}
    assert models["brand-new"]["available"] is True and models["large"]["available"] is False
    # an endpoint without /models is tested with a model the provider has
    llm.hits.clear()
    no_list = api.patch(f"/api/providers/{provider['id']}", json={"base_url": llm.url("/nomodels")})
    assert no_list.status_code == 200, no_list.text
    assert llm.completions()[0]["json"]["model"] == "small"
    assert {m["model_id"] for m in no_list.json()["models"]} == set(
        models
    )  # the list is kept as it was


def test_testing_a_saved_provider_remembers_the_outcome(api: TestClient, llm: FakeLlm) -> None:
    provider = make_provider(api, llm)
    llm.models = {"broken": True}
    llm.script = [(500, {"error": {"message": "down"}})]
    result = api.post(f"/api/providers/{provider['id']}/test").json()
    assert result["ok"] is False
    assert result["steps"][-1]["message"] == 'Model "small": HTTP 500: the provider failed: down'
    saved = api.get(f"/api/providers/{provider['id']}").json()
    assert saved["check_ok"] is False and saved["check_message"] == result["steps"][-1]["message"]
    llm.models = {"data": [{"id": "small"}]}
    assert api.post(f"/api/providers/{provider['id']}/test").json()["ok"] is True
    assert api.get(f"/api/providers/{provider['id']}").json()["check_ok"] is True
    assert api.post("/api/providers/nope/test").status_code == 404


# ── models ───────────────────────────────────────────────────────────


def test_models_are_switched_on_and_off_and_relabelled(api: TestClient, llm: FakeLlm) -> None:
    provider = make_provider(api, llm)
    large = next(m for m in provider["models"] if m["model_id"] == "large")
    url = f"/api/providers/{provider['id']}/models/{large['id']}"
    on = api.patch(url, json={"enabled": True, "label": "The big one"}).json()
    assert next(m for m in on["models"] if m["id"] == large["id"]) == {
        **large,
        "enabled": True,
        "label": "The big one",
    }
    off = api.patch(url, json={"enabled": False}).json()
    assert next(m for m in off["models"] if m["id"] == large["id"])["enabled"] is False
    assert (
        api.patch(
            f"/api/providers/{provider['id']}/models/nope", json={"enabled": True}
        ).status_code
        == 404
    )
    other = api.post("/api/providers", json=_body(llm, name="Other")).json()
    assert (
        api.patch(
            f"/api/providers/{other['id']}/models/{large['id']}", json={"enabled": True}
        ).status_code
        == 404
    )


def test_refreshing_adds_new_models_and_marks_missing_ones(api: TestClient, llm: FakeLlm) -> None:
    provider = make_provider(api, llm)
    api.post(f"/api/providers/{provider['id']}/models", json={"model_id": "by-hand"})
    llm.models = {
        "data": [
            {"id": "small", "name": "Small v2"},
            {"id": "newer", "name": "Newer"},
            {"id": "by-hand"},
        ]
    }
    refreshed = api.post(f"/api/providers/{provider['id']}/models/refresh")
    assert refreshed.status_code == 200, refreshed.text
    models = {m["model_id"]: m for m in refreshed.json()["models"]}
    assert (models["small"]["label"], models["small"]["enabled"], models["small"]["available"]) == (
        "Small v2",
        True,
        True,
    )
    assert (
        models["newer"]["enabled"],
        models["newer"]["available"],
        models["newer"]["source"],
    ) == (False, True, "fetched")
    assert (
        models["large"]["available"] is False and models["large"]["source"] == "fetched"
    )  # kept, not deleted
    assert models["by-hand"]["source"] == "manual" and models["by-hand"]["available"] is True
    llm.models = {"data": MODELS_AGAIN}
    back = {
        m["model_id"]: m
        for m in api.post(f"/api/providers/{provider['id']}/models/refresh").json()["models"]
    }
    assert back["large"]["available"] is True and back["newer"]["available"] is False
    assert back["by-hand"]["available"] is True  # a model defined by hand is never marked missing


MODELS_AGAIN = [{"id": "small"}, {"id": "large"}]


def test_refreshing_fails_cleanly(
    api: TestClient, llm: FakeLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = make_provider(api, llm)
    llm.models = {"nope": 1}
    refused = api.post(f"/api/providers/{provider['id']}/models/refresh")
    assert refused.status_code == 409 and refused.json()["detail"].endswith(
        "Define the models of this provider by hand."
    )
    api.delete("/api/secrets/LLM_KEY")
    assert api.post(f"/api/providers/{provider['id']}/models/refresh").json() == {
        "detail": "Secret LLM_KEY does not exist"
    }
    put_secret(api)
    llm.models = {"data": MODELS_AGAIN}
    llm.close()
    down = api.post(f"/api/providers/{provider['id']}/models/refresh")
    assert down.status_code == 502 and down.json()["detail"].startswith(
        "The model list could not be read: The connection failed"
    )
    assert api.post("/api/providers/nope/models/refresh").status_code == 404


def test_a_refresh_that_takes_too_long_is_a_502(
    api: TestClient, llm: FakeLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = make_provider(api, llm)

    async def never(*args: Any, **kwargs: Any) -> Any:
        import asyncio

        await asyncio.sleep(5)

    monkeypatch.setattr(providers_module, "CHECK_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(llm_client, "list_models", never)
    slow = api.post(f"/api/providers/{provider['id']}/models/refresh")
    assert (
        slow.status_code == 502
        and slow.json()["detail"] == "The model list could not be read: timeout"
    )


def test_models_defined_by_hand_are_managed_like_fetched_ones(
    api: TestClient, llm: FakeLlm
) -> None:
    provider = make_provider(api, llm)
    added = api.post(
        f"/api/providers/{provider['id']}/models",
        json={"model_id": " my/model:v1 ", "label": "Mine", "enabled": False},
    )
    assert added.status_code == 201, added.text
    mine = next(m for m in added.json()["models"] if m["model_id"] == "my/model:v1")
    assert (mine["source"], mine["enabled"], mine["label"]) == ("manual", False, "Mine")
    assert (
        api.post(
            f"/api/providers/{provider['id']}/models", json={"model_id": "my/model:v1"}
        ).status_code
        == 409
    )
    assert (
        api.post(
            f"/api/providers/{provider['id']}/models", json={"model_id": "has space"}
        ).status_code
        == 422
    )
    assert (
        api.post(f"/api/providers/{provider['id']}/models", json={"model_id": "  "}).status_code
        == 422
    )
    url = f"/api/providers/{provider['id']}/models/{mine['id']}"
    assert (
        next(
            m
            for m in api.patch(url, json={"enabled": True}).json()["models"]
            if m["id"] == mine["id"]
        )["enabled"]
        is True
    )
    assert api.delete(url).status_code == 204
    small = next(m for m in provider["models"] if m["model_id"] == "small")
    refused = api.delete(f"/api/providers/{provider['id']}/models/{small['id']}")
    assert refused.status_code == 409 and "switch it off instead" in refused.json()["detail"]


def test_a_model_by_hand_that_the_provider_also_lists_keeps_one_row(
    api: TestClient, llm: FakeLlm
) -> None:
    put_secret(api)
    provider = api.post(
        "/api/providers", json=_body(llm, models=[{"model_id": "large", "label": "Chosen"}])
    ).json()
    rows = [m for m in provider["models"] if m["model_id"] == "large"]
    assert (
        len(rows) == 1
        and rows[0]["enabled"] is True
        and rows[0]["label"] == "Chosen"
        and rows[0]["source"] == "fetched"
    )


def test_a_model_in_use_cannot_be_deleted(api: TestClient, llm: FakeLlm) -> None:
    provider = make_provider(api, llm)
    added = api.post(f"/api/providers/{provider['id']}/models", json={"model_id": "own"}).json()
    own = next(m for m in added["models"] if m["model_id"] == "own")
    url = f"/api/providers/{provider['id']}/models/{own['id']}"
    api.patch(f"/api/providers/{provider['id']}", json={"default_model": "own"})
    assert "it is the default model of the provider" in api.delete(url).json()["detail"]
    api.patch(f"/api/providers/{provider['id']}", json={"default_model": "small"})
    agent = make_agent(api, model="own")
    action = _post(api, "/api/actions", name="Act")
    _node(api, action, "agent", name="Ask", config={"agent_id": agent["id"], "model": "own"})
    refused = api.delete(url)
    assert refused.status_code == 409
    assert refused.json()["detail"] == (
        'The model is in use: the draft of agent "Triage"; version 1 of agent "Triage"; agent node "Ask"'
    )


def test_at_most_so_many_models_and_providers(
    api: TestClient, llm: FakeLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = make_provider(api, llm)
    monkeypatch.setattr(providers_module, "MAX_MODELS_PER_PROVIDER", 2)
    assert (
        api.post(f"/api/providers/{provider['id']}/models", json={"model_id": "third"}).status_code
        == 409
    )
    monkeypatch.setattr(providers_module, "MAX_PROVIDERS", 1)
    refused = api.post("/api/providers", json=_body(llm, name="Second"))
    assert refused.status_code == 409 and refused.json()["detail"] == "At most 1 providers"


# ── deleting ─────────────────────────────────────────────────────────


def test_a_provider_that_is_named_anywhere_cannot_be_deleted(api: TestClient, llm: FakeLlm) -> None:
    provider = make_provider(api, llm, is_default=False)
    other = api.post("/api/providers", json=_body(llm, name="Other")).json()
    agent = make_agent(api, provider_id=provider["id"], model="small")
    api.put(
        f"/api/agents/{agent['id']}/draft",
        json={**agent["draft"], "provider_id": other["id"], "model": None},
    )
    refused = api.delete(f"/api/providers/{provider['id']}")
    assert refused.status_code == 409
    assert (
        refused.json()["detail"] == 'The provider is in use: version 1 of agent "Triage"'
    )  # history counts
    in_draft = api.delete(f"/api/providers/{other['id']}")
    assert in_draft.json()["detail"] == 'The provider is in use: the draft of agent "Triage"'
    api.post(f"/api/agents/{agent['id']}/draft/discard")
    action = _post(api, "/api/actions", name="Act")
    node = _node(
        api,
        action,
        "agent",
        name="Ask",
        config={"agent_id": agent["id"], "provider_id": other["id"]},
    )
    assert (
        api.delete(f"/api/providers/{other['id']}").json()["detail"]
        == 'The provider is in use: agent node "Ask"'
    )
    api.delete(f"/api/actions/{action['id']}/nodes/{node['id']}")
    assert api.delete(f"/api/providers/{other['id']}").status_code == 204
    api.delete(f"/api/actions/{action['id']}")
    api.delete(f"/api/agents/{agent['id']}")
    assert api.delete(f"/api/providers/{provider['id']}").status_code == 204
    assert api.get("/api/providers").json() == []
    assert api.delete("/api/providers/nope").status_code == 404


def test_the_default_provider_is_in_use_by_every_agent_without_a_provider(
    api: TestClient, llm: FakeLlm
) -> None:
    provider = make_provider(api, llm)
    make_agent(api)
    refused = api.delete(f"/api/providers/{provider['id']}")
    assert refused.json()["detail"] == (
        'The provider is in use: the draft of agent "Triage"; version 1 of agent "Triage"'
    )
    api.patch(f"/api/providers/{provider['id']}", json={"is_default": False})
    assert api.delete(f"/api/providers/{provider['id']}").status_code == 204


def test_many_references_are_summed_up(api: TestClient, llm: FakeLlm) -> None:
    provider = make_provider(api, llm, is_default=False)
    agent = make_agent(api, provider_id=provider["id"], model="small")
    for n in range(6):
        api.put(f"/api/agents/{agent['id']}/draft", json={**agent["draft"], "max_tokens": n + 1})
        api.post(f"/api/agents/{agent['id']}/publish")
    assert api.delete(f"/api/providers/{provider['id']}").json()["detail"].endswith("and 3 more")


# ── /api/v1 ──────────────────────────────────────────────────────────


def test_the_integration_api_has_the_same_operations(api: TestClient, llm: FakeLlm) -> None:
    put_secret(api)
    assert api.post("/api/v1/providers/test", json=_body(llm)).json()["ok"] is True
    provider = api.post("/api/v1/providers", json=_body(llm)).json()
    pid = provider["id"]
    assert api.get("/api/v1/providers").json()[0]["id"] == pid
    assert api.get(f"/api/v1/providers/{pid}").json()["name"] == "Local"
    assert (
        api.patch(f"/api/v1/providers/{pid}", json={"name": "Renamed"}).json()["name"] == "Renamed"
    )
    assert api.post(f"/api/v1/providers/{pid}/test").json()["ok"] is True
    assert api.post(f"/api/v1/providers/{pid}/models/refresh").status_code == 200
    added = api.post(f"/api/v1/providers/{pid}/models", json={"model_id": "own"})
    assert added.status_code == 201
    own = next(m for m in added.json()["models"] if m["model_id"] == "own")
    assert (
        api.patch(
            f"/api/v1/providers/{pid}/models/{own['id']}", json={"enabled": False}
        ).status_code
        == 200
    )
    assert api.delete(f"/api/v1/providers/{pid}/models/{own['id']}").status_code == 204
    assert api.delete(f"/api/v1/providers/{pid}").status_code == 204


@pytest.fixture
def published(api: TestClient) -> list[str]:
    events: list[str] = []
    bus = api.app.state.event_bus  # type: ignore[attr-defined]
    original = bus.publish

    def spy(event_type: str, data: dict[str, Any]) -> Any:
        events.append(event_type)
        return original(event_type, data)

    bus.publish = spy
    return events


# ── the interfaces a provider offers (ADR-184, card #665) ────────────────────────────────────────


def _messages(
    llm: FakeLlm, mount: str = "", header: str = "bearer", **entry: Any
) -> dict[str, Any]:
    """The ``interfaces`` of a request: the Anthropic Messages interface on the stand-in."""
    return {"anthropic_messages": {"base_url": llm.base(mount), "key_header": header, **entry}}


def _stored(api: TestClient, provider_id: str) -> str:
    settings = api.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        (text,) = db.execute(
            "SELECT interfaces FROM llm_providers WHERE id = ?", (provider_id,)
        ).fetchone()
    return str(text)


def _asked(llm: FakeLlm) -> list[dict[str, Any]]:
    """The requests to /v1/messages that are more than the empty probe of the test (which carries no model and no prompt)."""
    return [hit for hit in llm.messages() if hit["json"] != {}]


def _refused(response: Any) -> str:
    assert response.status_code == 422, response.text
    return str(response.json()["detail"])


def test_a_provider_states_its_second_interface_it_is_proved_saved_and_read_back(
    api: TestClient, llm: FakeLlm
) -> None:
    put_secret(api)
    body = _body(llm, default_model="small", interfaces=_messages(llm, header="x-api-key"))
    llm.messages_wants = "x-api-key"
    tested = api.post("/api/providers/test", json=body).json()
    assert tested["ok"] is True
    assert _steps(tested) == [("secret", True), ("models", True), ("messages", True)]
    assert tested["steps"][2]["message"] == (
        'A minimal request to /v1/messages with model "small" was answered in the Anthropic Messages format'
    )
    (hit,) = llm.messages()
    assert (hit["method"], hit["path"]) == ("POST", "/v1/messages")
    assert hit["json"] == {
        "model": "small",
        "max_tokens": 1,
        "messages": [{"role": "user", "content": "ping"}],
    }
    assert hit["headers"]["x-api-key"] == API_KEY
    assert "authorization" not in hit["headers"], "the key goes in the form the owner chose, only"
    assert hit["headers"]["anthropic-version"] == "2023-06-01"
    assert api.get("/api/providers").json() == [], "a test saves nothing"

    created = api.post("/api/providers", json=body)
    assert created.status_code == 201, created.text
    provider = created.json()
    assert provider["interfaces"] == {
        "anthropic_messages": {"base_url": llm.base(), "key_header": "x-api-key"}
    }
    assert api.get(f"/api/providers/{provider['id']}").json() == provider
    assert api.get("/api/providers/local").json()["interfaces"] == provider["interfaces"]
    assert json.loads(_stored(api, provider["id"])) == provider["interfaces"], "stored as JSON text"
    assert API_KEY not in json.dumps(provider)
    assert provider["check_ok"] is True


def test_the_key_goes_in_the_form_the_owner_chose_and_the_default_form_is_bearer(
    api: TestClient, llm: FakeLlm
) -> None:
    put_secret(api)
    llm.messages_wants = "bearer"
    body = _body(llm, interfaces={"anthropic_messages": {"base_url": llm.base()}})
    created = api.post("/api/providers", json=body)
    assert created.status_code == 201, created.text
    assert created.json()["interfaces"]["anthropic_messages"]["key_header"] == "bearer"
    (hit,) = llm.messages()
    assert hit["headers"]["authorization"] == f"Bearer {API_KEY}"
    assert "x-api-key" not in hit["headers"]


def test_a_refused_key_form_says_which_one_to_try_and_nothing_is_saved(
    api: TestClient, llm: FakeLlm
) -> None:
    put_secret(api)
    llm.messages_wants = "x-api-key"
    refused = api.post(
        "/api/providers", json=_body(llm, interfaces=_messages(llm, header="bearer"))
    )
    assert _refused(refused) == (
        'The connection test failed: Anthropic Messages, model "small": HTTP 401: the provider did not accept '
        'the API key: invalid x-api-key; try the key form "x-api-key" instead of "bearer"'
    )
    assert api.get("/api/providers").json() == []
    llm.messages_wants = "bearer"
    other = api.post(
        "/api/providers", json=_body(llm, interfaces=_messages(llm, header="x-api-key"))
    )
    assert 'try the key form "bearer" instead of "x-api-key"' in _refused(other)


def test_a_messages_address_that_answers_not_found_says_it_has_no_v1(
    api: TestClient, llm: FakeLlm
) -> None:
    put_secret(api)
    llm.messages_status = 404
    refused = api.post("/api/providers", json=_body(llm, interfaces=_messages(llm)))
    assert _refused(refused) == (
        'The connection test failed: Anthropic Messages, model "small": HTTP 404: not found (check the address '
        "and the model): messages are off; the address is the one without /v1 at its end, the path /v1/messages "
        "is added to it"
    )


def test_a_messages_address_that_cannot_be_reached_or_is_no_messages_api_refuses_the_save(
    api: TestClient, llm: FakeLlm
) -> None:
    put_secret(api)
    with socket.socket() as closed:
        closed.bind(("127.0.0.1", 0))
        gone = f"http://127.0.0.1:{closed.getsockname()[1]}"
    unreachable = api.post(
        "/api/providers",
        json=_body(llm, interfaces={"anthropic_messages": {"base_url": gone}}),
    )
    assert _refused(unreachable) == (
        'The connection test failed: Anthropic Messages, model "small": The connection failed (ConnectError)'
    )
    page = api.post("/api/providers", json=_body(llm, interfaces=_messages(llm, "/html")))
    assert _refused(page) == (
        'The connection test failed: Anthropic Messages, model "small": The answer is not an Anthropic '
        "Messages answer (no content)"
    )
    assert api.get("/api/providers").json() == []


def test_the_address_of_the_second_interface_is_vetted_like_the_provider_address(
    api: TestClient, llm: FakeLlm
) -> None:
    """Cloud metadata addresses stay refused (the same guarded path), however the address is written."""
    put_secret(api)
    refused = api.post(
        "/api/providers",
        json=_body(llm, interfaces={"anthropic_messages": {"base_url": "http://169.254.169.254"}}),
    )
    assert _refused(refused) == (
        'The connection test failed: Anthropic Messages, model "small": '
        "The address is not allowed (cloud metadata address)"
    )


@pytest.mark.parametrize(
    ("base_url", "message"),
    [
        ("ftp://llm.example", "The address must be an http or https URL with a host"),
        ("llm.example:4000", "The address must be an http or https URL with a host"),
        ("http://user:pw@llm.example", "The address must not contain a user name or password"),
        ("https://llm.example/?x=1", "The address must not have a query or a fragment"),
    ],
)
def test_the_address_of_the_second_interface_follows_the_rules_of_the_provider_address(
    api: TestClient, llm: FakeLlm, base_url: str, message: str
) -> None:
    put_secret(api)
    body = _body(llm, interfaces={"anthropic_messages": {"base_url": base_url}})
    assert _refused(api.post("/api/providers", json=body)) == message
    assert _refused(api.post("/api/providers/test", json=body)) == message
    assert not llm.hits, "refused before any request is sent"


def test_an_http_address_of_the_second_interface_needs_the_confirmation_of_the_provider(
    api: TestClient, llm: FakeLlm
) -> None:
    put_secret(api)
    body = _body(
        llm,
        base_url="https://llm.example/v1",
        allow_http=False,
        interfaces=_messages(llm),
    )
    assert _refused(api.post("/api/providers", json=body)) == llm_client.UNENCRYPTED_REFUSED
    assert not llm.hits


def test_only_the_known_names_are_accepted_and_the_first_one_is_the_providers_own_address(
    api: TestClient, llm: FakeLlm
) -> None:
    put_secret(api)
    entry = {"base_url": llm.base()}
    unknown = api.post("/api/providers", json=_body(llm, interfaces={"gemini": entry}))
    assert _refused(unknown) == (
        'Unknown interface "gemini": the known ones are openai_chat, anthropic_messages'
    )
    implied = api.post("/api/providers", json=_body(llm, interfaces={"openai_chat": entry}))
    assert _refused(implied) == (
        "The interface openai_chat is the address of the provider itself (base_url): it is not set here"
    )
    assert api.get("/api/providers").json() == []


def test_a_key_form_outside_the_list_is_refused_by_name(api: TestClient, llm: FakeLlm) -> None:
    put_secret(api)
    response = api.post(
        "/api/providers", json=_body(llm, interfaces=_messages(llm, header="basic"))
    )
    assert response.status_code == 422
    (problem,) = response.json()["detail"]
    assert problem["loc"][-1] == "key_header"
    assert problem["msg"] == "Input should be 'bearer' or 'x-api-key'"
    extra = api.post("/api/providers", json=_body(llm, interfaces=_messages(llm, path="/x")))
    assert extra.status_code == 422 and extra.json()["detail"][0]["type"] == "extra_forbidden"


def test_openrouter_offers_its_own_interface_only(api: TestClient, llm: FakeLlm) -> None:
    put_secret(api)
    refused = api.post(
        "/api/providers",
        json={
            "kind": "openrouter",
            "name": "OR",
            "secret_name": "LLM_KEY",
            "interfaces": _messages(llm),
        },
    )
    assert (
        _refused(refused)
        == "OpenRouter offers the OpenAI chat interface only: leave interfaces out"
    )
    settings = api.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        db.execute(
            "INSERT INTO llm_providers (id, kind, name, secret_name, allow_http, is_default, created_at, updated_at) "
            "VALUES ('or', 'openrouter', 'Router', 'LLM_KEY', 0, 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        )
    assert api.get("/api/providers/or").json()["interfaces"] == {}
    patched = api.patch("/api/providers/or", json={"interfaces": _messages(llm)})
    assert (
        _refused(patched)
        == "OpenRouter offers the OpenAI chat interface only: leave interfaces out"
    )


def test_the_second_interface_is_tested_with_a_model_by_hand_or_the_first_listed_one(
    api: TestClient, llm: FakeLlm
) -> None:
    put_secret(api)
    # no default model named: the first model the provider lists
    result = api.post("/api/providers/test", json=_body(llm, interfaces=_messages(llm))).json()
    assert result["ok"] is True and llm.messages()[-1]["json"]["model"] == "small"
    # a provider without /models: the model defined by hand is the one for both steps
    by_hand = _body(
        llm, "/nomodels", models=[{"model_id": "mine"}], interfaces=_messages(llm, "/nomodels")
    )
    llm.hits.clear()
    result = api.post("/api/providers/test", json=by_hand).json()
    assert _steps(result) == [
        ("secret", True),
        ("models", True),
        ("completion", True),
        ("messages", True),
    ]
    assert [h["json"]["model"] for h in llm.completions() + llm.messages()] == ["mine", "mine"]
    # nothing lists a model and none is named: there is nothing to test it with
    llm.models = {"data": []}
    result = api.post("/api/providers/test", json=_body(llm, interfaces=_messages(llm))).json()
    assert result["ok"] is False
    assert result["steps"][-1] == {
        "name": "messages",
        "ok": False,
        "message": "The Anthropic Messages interface is tested with one model: define a model by hand or name a default model",
    }


def test_a_saved_provider_is_tested_again_with_its_interfaces_and_the_outcome_is_kept(
    api: TestClient, llm: FakeLlm
) -> None:
    provider = make_provider(api, llm, interfaces=_messages(llm))
    llm.hits.clear()
    again = api.post(f"/api/providers/{provider['id']}/test").json()
    assert again["ok"] is True and _steps(again)[-1] == ("messages", True)
    (hit,) = llm.messages()
    assert hit["json"]["model"] == "small", "the provider's default model is the probe model"
    llm.messages_status = 500
    failed = api.post(f"/api/providers/{provider['id']}/test").json()
    assert failed["ok"] is False and failed["steps"][-1]["name"] == "messages"
    kept = api.get(f"/api/providers/{provider['id']}").json()
    assert kept["check_ok"] is False
    assert kept["check_message"].startswith('Anthropic Messages, model "small": HTTP 500')


def test_the_interfaces_of_a_saved_provider_are_changed_tested_first_and_removed(
    api: TestClient, llm: FakeLlm
) -> None:
    provider = make_provider(api, llm)
    pid = provider["id"]
    assert provider["interfaces"] == {}
    # adding one: proved before it is saved
    llm.messages_wants = "x-api-key"
    llm.hits.clear()
    refused = api.patch(f"/api/providers/{pid}", json={"interfaces": _messages(llm)})
    assert 'try the key form "x-api-key" instead of "bearer"' in _refused(refused)
    assert _stored(api, pid) == "{}", "a refused change is not saved"
    changed = api.patch(
        f"/api/providers/{pid}", json={"interfaces": _messages(llm, header="x-api-key")}
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["interfaces"]["anthropic_messages"]["key_header"] == "x-api-key"
    assert json.loads(_stored(api, pid))["anthropic_messages"]["base_url"] == llm.base()
    # a change that is none of the connection does not test again and leaves them alone
    llm.hits.clear()
    renamed = api.patch(f"/api/providers/{pid}", json={"name": "Renamed"})
    assert renamed.json()["interfaces"] == changed.json()["interfaces"]
    assert not llm.hits, "a name is no connection"
    # the key form alone is a change of the connection
    other = api.patch(f"/api/providers/{pid}", json={"interfaces": _messages(llm)})
    assert other.status_code == 422, "the key form was proved, so the other one is refused"
    # taking them away needs no proof of them
    llm.hits.clear()
    removed = api.patch(f"/api/providers/{pid}", json={"interfaces": {}})
    assert removed.status_code == 200 and removed.json()["interfaces"] == {}
    assert _stored(api, pid) == "{}" and not _asked(llm)


def test_the_confirmation_of_http_cannot_be_withdrawn_while_a_second_address_needs_it(
    api: TestClient, llm: FakeLlm
) -> None:
    """The provider's own address is https (it needs nothing), the second one is http: the one confirmation covers both."""
    put_secret(api)
    settings = api.app.state.settings  # type: ignore[attr-defined]
    stated = json.dumps(_messages(llm))
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        db.execute(
            "INSERT INTO llm_providers (id, kind, name, base_url, secret_name, allow_http, is_default, interfaces, created_at, updated_at) "
            "VALUES ('mixed', 'openai_compatible', 'Mixed', 'https://llm.example/v1', 'LLM_KEY', 1, 0, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            (stated,),
        )
    assert api.get("/api/providers/mixed").json()["warnings"] == [providers_module.HTTP_WARNING], (
        "the second address is http: the warning is shown although the first one is https"
    )
    off = api.patch("/api/providers/mixed", json={"allow_http": False})
    assert _refused(off) == llm_client.UNENCRYPTED_REFUSED
    assert not llm.hits, "refused before any request is sent"
    renamed = api.patch("/api/providers/mixed", json={"name": "Still mixed"})
    assert renamed.status_code == 200, "an edit that withdraws nothing is not blocked"


def test_a_provider_stored_before_the_column_behaves_as_before(
    api: TestClient, llm: FakeLlm
) -> None:
    """A row that has no value for the column (the migration's default) states no interface, is read, tested and listed as ever."""
    put_secret(api)
    settings = api.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        db.execute(
            "INSERT INTO llm_providers (id, kind, name, base_url, secret_name, allow_http, is_default, created_at, updated_at) "
            "VALUES ('old', 'openai_compatible', 'Old', ?, 'LLM_KEY', 1, 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            (llm.url(),),
        )
    read = api.get("/api/providers/old").json()
    assert read["interfaces"] == {} and read["base_url"] == llm.url()
    tested = api.post("/api/providers/old/test").json()
    assert tested["ok"] is True and _steps(tested) == [("secret", True), ("models", True)]
    assert not _asked(llm), "a provider that states no second interface is not asked for it"
    assert [p["name"] for p in api.get("/api/providers").json()] == ["Old"]
    renamed = api.patch("/api/providers/old", json={"name": "Older"})
    assert renamed.status_code == 200 and renamed.json()["interfaces"] == {}


def test_a_damaged_value_of_the_column_reads_as_no_interfaces(
    api: TestClient, llm: FakeLlm
) -> None:
    provider = make_provider(api, llm)
    settings = api.app.state.settings  # type: ignore[attr-defined]
    for damaged in (
        "not json",
        "[]",
        '{"gemini": {"base_url": "https://x"}}',
        '{"anthropic_messages": 3}',
    ):
        with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
            db.execute("UPDATE llm_providers SET interfaces = ?", (damaged,))
        assert api.get(f"/api/providers/{provider['id']}").json()["interfaces"] == {}, damaged


# ── the interface found by the test, not typed (ADR-184, increment 8) ────────────────────────────


def test_a_provider_that_serves_the_messages_path_is_found_by_the_test_and_kept_with_the_provider(
    api: TestClient, llm: FakeLlm
) -> None:
    """The test sends an empty body, which a server must refuse with 400, so no token is spent; a 400 says the path is served. The address is the provider's own
    without ``/v1``, the key form the one that was accepted. The key is in no message."""
    put_secret(api)
    llm.validates_messages = True
    llm.messages_wants = "x-api-key"
    tested = api.post("/api/providers/test", json=_body(llm, default_model="small")).json()
    assert tested["ok"] is True
    assert tested["detected_interfaces"] == {
        "anthropic_messages": {"base_url": llm.base(), "key_header": "x-api-key"}
    }
    assert _steps(tested)[-1] == ("messages_detect", True)
    assert tested["steps"][-1]["message"].startswith(
        f"The Anthropic Messages interface is served at {llm.base()}/v1/messages (key form x-api-key)"
    )
    assert "sk-" not in json.dumps(tested)
    assert [h["json"] for h in llm.messages()] == [
        {},
        {},
    ]  # one per key form; never a model or a prompt
    created = api.post("/api/providers", json=_body(llm, default_model="small"))
    assert created.status_code == 201, created.text
    assert created.json()["interfaces"] == tested["detected_interfaces"]
    assert json.loads(_stored(api, created.json()["id"])) == tested["detected_interfaces"]


def test_a_provider_whose_messages_path_is_not_served_is_not_given_the_interface_and_the_test_still_passes(
    api: TestClient, llm: FakeLlm
) -> None:
    put_secret(api)
    llm.validates_messages = True
    llm.serves_messages = False
    body = _body(llm, default_model="small")
    tested = api.post("/api/providers/test", json=body).json()
    assert tested["ok"] is True
    assert tested["detected_interfaces"] == {}
    assert ("messages_detect", True) not in _steps(
        tested
    )  # a provider without the interface is no failure and no noise
    created = api.post("/api/providers", json=body)
    assert created.status_code == 201, created.text
    assert created.json()["interfaces"] == {}


def test_a_stated_interface_is_never_replaced_by_the_one_found_and_a_retest_stores_what_it_finds(
    api: TestClient, llm: FakeLlm
) -> None:
    provider = make_provider(api, llm)
    assert provider["interfaces"] == {}  # the stand-in did not validate: nothing was found
    llm.validates_messages = True
    retested = api.post(f"/api/providers/{provider['id']}/test")
    assert retested.status_code == 200, retested.text
    assert api.get(f"/api/providers/{provider['id']}").json()["interfaces"] == {
        "anthropic_messages": {"base_url": llm.base(), "key_header": "bearer"}
    }
    stated = {"anthropic_messages": {"base_url": llm.base(), "key_header": "x-api-key"}}
    other = api.post(
        "/api/providers", json=_body(llm, name="Stated", default_model="small", interfaces=stated)
    )
    assert other.status_code == 201, other.text
    assert other.json()["interfaces"] == stated


def test_openrouter_is_given_the_messages_interface_when_its_path_is_served_and_not_when_it_is_not(
    api: TestClient, openrouter: FakeLlm
) -> None:
    """OpenRouter serves the Anthropic Messages path at its own address without /v1, so the test detects it as for a custom provider; the
    detected entry is what lets Claude Code use it. Without the path nothing is added and the test passes."""
    put_secret(api, "OPENROUTER_KEY")
    body = {"kind": "openrouter", "name": "OpenRouter", "secret_name": "OPENROUTER_KEY"}
    openrouter.validates_messages = True
    tested = api.post("/api/providers/test", json=body).json()
    assert tested["ok"] is True
    assert tested["detected_interfaces"] == {
        "anthropic_messages": {"base_url": openrouter.base(), "key_header": "bearer"}
    }
    assert _steps(tested)[-1] == ("messages_detect", True)
    assert [h["json"] for h in openrouter.messages()] == [
        {}
    ]  # one empty probe, the bearer form is accepted at once: no model, no prompt
    created = api.post("/api/providers", json=body)
    assert created.status_code == 201, created.text
    assert created.json()["interfaces"] == tested["detected_interfaces"]
    assert (
        api.post("/api/providers", json={**body, "name": "Second"}).json()["detail"]
        == "OpenRouter is set up already"
    )
    # what the owner states for OpenRouter is still refused: only the test may add the interface
    stated = {"anthropic_messages": {"base_url": openrouter.base(), "key_header": "bearer"}}
    refused = api.patch(f"/api/providers/{created.json()['id']}", json={"interfaces": stated})
    assert refused.status_code == 422
    assert (
        refused.json()["detail"]
        == "OpenRouter offers the OpenAI chat interface only: leave interfaces out"
    )


def test_openrouter_without_the_messages_path_gets_no_interface_and_the_test_still_passes(
    api: TestClient, openrouter: FakeLlm
) -> None:
    put_secret(api, "OPENROUTER_KEY")
    openrouter.validates_messages = True
    openrouter.serves_messages = False
    body = {"kind": "openrouter", "name": "OpenRouter", "secret_name": "OPENROUTER_KEY"}
    tested = api.post("/api/providers/test", json=body).json()
    assert tested["ok"] is True
    assert tested["detected_interfaces"] == {}
    assert ("messages_detect", True) not in _steps(tested)


# ── the summary view: rows without the model tables ────────────────────


def test_the_summary_view_lists_the_rows_without_models_and_with_their_counts(
    api: TestClient, llm: FakeLlm
) -> None:
    first = make_provider(api, llm)
    other = make_provider(api, llm, name="Other", is_default=False)
    api.post(f"/api/providers/{other['id']}/models", json={"model_id": "own"}).raise_for_status()
    summary = api.get("/api/providers?view=summary")
    assert summary.status_code == 200, summary.text
    rows = {row["name"]: row for row in summary.json()}
    assert list(rows) == ["Local", "Other"]  # by name, like the full list
    assert all("models" not in row for row in rows.values())
    assert (rows["Local"]["model_count"], rows["Local"]["enabled_model_count"]) == (2, 1)
    assert (rows["Other"]["model_count"], rows["Other"]["enabled_model_count"]) == (3, 2)
    assert API_KEY not in summary.text
    assert rows["Local"]["secret_name"] == "LLM_KEY" and rows["Local"]["secret_exists"] is True
    assert first["id"] == rows["Local"]["id"]


def test_a_summary_row_has_every_field_of_the_full_row_but_the_models(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    (full,) = api.get("/api/providers").json()
    (row,) = api.get("/api/providers?view=summary").json()
    counts = {"model_count": len(full["models"]), "enabled_model_count": 1}
    assert row == {**{k: v for k, v in full.items() if k != "models"}, **counts}


def test_the_list_without_a_view_is_the_full_list_and_another_view_is_refused(
    api: TestClient, llm: FakeLlm
) -> None:
    provider = make_provider(api, llm)
    assert api.get("/api/providers").json() == [provider]
    assert api.get("/api/providers?view=everything").status_code == 422


def test_the_models_of_one_provider_come_from_its_own_read(api: TestClient, llm: FakeLlm) -> None:
    provider = make_provider(api, llm)
    (row,) = api.get("/api/providers?view=summary").json()
    assert "models" not in row
    assert [m["model_id"] for m in api.get(f"/api/providers/{row['id']}").json()["models"]] == [
        m["model_id"] for m in provider["models"]
    ]
