"""The fallback model of an agent (ADR-173): two settings of the agent and of its nodes, the ordered candidate list they resolve to, the
refusals when saving and publishing, the external runtimes (which have no fallback) and the copy into a version; runs through the API.
The switch itself is tested in ``tests/test_agent_switch.py``."""

from __future__ import annotations

import re
from collections.abc import Generator, Iterator
from pathlib import Path
from typing import Any, Literal

import pytest
from fastapi.testclient import TestClient

from openartifact.agents import runtimes
from openartifact.agents.resolve import ProviderInfo, freeze, pick_fallback, pick_provider
from openartifact.agents.schemas import LIMIT_KEYS, OVERRIDABLE, AgentConfig
from openartifact.app import _create_app
from openartifact.config import Settings
from tests.agent_support import HEADERS, SECURE, FakeLlm, fake_llm, make_agent, make_provider
from tests.helpers import graph_url as _url
from tests.helpers import node as _node
from tests.helpers import post as _post

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "openartifact" / "static" / "js"


def _provider(
    pid: str, *models: str, default: bool = False, default_model: str | None = None
) -> ProviderInfo:
    return ProviderInfo(
        id=pid,
        kind="openai_compatible",
        name=pid.upper(),
        base_url=f"https://{pid}.example/v1",
        secret_name="KEY_" + pid.upper(),
        allow_http=False,
        default_model=default_model,
        is_default=default,
        models=frozenset(models),
    )


PROVIDERS = {
    "p1": _provider("p1", "m1", "m2", "m3", default_model="m2"),
    "p2": _provider("p2", "x1", "x2", default=True, default_model="x1"),
    "p3": _provider("p3", "y1"),
}
#: The agent: main model p1/m1; a fallback of the same provider, m2.
AGENT = AgentConfig(
    user_prompt="Hi",
    provider_id="p1",
    model="m1",
    fallback_model="m2",
).model_dump()


def _candidates(
    agent: dict[str, Any] | None = None, node: dict[str, Any] | None = None
) -> list[tuple[str, str]]:
    frozen = freeze(
        {
            "id": "a1",
            "name": "Triage",
            "active": True,
            "version": 1,
            "config": {**AGENT, **(agent or {})},
        },
        {"agent_id": "a1", **(node or {})},
        PROVIDERS,
    )
    assert frozen["error"] is None, frozen["error"]
    return [(c["provider_id"], c["model"]) for c in frozen["settings"]["candidates"]]


def _fallback(
    agent: dict[str, Any] | None = None, node: dict[str, Any] | None = None
) -> tuple[str | None, str | None, list[str]]:
    config = {**AGENT, **(agent or {})}
    main = pick_provider(config, node, PROVIDERS)
    provider, model, problems = pick_fallback(config, node, PROVIDERS, main[:2])
    return (provider.id if provider else None, model, problems)


# ── the settings ─────────────────────────────────────────────────────


def test_an_agent_has_no_fallback_unless_it_sets_one_and_a_node_may_override_it() -> None:
    config = AgentConfig()
    assert config.fallback_provider_id is None and config.fallback_model is None
    assert {"fallback_provider_id", "fallback_model"} <= set(OVERRIDABLE)
    # switching "Model & Limits" off switches the fallback off with the main model
    assert {"fallback_provider_id", "fallback_model"} <= set(LIMIT_KEYS)
    blank = AgentConfig(fallback_provider_id="  ", fallback_model="")
    assert (blank.fallback_provider_id, blank.fallback_model) == (None, None)


def test_a_switched_off_model_and_limits_area_has_no_fallback() -> None:
    config = AgentConfig(model="m1", fallback_model="m2", limits_enabled=False)
    assert config.effective().fallback_model is None
    assert config.fallback_model == "m2"  # the draft keeps it


# ── resolving: the ordered candidate list ────────────────────────────


def test_an_agent_without_a_fallback_has_the_main_model_as_its_only_candidate() -> None:
    assert _candidates({"fallback_model": None}) == [("p1", "m1")]


def test_the_candidates_are_the_main_model_then_the_agents_fallback() -> None:
    assert _candidates() == [("p1", "m1"), ("p1", "m2")]


def test_a_fallback_of_another_provider_is_a_candidate_with_that_provider() -> None:
    agent = {"fallback_provider_id": "p2", "fallback_model": "x2"}
    assert _candidates(agent) == [("p1", "m1"), ("p2", "x2")]


