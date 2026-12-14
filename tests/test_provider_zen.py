"""The provider kind OpenCode Zen (ADR-184, 5.5, increment 6): OpenCode's own paid service as a record, for OpenCode only.

The service is a stand-in on this host (the fixed addresses of the code are pointed at it, as ``test_providers_api.py`` does for OpenRouter); its model
list is ``tests/fixtures/opencode_zen_models.json``, a trimmed copy of the real list (``GET https://opencode.ai/inference/v1/models``, read on
2026-12-13 23:40 UTC: 128 entries, 84 of type ``chat``, 10 of them free): the entries keep the real fields ``id``, ``name``, ``type``, ``limit``, ``cost`` and
``api``, and the 19 kept are one or two of every kind the real list has (free and priced chat models of every API family, and models that are not chat models).
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.agents import client as llm_client
from openartifact.agents import interfaces as ifaces
from openartifact.agents import runtimes
from openartifact.agents.freeze import load_providers
from openartifact.agents.resolve import (
    ProviderInfo,
    freeze,
    interfaces_of,
    pick_fallback,
    pick_maintained,
    pick_provider,
)
from openartifact.agents.schemas import AgentConfig
from openartifact.agents.service import publish_problems
from openartifact.assistant.config import AssistantConfig, AssistantError, check_provider
from openartifact.engine import external_runner, http_runner
from openartifact.engine.context import NodeIndex, RunContext, RunView
from openartifact.models import LlmModel, LlmProvider
from openartifact.relay import tokens
from tests.agent_support import FakeLlm, put_secret
from tests.helpers import db_session_context
from tests.relay_support import Conn, Seen, relay_harness
from tests.test_external_maintained_provider import MAINTAINED, _agent_of, _provider
from tests.test_providers_api import api, llm, make_api

__all__ = ["api", "llm", "make_api"]  # fixtures used by name

FIXTURE = Path(__file__).parent / "fixtures" / "opencode_zen_models.json"
#: What the filter keeps of the fixture: the chat models that have a price, of every API family the service has.
PRICED_CHAT = {
    "glm-5.3-flash",
    "kimi-k3",
    "claude-haiku-4-5",
    "qwen3.5-plus",
    "gpt-5.4-nano",
    "gemini-3.5-flash",
    "deepseek-v4.1-flash",
}
#: Chat models with a price of 0: the free tier, which answers 403 to every client but OpenCode (so they stay with the keyless provider). ``big-pickle`` has
#: no "free" in its name, which is why the price decides and not the name.
FREE_CHAT = {"big-pickle", "mimo-v2.6-flash-free", "flint-v1.1-free", "subq-savant-1.4-free"}
#: Models that are not chat models, priced or free.
NOT_CHAT = {
    "text-embedding-3-small",
    "gpt-image-2.5-sunburst",
    "seedance-2.5",
    "kokoro-82m",
    "whisper-large-v3",
    "jev-1.14",
    "jev-1.13-free",
    "gpt-live-1",
}
#: The cheapest priced chat model that the service itself serves with the OpenAI chat interface (the others are translated by the service): the model
#: of the test of the connection. glm-5.3-flash costs 0.15 + 0.5, deepseek-v4.1-flash 0.12 + 0.48 per million tokens.
CHEAPEST = "deepseek-v4.1-flash"
ZEN_KEY = "sk-zen-ZENKEYZENKEYZENKEY0123456789"
USED_BY_OPENCODE_ONLY = "OpenCode Zen is used by OpenCode only: it cannot be the default provider"
NOT_FOR_OTHERS = 'The provider "Zen" is of the kind OpenCode Zen, which only OpenCode can use: choose another provider'


def test_the_fixture_is_the_shape_of_the_real_list_and_holds_what_these_tests_name() -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert data["object"] == "list"
    ids = {entry["id"] for entry in data["data"]}
    assert ids == PRICED_CHAT | FREE_CHAT | NOT_CHAT, "the sets named here are the whole fixture"
    assert {e["type"] for e in data["data"] if e["id"] in PRICED_CHAT | FREE_CHAT} == {"chat"}
    assert {e["type"] for e in data["data"] if e["id"] in NOT_CHAT}.isdisjoint({"chat"})


@pytest.fixture
def zen(llm: FakeLlm, monkeypatch: pytest.MonkeyPatch) -> FakeLlm:
    """The service on this host: its chat address and its model list answer here, and the one test may reach a loopback address."""
    llm.models = json.loads(FIXTURE.read_text(encoding="utf-8"))
    monkeypatch.setattr(llm_client, "OPENCODE_ZEN_URL", llm.url("/openai"))
    monkeypatch.setattr(llm_client, "OPENCODE_ZEN_MODELS_URL", llm.url())
    real = http_runner.address_problem
    monkeypatch.setattr(
        http_runner,
        "address_problem",
        lambda address, allow: None if address.is_loopback else real(address, allow),
    )
    return llm


def _body(**changes: Any) -> dict[str, Any]:
    return {"kind": "opencode_zen", "name": "OpenCode Zen", "secret_name": "ZEN_KEY", **changes}


def _create(api: TestClient, **changes: Any) -> Any:
    return api.post("/api/providers", json=_body(**changes))


def _saved(api: TestClient, zen: FakeLlm, **changes: Any) -> dict[str, Any]:
    put_secret(api, "ZEN_KEY", ZEN_KEY)
    response = _create(api, **changes)
    assert response.status_code == 201, response.text
    zen.hits.clear()
    return response.json()  # type: ignore[no-any-return]


def _refused(response: Any, status: int = 422) -> str:
    assert response.status_code == status, response.text
    return str(response.json()["detail"])


def _steps(result: dict[str, Any]) -> list[tuple[str, bool]]:
    return [(s["name"], s["ok"]) for s in result["steps"]]


# ── the filter: chat models that have a price ───────────────────────────


def _price(text: Any) -> dict[str, Any]:
    return {"type": "chat", "cost": {"text": text}}


@pytest.mark.parametrize(
    ("entry", "kept"),
    [
        (_price({"input": {"price": 0.12}, "output": {"price": 0.48}}), True),
        (_price({"input": {"price": 0}, "output": {"price": 0.4}}), True),
        (_price({"input": {"price": 2, "cache": {"read": 0.1}}}), True),
        (_price({"input": {"price": 0}, "output": {"price": 0}}), False),
        (_price({}), False),
        (_price({"input": {"price": "1"}, "output": {"price": "1"}}), False),
        (_price({"input": {"price": True}}), False),
        (_price({"input": {"price": -1}}), False),
        (_price({"input": "1"}), False),
        ({"type": "chat"}, False),
        ({"type": "chat", "cost": "free"}, False),
        ({"cost": {"text": {"input": {"price": 1}}}}, False),
        ({"type": "embedding", "cost": {"text": {"input": {"price": 1}}}}, False),
        (
            {"type": "image", "cost": {"text": {"input": {"price": 8}, "output": {"price": 30}}}},
            False,
        ),
    ],
)
def test_a_model_is_kept_only_when_it_is_a_chat_model_and_a_text_price_above_zero_is_stated(
    entry: dict[str, Any], kept: bool
) -> None:
    """What is not known to be priced is not kept: a free-tier model answers 403 to this application, so the list errs on the side of leaving it out."""
    assert llm_client.is_priced_chat(entry) is kept


async def test_the_list_of_the_service_keeps_the_priced_chat_models_and_the_cheapest_one_that_speaks_chat(
    zen: FakeLlm,
) -> None:
    found = await llm_client.list_zen_models(timeout=5)
    assert {model_id for model_id, _ in found.models} == PRICED_CHAT
    assert dict(found.models)["kimi-k3"] == "Kimi K3"  # the label is the service's own name
    assert found.cheapest == CHEAPEST
    # the list is public: asked for without a key, at the address the service documents for it
    [hit] = zen.hits
    assert (hit["method"], hit["path"]) == ("GET", "/v1/models")
    assert "authorization" not in hit["headers"] and "x-api-key" not in hit["headers"]


async def test_the_cheapest_model_is_one_the_service_itself_serves_with_chat_completions_when_there_is_one(
    zen: FakeLlm,
) -> None:
    """claude-haiku-4-5 and qwen3.5-plus are served by the Messages interface and gpt-5.4-nano by Responses: the service translates them for the chat address,
    which is nothing the test of a connection should depend on. Without a native one, the cheapest of all is taken."""
    data = zen.models["data"]
    zen.models = {
        "data": [
            e for e in data if "chat-completions" not in e.get("api", {}) and e["id"] in PRICED_CHAT
        ]
    }
    found = await llm_client.list_zen_models(timeout=5)
    assert {m for m, _ in found.models} == {
        "claude-haiku-4-5",
        "qwen3.5-plus",
        "gpt-5.4-nano",
        "gemini-3.5-flash",
    }
    assert (
        found.cheapest == "qwen3.5-plus"
    )  # 0.2 + 1.2, against 1 + 5, 0.2 + 1.25 (nano) and 1.5 + 9


async def test_a_list_with_no_priced_chat_model_is_not_a_model_list_of_this_kind(
    zen: FakeLlm,
) -> None:
    zen.models = {"data": [e for e in zen.models["data"] if e["id"] in FREE_CHAT | NOT_CHAT]}
    with pytest.raises(llm_client.IncompatibleError, match="lists no chat model with a price"):
        await llm_client.list_zen_models(timeout=5)


# ── the record: created, read, tested, changed ──────────────────────────


def test_the_kind_has_a_fixed_address_and_one_interface_and_keeps_only_priced_chat_models(
    api: TestClient, zen: FakeLlm
) -> None:
    put_secret(api, "ZEN_KEY", ZEN_KEY)
    response = _create(
        api, allow_http=True
    )  # (http means nothing at a fixed https address, as for OpenRouter)
    assert response.status_code == 201, response.text
    provider = response.json()
    assert (provider["kind"], provider["name"]) == ("opencode_zen", "OpenCode Zen")
    assert provider["base_url"] == zen.url("/openai") and provider["allow_http"] is False
    assert (provider["secret_name"], provider["secret_exists"]) == ("ZEN_KEY", True)
    assert provider["interfaces"] == {}
    assert provider["check_ok"] is True
    assert provider["check_message"] == (
        f'A minimal chat completion with model "{CHEAPEST}" was answered in the OpenAI format'
    )
    models = {m["model_id"]: m for m in provider["models"]}
    assert set(models) == PRICED_CHAT, (
        "no free-tier model, no embedding, image, video or speech model"
    )
    assert all(m["enabled"] is False and m["source"] == "fetched" for m in models.values())
    assert ZEN_KEY not in json.dumps(provider)
    # the offered address is the one of the code: nothing of it is stored, so a change of the service's address is a change of the code
    settings = api.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        assert db.execute("SELECT kind, base_url, interfaces FROM llm_providers").fetchall() == [
            ("opencode_zen", None, "{}")
        ]
    assert api.get(f"/api/providers/{provider['id']}").json() == provider


def test_the_connection_test_asks_the_list_without_a_key_then_sends_one_minimal_completion_to_the_cheapest_model(
    api: TestClient, zen: FakeLlm
) -> None:
    """The service has no free key check (as OpenRouter has ``/key``), so the key is proved by one call: a completion of one token."""
    put_secret(api, "ZEN_KEY", ZEN_KEY)
    result = api.post("/api/providers/test", json=_body()).json()
    assert result["ok"] is True and result["lists_models"] is True
    assert set(result["models"]) == PRICED_CHAT
    assert _steps(result) == [("secret", True), ("models", True), ("completion", True)]
    assert result["steps"][1]["message"] == "/models lists 7 models in the OpenAI format"
    assert [(h["method"], h["path"]) for h in zen.hits] == [
        ("GET", "/v1/models"),
        ("POST", "/openai/v1/chat/completions"),
    ], "no /key step: this kind has none"
    list_hit, call = zen.hits
    assert "authorization" not in list_hit["headers"]
    assert call["headers"]["authorization"] == f"Bearer {ZEN_KEY}"
    assert call["json"] == {
        "model": CHEAPEST,
        "messages": [{"role": "user", "content": "ping"}],
        "stream": False,
        "max_tokens": 1,
    }
    assert api.get("/api/providers").json() == []  # a test saves nothing


def test_the_test_uses_the_default_model_that_is_named_when_the_service_lists_it(
    api: TestClient, zen: FakeLlm
) -> None:
    put_secret(api, "ZEN_KEY", ZEN_KEY)
    provider = _create(api, default_model="kimi-k3").json()
    assert zen.completions()[-1]["json"]["model"] == "kimi-k3"
    assert provider["default_model"] == "kimi-k3"
    enabled = {m["model_id"] for m in provider["models"] if m["enabled"]}
    assert enabled == {"kimi-k3"}  # the default model is switched on, as for every provider


def test_a_model_of_the_free_tier_is_not_a_model_of_this_provider_so_it_cannot_be_its_default(
    api: TestClient, zen: FakeLlm
) -> None:
    put_secret(api, "ZEN_KEY", ZEN_KEY)
    refused = _create(api, default_model="big-pickle")
    assert _refused(refused) == 'The default model "big-pickle" is not a model of the provider'
    assert api.get("/api/providers").json() == []


def test_a_key_the_service_does_not_accept_is_not_saved_and_the_sentence_names_the_model_and_the_status(
    api: TestClient, zen: FakeLlm
) -> None:
    put_secret(api, "ZEN_KEY", ZEN_KEY)
    zen.script.append((401, {"error": {"message": "Invalid API key"}}))
    refused = _create(api)
    assert _refused(refused) == (
        f'The connection test failed: Model "{CHEAPEST}": HTTP 401: the provider did not accept the API key: Invalid API key'
    )
    assert api.get("/api/providers").json() == []


def test_the_secret_is_required_the_address_models_and_interfaces_are_refused_and_one_record_is_enough(
    api: TestClient, zen: FakeLlm
) -> None:
    put_secret(api, "ZEN_KEY", ZEN_KEY)
    assert _refused(api.post("/api/providers", json={"kind": "opencode_zen", "name": "Z"})) == (
        "OpenCode Zen needs the secret that holds its API key"
    )
    assert _refused(_create(api, base_url="https://opencode.ai/inference")) == (
        "OpenCode Zen has a fixed address: leave base_url out"
    )
    assert _refused(_create(api, models=[{"model_id": "mine"}])) == (
        "OpenCode Zen's models come from its own list"
    )
    interfaces = {"anthropic_messages": {"base_url": "https://opencode.ai/inference/anthropic"}}
    assert _refused(_create(api, interfaces=interfaces)) == (
        "OpenCode Zen offers the OpenAI chat interface only: leave interfaces out"
    )
    assert _refused(_create(api, is_default=True)) == USED_BY_OPENCODE_ONLY
    assert zen.hits == [], "every one of these is refused before the service is asked"
    assert _create(api).status_code == 201
    again = _create(api, name="Second")
    assert _refused(again, 409) == "OpenCode Zen is set up already"


def test_the_address_and_the_interfaces_cannot_be_changed_and_a_new_secret_is_tested_again(
    api: TestClient, zen: FakeLlm
) -> None:
    provider = _saved(api, zen)
    url = f"/api/providers/{provider['id']}"
    assert _refused(api.patch(url, json={"base_url": "https://elsewhere.example/v1"})) == (
        "OpenCode Zen has a fixed address"
    )
    interfaces = {"anthropic_messages": {"base_url": "https://opencode.ai/inference/anthropic"}}
    assert _refused(api.patch(url, json={"interfaces": interfaces})) == (
        "OpenCode Zen offers the OpenAI chat interface only: leave interfaces out"
    )
    assert _refused(api.patch(url, json={"is_default": True})) == USED_BY_OPENCODE_ONLY
    # http confirmation means nothing at a fixed address: it stays off and nothing is tested for it
    unchanged = api.patch(url, json={"allow_http": True})
    assert unchanged.status_code == 200 and unchanged.json()["allow_http"] is False
    assert zen.hits == []
    # plain changes are saved without a call
    renamed = api.patch(url, json={"name": "Zen", "default_model": "kimi-k3"})
    assert renamed.status_code == 200, renamed.text
    assert (renamed.json()["name"], renamed.json()["default_model"]) == ("Zen", "kimi-k3")
    assert zen.hits == []
    # a free-tier model is no model of the provider
    assert _refused(api.patch(url, json={"default_model": "big-pickle"})) == (
        '"big-pickle" is not a model of the provider'
    )
    # a new secret is a new key: tested like a new provider, with the new key
    put_secret(api, "ZEN_KEY_2", "sk-zen-OTHEROTHEROTHER0123456789")
    changed = api.patch(url, json={"secret_name": "ZEN_KEY_2"})
    assert changed.status_code == 200, changed.text
    assert (
        zen.completions()[-1]["headers"]["authorization"]
        == "Bearer sk-zen-OTHEROTHEROTHER0123456789"
    )
    assert changed.json()["secret_name"] == "ZEN_KEY_2"


def test_models_cannot_be_defined_by_hand_and_a_refresh_reads_the_list_with_the_same_filter(
    api: TestClient, zen: FakeLlm
) -> None:
    provider = _saved(api, zen)
    url = f"/api/providers/{provider['id']}"
    assert _refused(api.post(f"{url}/models", json={"model_id": "own"}), 409) == (
        "OpenCode Zen's models come from its own list"
    )
    # the service makes one model free and lists a new one that is priced and one that is only a free-tier model
    for entry in zen.models["data"]:
        if entry["id"] == "kimi-k3":
            entry["cost"] = {"text": {"input": {"price": 0}, "output": {"price": 0}}}
    zen.models["data"] += [
        {**zen.models["data"][-1], "id": "new-priced", "type": "chat", "name": "New"},
        {**zen.models["data"][0], "id": "new-free", "type": "chat", "name": "New free"},
    ]
    zen.models["data"][-2]["cost"] = {"text": {"input": {"price": 1}, "output": {"price": 2}}}
    zen.hits.clear()
    refreshed = api.post(f"{url}/models/refresh")
    assert refreshed.status_code == 200, refreshed.text
    models = {m["model_id"]: m for m in refreshed.json()["models"]}
    assert models["new-priced"]["available"] is True
    assert "new-free" not in models
    assert models["kimi-k3"]["available"] is False, (
        "a model that became free is no longer listed for this provider"
    )
    assert [h["path"] for h in zen.hits] == ["/v1/models"], "a refresh asks the list only"


def test_a_refresh_that_finds_no_priced_chat_model_is_refused_and_changes_nothing(
    api: TestClient, zen: FakeLlm
) -> None:
    provider = _saved(api, zen)
    zen.models = {"data": [e for e in zen.models["data"] if e["id"] in FREE_CHAT]}
    refused = api.post(f"/api/providers/{provider['id']}/models/refresh")
    assert (
        refused.status_code == 409
        and "lists no chat model with a price" in refused.json()["detail"]
    )
    after = api.get(f"/api/providers/{provider['id']}").json()
    assert {m["model_id"] for m in after["models"] if m["available"]} == PRICED_CHAT


def test_the_test_of_a_saved_provider_is_made_again_with_the_default_model_when_the_service_lists_it(
    api: TestClient, zen: FakeLlm
) -> None:
    provider = _saved(api, zen, default_model="kimi-k3")
    assert api.post(f"/api/providers/{provider['id']}/test").json()["ok"] is True
    assert zen.completions()[-1]["json"]["model"] == "kimi-k3"
    # a model the service does not list any more is not asked for: the cheapest one is
    zen.models = {"data": [e for e in zen.models["data"] if e["id"] != "kimi-k3"]}
    assert api.post(f"/api/providers/{provider['id']}/test").json()["ok"] is True
    assert zen.completions()[-1]["json"]["model"] == CHEAPEST


# ── who may use it: OpenCode, and nobody else ───────────────────────────


def _zen(**changes: Any) -> ProviderInfo:
    return _provider(
        "z1",
        "kimi-k3",
        name="Zen",
        secret="ZEN_KEY",
        kind="opencode_zen",
        base_url="https://opencode.ai/inference/openai/v1",
        allow_http=False,
        **changes,
    )


ZEN_ONLY = {"z1": _zen()}
CODER: dict[str, Any] = {
    "runtime": "opencode",
    "provider_id": "z1",
    "model": "kimi-k3",
    "user_prompt": "Fix: ${input.ticket}",
    "inputs": [{"name": "ticket", "required": True}],
    "push": False,
}


def test_an_internal_agent_that_chooses_the_provider_is_refused_with_a_plain_sentence() -> None:
    config = {"provider_id": "z1", "model": "kimi-k3"}
    provider, model, problems = pick_provider(config, None, ZEN_ONLY)
    assert provider is not None and provider.id == "z1" and model is None
    assert problems == [NOT_FOR_OTHERS]
    # the node's own choice is refused the same way
    assert pick_provider({}, {"provider_id": "z1", "model": "kimi-k3"}, ZEN_ONLY)[2] == [
        NOT_FOR_OTHERS
    ]


def test_an_internal_node_with_that_provider_is_frozen_with_the_reason_and_no_candidate() -> None:
    agent = _agent_of({"user_prompt": "Say hi", "provider_id": "z1", "model": "kimi-k3"})
    frozen = freeze(agent, {"agent_id": "a1"}, ZEN_ONLY)
    assert frozen["error"] == NOT_FOR_OTHERS
    assert frozen["settings"]["candidates"] == []


def test_the_provider_is_checked_when_an_internal_agent_is_published_with_or_without_a_model() -> (
    None
):
    for config in (
        AgentConfig(user_prompt="Say hi", provider_id="z1", model="kimi-k3"),
        AgentConfig(user_prompt="Say hi", provider_id="z1"),
    ):
        assert publish_problems(config, ZEN_ONLY) == [NOT_FOR_OTHERS]


def test_a_fallback_of_that_kind_is_refused_too_and_says_that_it_is_the_fallback() -> None:
    providers = {"p1": _provider("p1", "m1", name="Main"), **ZEN_ONLY}
    config = {
        "provider_id": "p1",
        "model": "m1",
        "fallback_provider_id": "z1",
        "fallback_model": "kimi-k3",
    }
    main = pick_provider(config, None, providers)
    assert main[2] == []
    assert pick_fallback(config, None, providers, main[:2])[2] == [
        NOT_FOR_OTHERS.replace("The provider", "The fallback provider")
    ]


async def test_the_assistant_is_refused_that_provider_with_the_same_sentence(
    migrated_settings: Any,
) -> None:
    async with db_session_context(migrated_settings) as session:
        session.add(
            LlmProvider(
                id="z1", kind="opencode_zen", name="Zen", secret_name="ZEN_KEY", interfaces="{}"
            )
        )
        await session.flush()
        session.add(
            LlmModel(id="m1", provider_id="z1", model_id="kimi-k3", source="fetched", enabled=True)
        )
        await session.flush()
        with pytest.raises(AssistantError, match=f"^Provider: {NOT_FOR_OTHERS}$"):
            await check_provider(session, AssistantConfig(provider_id="z1", model="kimi-k3"))


def test_opencode_is_not_refused_and_its_node_is_frozen_with_the_fixed_address_and_the_one_interface() -> (
    None
):
    chosen, model, problems = pick_maintained(CODER, None, ZEN_ONLY, "opencode")
    assert (chosen, model, problems) == (ZEN_ONLY["z1"], "kimi-k3", [])
    assert publish_problems(AgentConfig(**CODER), ZEN_ONLY) == []
    frozen = freeze(
        _agent_of(CODER), {"agent_id": "a1", "inputs": "ticket = ${var.ticket}"}, ZEN_ONLY
    )
    assert frozen["error"] is None
    assert (frozen["runtime"], frozen["interface"], frozen["model"]) == (
        "opencode",
        "openai_chat",
        "kimi-k3",
    )
    assert frozen["provider"]["kind"] == "opencode_zen"
    assert frozen["provider"]["interfaces"] == {
        "openai_chat": {
            "base_url": "https://opencode.ai/inference/openai/v1",
            "key_header": "bearer",
        }
    }
    assert frozen["provider"]["secret_name"] == "ZEN_KEY"
    assert ZEN_KEY not in json.dumps(frozen)


def test_claude_code_is_refused_by_the_interface_the_kind_does_not_offer_and_with_the_sentence_of_the_kind() -> (
    None
):
    """The kind declares ``openai_chat`` only, so the interface rule alone refuses a runtime that speaks Anthropic Messages (there is no mechanism besides it);
    the sentence a person reads is the one of the kind, which says who may use it, and not the advice to add an interface that this kind cannot have."""
    assert interfaces_of(ZEN_ONLY["z1"]).keys() == {ifaces.OPENAI_CHAT}
    reason = runtimes.interface_problem("claude_code", "Zen", interfaces_of(ZEN_ONLY["z1"]))
    assert reason is not None
    assert (
        'Claude Code speaks the Anthropic Messages interface, which the provider "Zen" does not offer'
        in reason
    )
    assert pick_maintained(CODER, None, ZEN_ONLY, "claude_code")[2] == [NOT_FOR_OTHERS]


# ── OpenCode through the relay to the fixed address ─────────────────────


@pytest.fixture
def directory() -> Iterator[Path]:
    """A directory with a short path: a Unix socket path has at most 107 bytes (a pytest directory may be longer)."""
    path = Path(tempfile.mkdtemp(prefix="oa-zen-", dir="/tmp"))
    yield path
    shutil.rmtree(path, ignore_errors=True)


async def _frozen_node(migrated_settings: Any, key_secret: str = "ZEN_KEY") -> dict[str, Any]:
    """The node of an OpenCode agent as the application freezes it: the provider is read from the database by the code that reads it for a run."""
    async with db_session_context(migrated_settings) as session:
        session.add(
            LlmProvider(
                id="z1",
                kind="opencode_zen",
                name="Zen",
                secret_name=key_secret,
                interfaces="{}",
                default_model=None,
            )
        )
        await session.flush()
        session.add(
            LlmModel(
                id="m1",
                provider_id="z1",
                model_id=CHEAPEST,
                source="fetched",
                enabled=True,
                available=True,
            )
        )
        await session.flush()
        providers = await load_providers(session)
    config = {"agent_id": "a1", "inputs": "ticket = ${var.ticket}"}
    agent = _agent_of({**MAINTAINED, "provider_id": "z1", "model": CHEAPEST})
    return {
        "id": "n1node-0000-0000",
        "name": "Code",
        "kind": "agent",
        "config": config,
        "agent": freeze(agent, config, providers),
    }


async def _ok(seen: Seen, conn: Conn) -> None:
    await conn.reply(200, {"content-type": "application/json"}, b'{"id": "chatcmpl-1"}')


async def test_opencode_reaches_the_service_through_the_relay_at_the_fixed_address_with_the_key_of_the_record(
    migrated_settings: Any,
    directory: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with relay_harness(directory, handler=_ok) as harness:
        # the service is the stand-in of the relay; its address is the fixed one of the code (the one test may reach a loopback address)
        monkeypatch.setattr(llm_client, "OPENCODE_ZEN_URL", f"{harness.provider.url}/openai/v1")
        real = http_runner.address_problem
        monkeypatch.setattr(
            http_runner,
            "address_problem",
            lambda a, allow: None if a.is_loopback else real(a, allow),
        )
        node = await _frozen_node(migrated_settings)
        agent = node["agent"]
        assert agent["error"] is None, agent["error"]
        assert (
            agent["provider"]["interfaces"]["openai_chat"]["base_url"]
            == f"{harness.provider.url}/openai/v1"
        )
        # the node opens its token the way the engine does (the stand-in is http, which the real address is not: the one thing the test lifts)
        real_open = harness.tokens.open
        monkeypatch.setattr(tokens, "open", lambda **kw: real_open(**{**kw, "allow_http": True}))
        token = external_runner._open_token(
            node,
            RunView(RunContext({"vars": {}}), NodeIndex(), execution_id="e1"),
            agent["provider"],
            agent["interface"],
            agent["model"],
            ZEN_KEY,
            lifetime_seconds=60,
        )
        record = harness.tokens.lookup(token)
        assert record is not None
        assert (record.provider_kind, record.interface, record.model) == (
            "opencode_zen",
            "openai_chat",
            CHEAPEST,
        )
        assert record.allow_private is False, (
            "the fixed address of the service is a public one and never a private one"
        )
        got = await harness.post("/v1/chat/completions", token, {"model": CHEAPEST, "stream": True})
        assert got.status_code == 200
        [seen] = harness.provider.seen
        # the call goes to the fixed address plus the fixed path, with the key of the record and not the token of the run
        assert (seen.method, seen.target) == ("POST", "/openai/v1/chat/completions")
        assert seen.headers["authorization"] == f"Bearer {ZEN_KEY}"
        assert token not in json.dumps(seen.headers)
        assert json.loads(seen.body)["model"] == CHEAPEST
        # no other model than the one of the run
        other = await harness.post("/v1/chat/completions", token, {"model": "kimi-k3"})
        assert other.status_code == 400 and len(harness.provider.seen) == 1


async def test_a_private_address_is_never_reached_for_this_kind_even_where_the_other_kinds_may(
    migrated_settings: Any,
    directory: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The check of the address is not lifted here, so the stand-in on this host is refused: the relay treats the kind as it treats OpenRouter."""
    async with relay_harness(directory, handler=_ok) as harness:
        monkeypatch.setattr(llm_client, "OPENCODE_ZEN_URL", f"{harness.provider.url}/openai/v1")
        node = await _frozen_node(migrated_settings)
        agent = node["agent"]
        real_open = harness.tokens.open
        monkeypatch.setattr(tokens, "open", lambda **kw: real_open(**{**kw, "allow_http": True}))
        token = external_runner._open_token(
            node,
            RunView(RunContext({"vars": {}}), NodeIndex(), execution_id="e1"),
            agent["provider"],
            agent["interface"],
            agent["model"],
            ZEN_KEY,
            lifetime_seconds=60,
        )
        got = await harness.post("/v1/chat/completions", token, {"model": CHEAPEST})
        assert got.status_code == 502
        assert harness.provider.seen == []
        assert ZEN_KEY not in got.text


# ── the code says it once ───────────────────────────────────────────────


def test_the_kinds_that_fix_their_address_are_the_ones_of_the_code(zen: FakeLlm) -> None:
    assert llm_client.fixed_address("openrouter") == llm_client.OPENROUTER_URL
    assert llm_client.fixed_address("opencode_zen") == zen.url("/openai")
    assert llm_client.fixed_address("openai_compatible") is None