def test_a_fallback_provider_alone_takes_the_default_model_of_that_provider() -> None:
    assert _candidates({"fallback_provider_id": "p2", "fallback_model": None}) == [
        ("p1", "m1"),
        ("p2", "x1"),
    ]


def test_a_node_override_replaces_the_fallback_of_the_agent_for_that_field_only() -> None:
    assert _candidates(node={"fallback_model": "m3"}) == [("p1", "m1"), ("p1", "m3")]
    # the node moves the fallback to another provider: the agent's fallback model was chosen for p1, so the default model of p2 applies
    assert _candidates(node={"fallback_provider_id": "p2"}) == [("p1", "m1"), ("p2", "x1")]


def test_a_node_may_give_a_fallback_to_an_agent_that_has_none() -> None:
    assert _candidates({"fallback_model": None}, {"fallback_model": "m3"}) == [
        ("p1", "m1"),
        ("p1", "m3"),
    ]


@pytest.mark.parametrize("key", ["fallback_provider_id", "fallback_model"])
def test_a_node_clears_the_fallback_of_its_agent_with_an_empty_text(key: str) -> None:
    assert _candidates(node={key: ""}) == [("p1", "m1")]
    assert _fallback(node={key: ""}) == (None, None, [])  # cleared on purpose: no problem


def test_a_node_that_does_not_set_the_fallback_inherits_it_and_null_is_not_set() -> None:
    assert _candidates(node={"fallback_model": None}) == [("p1", "m1"), ("p1", "m2")]


def test_the_fallback_follows_the_main_model_a_node_chooses() -> None:
    # the node moves the main model to p2: a fallback without a provider of its own is of the main provider, and the agent's m2 was
    # chosen for p1, so p2's default model is the fallback
    assert _candidates(node={"provider_id": "p2", "model": "x2"}) == [("p2", "x2"), ("p2", "x1")]


def test_the_main_model_stays_where_every_reader_expects_it() -> None:
    frozen = freeze(
        {"id": "a1", "name": "T", "active": True, "version": 1, "config": AGENT},
        {"agent_id": "a1"},
        PROVIDERS,
    )
    assert (frozen["model"], frozen["provider"]["id"]) == ("m1", "p1")
    assert (frozen["settings"]["provider_id"], frozen["settings"]["model"]) == ("p1", "m1")
    assert frozen["fallback_provider"]["id"] == "p1"
    plain = freeze(
        {
            "id": "a1",
            "name": "T",
            "active": True,
            "version": 1,
            "config": {**AGENT, "fallback_model": None},
        },
        {"agent_id": "a1"},
        PROVIDERS,
    )
    assert plain["fallback_provider"] is None and plain["settings"]["candidates"] == [
        {"provider_id": "p1", "model": "m1"}
    ]


@pytest.mark.parametrize(
    ("agent", "node", "problem"),
    [
        (
            {"fallback_model": "gone"},
            {},
            'Fallback model "gone" is not enabled for provider "P1"',
        ),
        (
            {"fallback_provider_id": "nope", "fallback_model": "m2"},
            {},
            "The provider of the fallback no longer exists",
        ),
        (
            {"fallback_provider_id": "p3", "fallback_model": None},
            {},
            'No fallback model is set and provider "P3" has no default model',
        ),
        (
            {"fallback_model": "m1"},
            {},
            "The fallback is the main model: choose another model or another provider",
        ),
        (
            {},
            {"model": "m2"},
            "The fallback is the main model: choose another model or another provider",
        ),
        (
            {},
            {"provider_id": "gone"},
            "A fallback is set but there is no usable main model to fall back from",
        ),
        (
            {"provider_id": "p3", "model": None},
            {},
            "A fallback is set but there is no usable main model to fall back from",
        ),
    ],
)
def test_a_fallback_that_cannot_be_used_is_said_and_never_dropped_silently(
    agent: dict[str, Any], node: dict[str, Any], problem: str
) -> None:
    provider, model, problems = _fallback(agent, node)
    assert (provider, model) == (None, None)
    assert problems == [problem]
    frozen = freeze(
        {"id": "a1", "name": "T", "active": True, "version": 1, "config": {**AGENT, **agent}},
        {"agent_id": "a1", **node},
        PROVIDERS,
    )
    assert problem in str(frozen["error"])  # the node fails with it, as with an unusable main model
    assert frozen["settings"]["candidates"] == []


# ── the refusals of the schema and the runtimes ──────────────────────


def test_a_fallback_that_names_the_main_model_is_refused_when_saving() -> None:
    cases: tuple[dict[str, Any], ...] = (
        {"model": "m1", "fallback_model": "m1"},
        {"provider_id": "p1", "model": "m1", "fallback_provider_id": "p1", "fallback_model": "m1"},
    )
    for same in cases:
        with pytest.raises(ValueError, match="The fallback model is the main model"):
            AgentConfig(**same)
    # the same model name at another provider is another model
    other = AgentConfig(
        provider_id="p1", model="m1", fallback_provider_id="p2", fallback_model="m1"
    )
    assert other.fallback_provider_id == "p2"


@pytest.mark.parametrize(
    "fields", [{"fallback_provider_id": "p2"}, {"fallback_model": "m2"}], ids=["provider", "model"]
)
@pytest.mark.parametrize("runtime", ["claude_code", "opencode"])
def test_an_external_runtime_has_no_fallback_and_says_so(
    runtime: Literal["claude_code", "opencode"], fields: dict[str, Any]
) -> None:
    key = next(iter(fields))
    label = runtimes.LABELS[runtime]
    with pytest.raises(
        ValueError,
        match=rf"{key} is a setting of the internal runtime and does not apply to {label}: leave it empty",
    ):
        AgentConfig(runtime=runtime, ext_provider="anthropic", **fields)


def test_a_node_that_moves_an_agent_with_a_fallback_to_an_external_runtime_is_refused_not_ignored() -> (
    None
):
    frozen = freeze(
        {"id": "a1", "name": "T", "active": True, "version": 1, "config": AGENT},
        {
            "agent_id": "a1",
            "runtime": "claude_code",
            "ext_provider": "anthropic",
            "ext_secret": "K",
        },
        PROVIDERS,
    )
    assert (
        "fallback_model is a setting of the internal runtime and does not apply to Claude Code"
        in str(frozen["error"])
    )


def test_the_editor_does_not_send_the_fallback_with_an_external_runtime() -> None:
    """The lists of the editor (``runtime-model.js``, ``model.js``) are the server's: a key that is missing there would be sent with an
    external runtime and refused, or left out of a version's view."""
    text = (STATIC / "agents" / "runtime-model.js").read_text(encoding="utf-8")
    keys = set(re.findall(r'"(\w+)"', re.search(r"INTERNAL_KEYS = \[(.*?)\]", text, re.S).group(1)))  # type: ignore[union-attr]
    assert keys == set(runtimes.INTERNAL_ONLY) - {"answer_format"}
    model = (STATIC / "agents" / "model.js").read_text(encoding="utf-8")
    limits = re.search(r"LIMIT_DEFAULTS = \{(.*?)\}", model, re.S)
    assert limits is not None
    defaults = set(re.findall(r"(\w+): null", limits.group(1)))
    assert defaults == set(LIMIT_KEYS)


# ── through the API ──────────────────────────────────────────────────


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    with TestClient(_create_app(migrated_settings.model_copy(update=SECURE))) as client:
        client.headers.update(HEADERS)
        yield client


@pytest.fixture
def llm() -> Iterator[FakeLlm]:
    with fake_llm() as server:
        yield server


def _enable_large(api: TestClient, provider: dict[str, Any]) -> None:
    large = next(m for m in provider["models"] if m["model_id"] == "large")
    done = api.patch(
        f"/api/providers/{provider['id']}/models/{large['id']}", json={"enabled": True}
    )
    assert done.status_code == 200, done.text


def _with(api: TestClient, agent: dict[str, Any], **changes: Any) -> Any:
    return api.put(f"/api/agents/{agent['id']}/draft", json={**agent["draft"], **changes})


def test_a_draft_with_a_fallback_is_saved_published_and_copied_into_the_version(
    api: TestClient, llm: FakeLlm
) -> None:
    provider = make_provider(api, llm)
    _enable_large(api, provider)
    agent = make_agent(api, publish=False, provider_id=provider["id"], model="small")
    saved = _with(api, agent, fallback_provider_id=provider["id"], fallback_model="large")
    assert saved.status_code == 200, saved.text
    assert saved.json()["draft"]["fallback_model"] == "large" and saved.json()["problems"] == []
    published = api.post(f"/api/agents/{agent['id']}/publish")
    assert published.status_code == 200, published.text
    config = published.json()["agent"]["published"]
    assert (config["fallback_provider_id"], config["fallback_model"]) == (provider["id"], "large")
    # the version keeps it; a later change of the draft does not touch it, and republishing copies it
    _with(api, agent, fallback_model=None)
    api.post(f"/api/agents/{agent['id']}/publish")
    old = api.get(f"/api/agents/{agent['id']}/versions/1").json()["config"]
    assert old["fallback_model"] == "large"
    again = api.post(f"/api/agents/{agent['id']}/versions/1/republish")
    assert again.status_code == 200, again.text
    assert again.json()["agent"]["published"]["fallback_model"] == "large"


def test_an_agent_without_a_fallback_is_published_as_before(api: TestClient, llm: FakeLlm) -> None:
    make_provider(api, llm)
    agent = make_agent(api)
    assert agent["published"]["fallback_provider_id"] is None
    assert agent["published"]["fallback_model"] is None and agent["problems"] == []


def test_the_main_model_as_the_fallback_is_refused_with_422_when_saving(api: TestClient) -> None:
    agent = make_agent(api, publish=False)
    refused = _with(api, agent, model="small", fallback_model="small")
    assert refused.status_code == 422
    assert "The fallback model is the main model" in refused.text


def test_a_fallback_for_an_external_runtime_is_refused_with_422_when_saving(
    api: TestClient,
) -> None:
    agent = make_agent(api, publish=False)
    refused = _with(
        api, agent, runtime="claude_code", ext_provider="anthropic", fallback_model="sonnet"
    )
    assert refused.status_code == 422
    assert (
        "fallback_model is a setting of the internal runtime and does not apply to Claude Code"
        in refused.text
    )


@pytest.mark.parametrize(
    ("fields", "problem"),
    [
        (
            {"fallback_provider_id": "gone", "fallback_model": "large"},
            "The provider of the fallback no longer exists",
        ),
        (
            {"fallback_model": "unknown"},
            'Fallback model "unknown" is not enabled for provider "Local"',
        ),
        # "large" exists at the provider but is not enabled: the same check as for the main model
        ({"fallback_model": "large"}, 'Fallback model "large" is not enabled for provider "Local"'),
    ],
)
def test_a_fallback_the_providers_cannot_serve_is_a_problem_of_the_draft_and_refuses_publishing(
    api: TestClient, llm: FakeLlm, fields: dict[str, Any], problem: str
) -> None:
    make_provider(api, llm)
    agent = make_agent(api, publish=False)
    saved = _with(api, agent, **fields)
    assert saved.status_code == 200  # a draft may be unfinished
    assert saved.json()["problems"] == [problem]
    refused = api.post(f"/api/agents/{agent['id']}/publish")
    assert refused.status_code == 422 and refused.json()["detail"] == problem


def test_a_fallback_without_a_usable_main_model_is_said_when_publishing(api: TestClient) -> None:
    agent = make_agent(api, publish=False)  # no provider exists: there is no main model
    saved = _with(api, agent, fallback_model="large")
    assert saved.json()["problems"] == [
        "A fallback is set but there is no usable main model to fall back from"
    ]
    assert api.post(f"/api/agents/{agent['id']}/publish").status_code == 422


def test_the_preview_of_a_node_shows_where_the_fallback_comes_from(
    api: TestClient, llm: FakeLlm
) -> None:
    provider = make_provider(api, llm)
    _enable_large(api, provider)
    agent = make_agent(api, provider_id=provider["id"], model="small", fallback_model="large")
    action = _post(api, "/api/actions", name="Act")
    node = _node(api, action, "agent", config={"agent_id": agent["id"]})
    body = {"source": "published", "node_id": node["id"]}

    def state() -> dict[str, Any]:
        preview = api.post(f"/api/agents/{agent['id']}/preview", json=body).json()
        found: dict[str, Any] = {s["key"]: s for s in preview["settings"]}["fallback_model"]
        return found

    assert state() == {
        "key": "fallback_model",
        "value": "large",
        "inherited": "large",
        "overridden": False,
    }
    url = f"{_url(action)}/nodes/{node['id']}"
    assert api.patch(url, json={"config": {"fallback_model": ""}}).status_code == 200
    assert state() == {
        "key": "fallback_model",
        "value": "",
        "inherited": "large",
        "overridden": True,
    }
    assert api.patch(url, json={"config": {"fallback_model": None}}).status_code == 200
    assert state()["overridden"] is False


def test_saving_a_node_warns_about_a_fallback_that_cannot_be_used(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    agent = make_agent(api, inputs=[], user_prompt="Hi")
    action = _post(api, "/api/actions", name="Act")
    node = _node(api, action, "agent", config={"agent_id": agent["id"]})
    url = f"{_url(action)}/nodes/{node['id']}"
    assert api.patch(url, json={"config": {}}).json()["warnings"] == []
    warned = api.patch(url, json={"config": {"fallback_model": "unknown"}}).json()["warnings"]
    assert warned == ['Fallback model "unknown" is not enabled for provider "Local"']
    cleared = api.patch(url, json={"config": {"fallback_model": ""}}).json()["warnings"]
    assert cleared == []


def test_a_provider_or_model_a_fallback_names_cannot_be_deleted(
    api: TestClient, llm: FakeLlm
) -> None:
    main = make_provider(api, llm)
    spare = make_provider(api, llm, name="Spare", is_default=False)
    _enable_large(api, spare)
    agent = make_agent(
        api,
        publish=False,
        provider_id=main["id"],
        model="small",
        fallback_provider_id=spare["id"],
        fallback_model="large",
    )
    assert agent["problems"] == []
    refused = api.delete(f"/api/providers/{spare['id']}")
    assert refused.status_code == 409
    assert 'the draft of agent "Triage"' in refused.json()["detail"]
    large = next(
        m
        for m in api.get(f"/api/providers/{spare['id']}").json()["models"]
        if m["model_id"] == "large"
    )
    assert api.delete(f"/api/providers/{spare['id']}/models/{large['id']}").status_code == 409


def test_a_run_whose_main_model_answers_never_asks_the_fallback(
    api: TestClient, llm: FakeLlm
) -> None:
    from tests.test_agent_node import _ask, _flow, _run

    provider = make_provider(api, llm)
    _enable_large(api, provider)
    agent = make_agent(api, provider_id=provider["id"], model="small", fallback_model="large")
    llm.hits.clear()
    step = _ask(_run(api, _flow(api, agent)))
    assert step["outcome"] == "pass"
    assert [c["json"]["model"] for c in llm.completions()] == ["small"]
    assert "fallback" not in step["data"]


def _two_providers(
    api: TestClient, main: FakeLlm, backup: FakeLlm, secret: str, gone: bool = False
) -> dict[str, Any]:
    """An agent whose main model is on one server and whose fallback is on another one, with a key of its own."""
    from tests.agent_support import put_secret

    first = make_provider(api, main)
    put_secret(api, secret, "sk-backup-key-1234567890")
    second = api.post(
        "/api/providers",
        json={
            "kind": "openai_compatible",
            "name": "Backup",
            "base_url": backup.url(),
            "secret_name": secret,
            "allow_http": True,
            "default_model": "large",
        },
    )
    assert second.status_code == 201, second.text
    agent = make_agent(
        api,
        provider_id=first["id"],
        model="small",
        fallback_provider_id=second.json()["id"],
        fallback_model="large",
        retries=0,
    )
    if gone:
        assert api.delete(f"/api/secrets/{secret}").status_code in (200, 204)
    return agent


def test_a_run_whose_main_model_is_out_of_credit_is_answered_by_the_fallback_of_another_provider(
    api: TestClient, llm: FakeLlm
) -> None:
    from tests.test_agent_node import _ask, _flow, _run

    with fake_llm() as backup:
        agent = _two_providers(api, llm, backup, "BACKUP_KEY")
        llm.hits.clear()
        llm.script = [(402, {"error": {"message": "Insufficient credits", "code": 402}})]
        step = _ask(_run(api, _flow(api, agent)))
        assert step["outcome"] == "pass"
        assert [c["json"]["model"] for c in llm.completions()] == ["small"]
        (answered,) = backup.completions()
        assert answered["json"]["model"] == "large"
        assert answered["headers"]["authorization"] == "Bearer sk-backup-key-1234567890"
        (skipped,) = step["data"]["fallback"]
        assert (skipped["provider"], skipped["model"], skipped["error_kind"]) == (
            "Local",
            "small",
            "refused",
        )
        assert "Insufficient credits" in skipped["reason"]
        assert (step["data"]["provider"], step["data"]["model"]) == ("Backup", "large")
        assert "sk-backup-key" not in str(step)  # no key is ever in a step


def test_a_fallback_whose_secret_is_missing_fails_the_node_before_any_request_is_made(
    api: TestClient, llm: FakeLlm
) -> None:
    from tests.test_agent_node import _ask, _flow, _run

    with fake_llm() as backup:
        agent = _two_providers(api, llm, backup, "BACKUP_KEY", gone=True)
        llm.hits.clear()
        step = _ask(_run(api, _flow(api, agent), status="failed"))
        assert step["error_kind"] == "credentials_missing"
        assert llm.completions() == [] and backup.completions() == []
