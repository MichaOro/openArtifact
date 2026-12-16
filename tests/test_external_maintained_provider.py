"""An external agent that uses a provider maintained in the application (ADR-184, increment 4): the settings and what is refused with which sentence,
what a run freezes, the token of the relay that opens at the start of the node and always ends with it, and what the job gets (the token, never the
provider's key). The runner is a stand-in (as in ``test_external_node.py``); ``test_external_relay_end_to_end.py`` runs the real relay and a real job script."""

from __future__ import annotations

import asyncio
import json
import shutil
import socket
import tempfile
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest

from openartifact.agents import runtimes
from openartifact.agents.external.adapter import RELAY_PORT, RELAY_SOCKET
from openartifact.agents.external.opencode import GATEWAY_KEY_VARIABLE
from openartifact.agents.resolve import ProviderInfo, freeze, pick_maintained
from openartifact.agents.schemas import AgentConfig
from openartifact.agents.service import publish_problems
from openartifact.credentials.store import SecretResolveError
from openartifact.engine import external_runner
from openartifact.engine.context import NodeIndex, RunContext, RunView
from openartifact.engine.executors import Limits, _agent
from openartifact.relay import tokens
from openartifact.runtime.protocol import JobOutcome, StreamOutput
from tests.test_external_service import StandIn, _ok

PROVIDER_KEY = "sk-litellm-PROVIDERKEYPROVIDERKEY0123456789"
GIT_TOKEN = "ghp_TOKENTOKENTOKEN0123456789"
MODEL = "ai-hub/deepseek-v4-flash-sovereign"
SECRETS = {
    "LITELLM_KEY": PROVIDER_KEY,
    "GITHUB_TOKEN": GIT_TOKEN,
    "OTHER_KEY": "sk-other-OTHEROTHEROTHER01234567",
}
PONG = "".join(
    json.dumps(event) + "\n"
    for event in (
        {"type": "step_start", "part": {}},
        {"type": "text", "part": {"text": "pong"}},
        {
            "type": "step_finish",
            "part": {"reason": "stop", "tokens": {"input": 3, "output": 1}, "cost": 0},
        },
    )
)
VERSION = 'OA-STEP {"step":"version","version":"1.19.6","ok":true}\n'
VIEW = RunView(RunContext({"vars": {"ticket": "Login is broken"}}), NodeIndex())
EXECUTION = "11111111-aaaa-bbbb-cccc-000000000001"


async def _resolve(names: Sequence[str]) -> dict[str, str]:
    missing = [n for n in names if n not in SECRETS]
    if missing:
        raise SecretResolveError(f"The secret {missing[0]} is not stored")
    return {n: SECRETS[n] for n in names}


def _provider(
    pid: str = "p1",
    *models: str,
    name: str = "LiteLLM",
    secret: str | None = "LITELLM_KEY",
    interfaces: dict[str, dict[str, str]] | None = None,
    default: bool = False,
    default_model: str | None = None,
    kind: str = "openai_compatible",
    base_url: str = "http://litellm:4000/v1",
    allow_http: bool = True,
) -> ProviderInfo:
    return ProviderInfo(
        id=pid,
        kind=kind,
        name=name,
        base_url=base_url,
        secret_name=secret,
        allow_http=allow_http,
        default_model=default_model,
        is_default=default,
        models=frozenset(models or (MODEL,)),
        interfaces=interfaces or {},
    )


PROVIDERS = {
    "p1": _provider("p1", MODEL, "ai-hub/other", default_model=MODEL),
    "p2": _provider("p2", "gpt-x", name="Second", secret="OTHER_KEY", default=True),
    "p3": _provider("p3", "claude-x", name="Anthropic-ish"),
}
MAINTAINED: dict[str, Any] = {
    "runtime": "opencode",
    "provider_id": "p1",
    "model": MODEL,
    "user_prompt": "Fix: ${input.ticket}",
    "inputs": [{"name": "ticket", "required": True}],
    "push": False,
}


def _agent_of(config: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": "a1",
        "name": "Coder",
        "active": True,
        "version": 4,
        "config": AgentConfig(**config).model_dump(),
    }


def _frozen(
    agent: dict[str, Any] | None = None,
    node: dict[str, Any] | None = None,
    providers: dict[str, ProviderInfo] | None = None,
) -> dict[str, Any]:
    return freeze(
        _agent_of({**MAINTAINED, **(agent or {})}),
        {"agent_id": "a1", "inputs": "ticket = ${var.ticket}", **(node or {})},
        providers if providers is not None else PROVIDERS,
    )


# ── the settings: what is valid, what is refused, and with which sentence ──────────────


def test_a_maintained_provider_and_its_model_are_valid_settings_of_opencode() -> None:
    config = AgentConfig(**MAINTAINED)
    assert (config.runtime, config.provider_id, config.model) == ("opencode", "p1", MODEL)
    assert (config.ext_provider, config.ext_secret, config.ext_gateway) == (None, None, None)
    assert (
        runtimes.runtime_problems(config.model_dump(), complete=True) == []
    )  # no secret to name, no provider to choose


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("ext_provider", "openai-compatible"),
        ("ext_secret", "LITELLM_KEY"),
        ("ext_gateway", "http://litellm:4000/v1"),
    ],
)
def test_a_maintained_provider_and_the_settings_of_an_own_connection_exclude_each_other(
    key: str, value: str
) -> None:
    with pytest.raises(
        ValueError,
        match=f"{key} is a setting of an own connection and cannot be set together with a maintained provider \\(provider_id\\)",
    ):
        AgentConfig(**{**MAINTAINED, key: value})


def test_an_own_connection_refuses_a_provider_id_the_other_way_round_with_the_same_sentence() -> (
    None
):
    own: dict[str, Any] = {
        "runtime": "opencode",
        "ext_provider": "openai-compatible",
        "ext_secret": "LITELLM_KEY",
        "ext_gateway": "http://litellm:4000/v1",
        "model": MODEL,
        "push": False,
    }
    assert AgentConfig(**own).provider_id is None  # the own connection as before
    problems = runtimes.runtime_problems({**own, "provider_id": "p1"})
    assert [p.split(" is a setting")[0] for p in problems] == [
        "ext_provider",
        "ext_secret",
        "ext_gateway",
    ]


def test_claude_code_may_use_a_maintained_provider_and_its_model_and_the_two_ways_exclude_each_other() -> (
    None
):
    """ADR-184, increment 5: the refusal of Claude Code ("it comes later") is lifted. The settings need no record, so the interface is checked where the provider is
    known (``test_a_provider_without_the_anthropic_interface_is_refused_for_claude_code_naming_it_and_what_to_add``)."""
    settings: dict[str, Any] = {
        "runtime": "claude_code",
        "provider_id": "p3",
        "model": "claude-x",
        "push": False,
    }
    config = AgentConfig(**settings)
    assert (config.runtime, config.provider_id, config.model) == ("claude_code", "p3", "claude-x")
    assert (config.ext_provider, config.ext_secret, config.ext_gateway) == (None, None, None)
    assert runtimes.runtime_problems(config.model_dump(), complete=True) == []
    for key, value in (
        ("ext_provider", "anthropic-bearer"),
        ("ext_secret", "LITELLM_KEY"),
        ("ext_gateway", "http://litellm:4000"),
    ):
        with pytest.raises(
            ValueError,
            match=f"{key} is a setting of an own connection and cannot be set together with a maintained provider \\(provider_id\\)",
        ):
            AgentConfig(**{**settings, key: value})
    # the model is the provider's own name, as OpenCode's is: slashes, and what a gateway's list has
    assert AgentConfig(**{**settings, "model": "vertex_ai/claude-sonnet-4-5@20250929"}).model
    with pytest.raises(ValueError, match="The model of the provider is a name such as"):
        AgentConfig(**{**settings, "model": "not a model"})


def test_a_runtime_that_has_no_adapter_for_the_relay_yet_is_refused_in_plain_words(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The guard stays for a runtime a later increment adds to the table of interfaces before its adapter exists: it is not one of ``MAINTAINED_RUNTIMES``."""
    assert runtimes.MAINTAINED_RUNTIMES == (runtimes.CLAUDE_CODE, runtimes.OPENCODE)
    monkeypatch.setattr(runtimes, "MAINTAINED_RUNTIMES", (runtimes.OPENCODE,))
    with pytest.raises(
        ValueError,
        match="Claude Code cannot use a provider that is maintained in OpenArtifact yet, it comes later: leave provider_id empty",
    ):
        AgentConfig(runtime="claude_code", provider_id="p1", model="sonnet")


def test_the_fallback_settings_stay_internal_with_a_maintained_provider() -> None:
    with pytest.raises(
        ValueError, match="fallback_provider_id is a setting of the internal runtime"
    ):
        AgentConfig(**{**MAINTAINED, "fallback_provider_id": "p2"})
    assert (
        "provider_id" not in runtimes.INTERNAL_ONLY
    )  # it is the one setting both kinds of runtime have


def test_the_model_of_a_maintained_provider_is_its_own_name_with_slashes_and_no_space() -> None:
    assert AgentConfig(**{**MAINTAINED, "model": "a/b/c:1.5@x+y"}).model == "a/b/c:1.5@x+y"
    with pytest.raises(
        ValueError, match="The model of the provider is a name such as ai-hub/model-name"
    ):
        AgentConfig(**{**MAINTAINED, "model": "not a model"})


def test_a_node_may_override_the_provider_and_the_model_of_an_external_agent() -> None:
    own = {
        "runtime": "opencode",
        "ext_provider": "openai-compatible",
        "ext_secret": "LITELLM_KEY",
        "ext_gateway": "http://litellm:4000/v1",
        "model": MODEL,
        "user_prompt": "x",
        "push": False,
    }
    frozen = freeze(
        _agent_of(own),
        {
            "agent_id": "a1",
            "provider_id": "p1",
            "ext_provider": "",
            "ext_secret": "",
            "ext_gateway": "",
        },
        PROVIDERS,
    )
    # the node switches from the own connection to a maintained provider by setting the one and emptying the others
    assert frozen["error"] is None, frozen["error"]
    assert frozen["provider"]["id"] == "p1" and frozen["interface"] == "openai_chat"
    # without emptying them the two kinds of setting meet in the node and it is refused, never ignored
    mixed = freeze(_agent_of(own), {"agent_id": "a1", "provider_id": "p1"}, PROVIDERS)
    assert "ext_provider is a setting of an own connection and cannot be set together" in str(
        mixed["error"]
    )


# ── the interface table ──────────────────────────────────────────────


def test_each_runtime_names_the_one_interface_it_speaks() -> None:
    assert runtimes.INTERFACE_OF == {
        "internal": "openai_chat",
        "opencode": "openai_chat",
        "claude_code": "anthropic_messages",
    }
    catalog = {kind["key"]: kind for kind in runtimes.catalog()["runtimes"]}
    assert [(k, v["interface"], v["maintained"]) for k, v in catalog.items()] == [
        ("internal", "openai_chat", False),
        ("claude_code", "anthropic_messages", True),
        ("opencode", "openai_chat", True),
    ]


def test_a_provider_that_does_not_offer_the_interface_of_the_runtime_is_refused_in_plain_words() -> (
    None
):
    offered = {"openai_chat": {"base_url": "http://litellm:4000/v1", "key_header": "bearer"}}
    assert runtimes.interface_problem("opencode", "LiteLLM", offered) is None
    assert runtimes.interface_problem("claude_code", "LiteLLM", offered) == (
        'Claude Code speaks the Anthropic Messages interface, which the provider "LiteLLM" does not offer: '
        "add it to the provider, or choose another provider"
    )
    both = {
        **offered,
        "anthropic_messages": {"base_url": "http://litellm:4000", "key_header": "x-api-key"},
    }
    assert runtimes.interface_problem("claude_code", "LiteLLM", both) is None


def test_a_provider_without_the_anthropic_interface_is_refused_for_claude_code_naming_it_and_what_to_add() -> (
    None
):
    """A provider that offers the OpenAI chat interface only (a provider as it was before the column) does not fit Claude Code. The same table refuses it when the
    agent is frozen for a run, when it is published and when a node's hints are read."""
    claude = {"runtime": "claude_code", "model": "claude-x", "provider_id": "p3"}
    refused = _frozen(claude)
    sentence = (
        'Claude Code speaks the Anthropic Messages interface, which the provider "Anthropic-ish" does not offer: '
        "add it to the provider, or choose another provider"
    )
    assert refused["error"] == sentence
    assert publish_problems(AgentConfig(**{**MAINTAINED, **claude, "push": False}), PROVIDERS) == [
        sentence
    ]
    with_it = dict(PROVIDERS)
    with_it["p3"] = _provider(
        "p3",
        "claude-x",
        name="Anthropic-ish",
        interfaces={
            "anthropic_messages": {"base_url": "http://litellm:4000", "key_header": "x-api-key"}
        },
    )
    found = _frozen(claude, providers=with_it)
    assert found["error"] is None, found["error"]
    assert found["interface"] == "anthropic_messages" and found["runtime"] == "claude_code"
    assert found["provider"]["interfaces"]["anthropic_messages"]["key_header"] == "x-api-key"
    assert publish_problems(AgentConfig(**{**MAINTAINED, **claude, "push": False}), with_it) == []


def test_one_provider_record_with_both_interfaces_serves_opencode_and_claude_code_each_by_its_own() -> (
    None
):
    anthropic = {
        "anthropic_messages": {"base_url": "http://litellm:4000", "key_header": "x-api-key"}
    }
    providers = {"p1": _provider("p1", MODEL, interfaces=anthropic)}
    opencode = _frozen({}, providers=providers)
    claude = _frozen({"runtime": "claude_code"}, providers=providers)
    assert (opencode["error"], claude["error"]) == (None, None)
    assert (opencode["interface"], claude["interface"]) == ("openai_chat", "anthropic_messages")
    assert (
        opencode["provider"] == claude["provider"]
    )  # one record: the address of each interface, the one key
    assert opencode["provider"]["secret_name"] == "LITELLM_KEY"


# ── freeze ───────────────────────────────────────────────────────────


def test_freeze_resolves_the_provider_with_its_interfaces_and_the_model_and_names_the_secret_never_the_key() -> (
    None
):
    frozen = _frozen()
    assert frozen["error"] is None, frozen["error"]
    assert frozen["runtime"] == "opencode" and frozen["interface"] == "openai_chat"
    provider = frozen["provider"]
    assert (provider["id"], provider["name"], provider["kind"], provider["allow_http"]) == (
        "p1",
        "LiteLLM",
        "openai_compatible",
        True,
    )
    assert provider["secret_name"] == "LITELLM_KEY"  # the NAME of the secret
    assert provider["interfaces"] == {
        "openai_chat": {"base_url": "http://litellm:4000/v1", "key_header": "bearer"}
    }
    assert frozen["model"] == MODEL and frozen["settings"]["model"] == MODEL
    assert frozen["settings"]["provider_id"] == "p1"
    assert PROVIDER_KEY not in json.dumps(frozen)


def test_freeze_takes_the_provider_and_the_model_of_the_node_over_those_of_the_agent() -> None:
    frozen = _frozen(node={"provider_id": "p2", "model": "gpt-x"})
    assert frozen["error"] is None, frozen["error"]
    assert (frozen["provider"]["id"], frozen["provider"]["secret_name"], frozen["model"]) == (
        "p2",
        "OTHER_KEY",
        "gpt-x",
    )
    # a node that names another provider only takes that provider's default model, not the agent's model of the first provider
    other = _frozen(node={"provider_id": "p1"}, agent={"provider_id": "p1"})
    assert other["provider"]["id"] == "p1"
    switched = _frozen(node={"provider_id": "p3"})
    assert switched["error"] == 'No model is set and provider "Anthropic-ish" has no default model'


def test_freeze_refuses_an_agent_with_no_provider_and_never_takes_the_default_provider() -> None:
    assert any(
        p.is_default for p in PROVIDERS.values()
    )  # there is a default provider, and an internal agent would use it
    frozen = _frozen(agent={"provider_id": None, "model": None})
    assert str(frozen["error"]).split("; ")[0] == "Choose the provider of the model"
    assert (
        frozen["provider"] is None and frozen["interface"] is None
    )  # (not the default provider "Second")


def test_freeze_refuses_a_provider_that_is_gone_and_a_model_that_is_not_enabled_for_it() -> None:
    assert _frozen(providers={})["error"] == "The provider of the agent no longer exists"
    off = _frozen(agent={"model": "ai-hub/unlisted"})
    assert off["error"] == 'Model "ai-hub/unlisted" is not enabled for provider "LiteLLM"'


def test_an_own_connection_is_frozen_with_no_provider_and_no_interface_as_before() -> None:
    frozen = freeze(
        _agent_of(
            {
                "runtime": "opencode",
                "ext_provider": "openai-compatible",
                "ext_secret": "LITELLM_KEY",
                "ext_gateway": "http://litellm:4000/v1",
                "model": MODEL,
                "user_prompt": "x",
                "push": False,
            }
        ),
        {"agent_id": "a1"},
        PROVIDERS,
    )
    assert frozen["error"] is None
    assert frozen["provider"] is None and frozen["interface"] is None and frozen["model"] == MODEL


def test_publishing_checks_the_provider_its_interface_and_the_model_not_only_the_settings() -> None:
    config = AgentConfig(**MAINTAINED)
    assert publish_problems(config, PROVIDERS) == []
    assert publish_problems(config, {}) == ["The provider of the agent no longer exists"]
    off = AgentConfig(**{**MAINTAINED, "model": "ai-hub/unlisted"})
    assert publish_problems(off, PROVIDERS) == [
        'Model "ai-hub/unlisted" is not enabled for provider "LiteLLM"'
    ]
    nothing = AgentConfig(runtime="opencode", user_prompt="x", push=False)
    assert "Choose the provider of the model" in publish_problems(nothing, PROVIDERS)


def test_the_model_may_be_left_to_the_default_model_of_the_provider() -> None:
    provider, model, problems = pick_maintained(
        {**AgentConfig(**{**MAINTAINED, "model": None}).model_dump()}, None, PROVIDERS, "opencode"
    )
    assert (provider.id if provider else None, model, problems) == ("p1", MODEL, [])


# ── the node: the token opens at the start and always ends with the node ──────────────


@pytest.fixture
def relay_socket() -> Iterator[str]:
    """A socket file of the relay at a short path (a Unix socket path has at most 107 bytes): what the application makes when it starts."""
    directory = Path(tempfile.mkdtemp(prefix="oa-mp-", dir="/tmp"))
    path = directory / "relay.sock"
    with socket.socket(socket.AF_UNIX) as made:
        made.bind(str(path))
        yield str(path)
    shutil.rmtree(directory, ignore_errors=True)


class Spy:
    """What the node asked of the relay's owner: every ``open`` with its arguments, every ``close`` with the token it ended."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.opened: list[dict[str, Any]] = []
        self.closed: list[str] = []
        self.tokens: list[str] = []
        real_open, real_close = tokens.open, tokens.close

        def open_(**arguments: Any) -> str:
            token = real_open(**arguments)
            self.opened.append(arguments)
            self.tokens.append(token)
            return token

        def close_(token: str) -> Any:
            self.closed.append(token)
            return real_close(token)

        monkeypatch.setattr(tokens, "open", open_)
        monkeypatch.setattr(tokens, "close", close_)


@pytest.fixture
def spy(monkeypatch: pytest.MonkeyPatch) -> Iterator[Spy]:
    found = Spy(monkeypatch)
    yield found
    tokens.registry.close_all()  # a test that leaves a token must not leave it to the next


def _node(settings: dict[str, Any] | None = None, **node: Any) -> dict[str, Any]:
    node_config = {"agent_id": "a1", "inputs": "ticket = ${var.ticket}", **node}
    agent = _agent_of({**MAINTAINED, **(settings or {})})
    return {
        "id": "n1node-0000-0000",
        "name": "Code",
        "kind": "agent",
        "config": node_config,
        "agent": freeze(agent, node_config, PROVIDERS),
    }


def _limits(runtime: Any, socket_path: str = "", **extra: Any) -> Limits:
    return Limits(
        runtime=runtime,
        secrets=_resolve,
        external_agents_network_allowed=True,
        relay_socket=socket_path,
        **extra,
    )


def _view() -> RunView:
    return RunView(VIEW.context, VIEW.index, execution_id=EXECUTION)


async def test_the_token_is_opened_with_the_frozen_provider_the_key_the_model_and_the_job_time_limit_plus_the_grace(
    relay_socket: str, spy: Spy
) -> None:
    runtime = StandIn(_ok(VERSION + PONG))
    node = _node({"timeout_seconds": 300})
    result = await _agent(
        node, _limits(runtime, relay_socket, relay_deadline_grace_seconds=45), _view()
    )
    assert (result.outcome, result.output) == ("pass", "pong"), result.reason
    [opened] = spy.opened
    assert opened == {
        "execution_id": EXECUTION,
        "node_id": "n1node-0000-0000",
        "provider_id": "p1",
        "provider_name": "LiteLLM",
        "provider_kind": "openai_compatible",
        "interface": "openai_chat",
        "upstream_base": "http://litellm:4000/v1",
        "key_header": "bearer",
        "key": PROVIDER_KEY,  # read once, with the secrets of the node, and kept by the relay
        "model": MODEL,
        "lifetime_seconds": 300 + 45,
        "allow_http": True,
        "allow_private": True,  # what an internal agent has for the same provider
    }
    assert spy.closed == spy.tokens and len(tokens.registry) == 0


async def test_the_default_lifetime_is_the_default_time_limit_of_a_run_plus_the_default_grace(
    relay_socket: str, spy: Spy
) -> None:
    runtime = StandIn(_ok(VERSION + PONG))
    await _agent(_node(), _limits(runtime, relay_socket), _view())
    assert spy.opened[0]["lifetime_seconds"] == runtimes.DEFAULT_TIMEOUT_SECONDS + 120


async def test_the_token_lives_while_the_job_runs_and_is_the_runs_model_key_in_the_environment_of_the_job(
    relay_socket: str, spy: Spy
) -> None:
    seen: dict[str, Any] = {}

    class Watching(StandIn):
        async def run(self, job: Any) -> JobOutcome:
            seen["alive"] = len(tokens.registry)
            seen["record"] = tokens.registry.lookup(job.env["AGENT_MODEL_KEY"])
            return await super().run(job)

    runtime = Watching(_ok(VERSION + PONG))
    await _agent(_node(), _limits(runtime, relay_socket), _view())
    assert seen["alive"] == 1 and seen["record"] is not None
    assert (seen["record"].provider_name, seen["record"].model) == ("LiteLLM", MODEL)
    assert len(tokens.registry) == 0  # and gone with the node


async def test_the_openai_provider_of_openrouter_is_the_fixed_address_and_never_a_private_one(
    relay_socket: str, spy: Spy
) -> None:
    providers = dict(PROVIDERS)
    providers["p1"] = _provider(
        "p1",
        MODEL,
        kind="openrouter",
        name="OpenRouter",
        base_url="https://openrouter.ai/api/v1",
        allow_http=False,
    )
    agent = _agent_of(MAINTAINED)
    node = {
        "id": "n1",
        "name": "Code",
        "kind": "agent",
        "config": {"agent_id": "a1", "inputs": "ticket = ${var.ticket}"},
        "agent": freeze(agent, {"agent_id": "a1"}, providers),
    }
    await _agent(node, _limits(StandIn(_ok(VERSION + PONG)), relay_socket), _view())
    assert spy.opened[0]["allow_private"] is False and spy.opened[0]["allow_http"] is False
    assert spy.opened[0]["upstream_base"] == "https://openrouter.ai/api/v1"


@pytest.mark.parametrize(
    "how", ["pass", "cli_error", "no_verdict", "exception", "cancelled", "relay_unreachable"]
)
async def test_the_token_always_ends_with_the_node_whatever_happens_to_the_job(
    relay_socket: str, spy: Spy, how: str
) -> None:
    started = asyncio.Event()

    class Ending(StandIn):
        async def run(self, job: Any) -> JobOutcome:
            self.jobs.append(job)
            if how == "exception":
                raise RuntimeError("the runner broke")
            if how == "cancelled":
                started.set()
                await asyncio.Event().wait()  # until the node is cancelled
            if how == "cli_error":
                failing = PONG.replace('"reason": "stop"', '"reason": "error"')
                return _ok(VERSION + failing)
            if how == "no_verdict":
                return _ok(VERSION)
            if how == "relay_unreachable":
                return JobOutcome(
                    exit_code=17,
                    stdout=StreamOutput(
                        head='OA-STEP {"step":"relay","ok":false,"error":"The relay is not reachable: there is no socket at /relay/relay.sock"}\n',
                        tail="",
                    ),
                    stderr=StreamOutput(),
                )
            return _ok(VERSION + PONG)

    runtime = Ending()
    work = asyncio.create_task(_agent(_node(), _limits(runtime, relay_socket), _view()))
    if how == "cancelled":
        await asyncio.wait_for(started.wait(), 10)
        assert len(tokens.registry) == 1  # it is alive while the job runs
        work.cancel()
        with pytest.raises(asyncio.CancelledError):
            await work
    else:
        result = await work
        expected = {
            "pass": "pass",
            "cli_error": "fail",
            "no_verdict": "fail",
            "exception": "fail",
            "relay_unreachable": "fail",
        }[how]
        assert result.outcome == expected, result.reason
        if how == "relay_unreachable":
            assert result.error_kind == "unavailable"
            assert result.reason is not None and result.reason.startswith(
                "The relay step failed: The relay is not reachable"
            )
    assert (
        len(spy.opened) == 1 and spy.closed == spy.tokens
    )  # opened once, closed once, the same token
    assert len(tokens.registry) == 0


async def test_a_token_the_relay_cannot_open_ends_the_node_with_the_reason_and_leaves_nothing_open(
    relay_socket: str, spy: Spy
) -> None:
    providers = dict(PROVIDERS)
    providers["p1"] = _provider(
        "p1", MODEL, allow_http=False
    )  # an unencrypted address the provider does not allow
    node = {
        "id": "n1",
        "name": "Code",
        "kind": "agent",
        "config": {"agent_id": "a1", "inputs": "ticket = ${var.ticket}"},
        "agent": freeze(_agent_of(MAINTAINED), {"agent_id": "a1"}, providers),
    }
    runtime = StandIn()
    result = await _agent(node, _limits(runtime, relay_socket), _view())
    assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
    assert result.reason is not None and result.reason.startswith(
        "The relay refused the provider: "
    )
    assert "unencrypted" in result.reason and runtime.jobs == [] and len(tokens.registry) == 0


# ── the relay off ────────────────────────────────────────────────────


async def test_with_the_relay_off_a_run_with_a_maintained_provider_is_refused_before_anything_starts(
    spy: Spy,
) -> None:
    runtime = StandIn()
    result = await _agent(_node(), _limits(runtime, ""), _view())
    assert (result.outcome, result.error_kind) == ("fail", "unavailable")
    assert result.reason == external_runner.RELAY_OFF
    assert "OPENARTIFACT_RELAY_SOCKET" in (result.reason or "") and "restart" in (
        result.reason or ""
    )
    assert runtime.jobs == [] and spy.opened == [] and len(tokens.registry) == 0


async def test_a_relay_whose_socket_was_never_made_says_so_and_names_the_setting_and_the_path(
    tmp_path: Path, spy: Spy
) -> None:
    runtime = StandIn()
    missing = str(tmp_path / "relay.sock")
    result = await _agent(_node(), _limits(runtime, missing), _view())
    assert (result.outcome, result.error_kind) == ("fail", "unavailable")
    assert (
        result.reason is not None
        and missing in result.reason
        and "OPENARTIFACT_RELAY_SOCKET" in result.reason
    )
    assert runtime.jobs == [] and spy.opened == []
    plain = tmp_path / "plain"
    plain.write_text("not a socket")  # a file that is no socket is no relay
    result = await _agent(_node(), _limits(runtime, str(plain)), _view())
    assert result.reason is not None and str(plain) in result.reason and runtime.jobs == []


async def test_an_own_connection_needs_no_relay_and_opens_no_token(spy: Spy) -> None:
    own = _node(
        {
            "provider_id": None,
            "ext_provider": "openai-compatible",
            "ext_secret": "LITELLM_KEY",
            "ext_gateway": "http://litellm:4000/v1",
        }
    )
    runtime = StandIn(_ok(VERSION + PONG))
    result = await _agent(
        own, _limits(runtime, ""), _view()
    )  # the relay is off, and it does not matter
    assert result.outcome == "pass", result.reason
    assert spy.opened == [] and "relay" not in json.loads(runtime.jobs[0].context_json or "{}")
    assert dict(runtime.jobs[0].env) == {
        "AGENT_MODEL_KEY": PROVIDER_KEY
    }  # today's run to the letter
    assert "relay" not in (result.detail or {}) and "relay" not in (
        result.data or {}
    )  # it used no relay: no counters, not zeros


async def test_a_free_model_of_opencode_needs_no_relay_and_no_provider(spy: Spy) -> None:
    free = _node(
        {
            "provider_id": None,
            "ext_provider": "opencode",
            "model": "opencode/deepseek-v4.1-flash-free",
        }
    )
    runtime = StandIn(_ok(VERSION + PONG))
    result = await _agent(free, _limits(runtime, ""), _view())
    assert result.outcome == "pass", result.reason
    assert spy.opened == [] and dict(runtime.jobs[0].env) == {}
    assert "relay" not in (result.detail or {}) and "relay" not in (result.data or {})


# ── what the step shows of the relay (ADR-184, 5.3 and 9, row 7) ─────────────────────────────

#: What a run that asked nothing of the relay shows, and the four numbers of the one that did (``RelayCounters.as_detail``).
NO_REQUESTS = {"requests": 0, "refused": 0, "bytes_in": 0, "bytes_out": 0}
USED = {"requests": 2, "refused": 1, "bytes_in": 1234, "bytes_out": 5678}


def _asked_the_relay(token: str) -> None:
    """What the CLI in the job does through the real owner of the tokens: two requests let in (the second one is still on its way when the job ends), a body each,
    an answer, and one request that was refused (a model name that is not the run's)."""
    owner = tokens.registry
    record = owner.lookup(token)
    assert record is not None
    limits = {"per_token_in_flight": 4, "total_in_flight": 16, "per_minute": 120, "per_run": 5000}
    assert owner.admit(record, **limits) is None
    owner.count_in(record, 1000)
    owner.count_out(record, 5000)
    owner.finish(record)
    assert owner.admit(record, **limits) is None
    owner.count_in(record, 234)
    owner.count_out(record, 678)
    assert owner.refuse(record, limit=20) is False


@pytest.mark.parametrize(
    ("how", "outcome", "kind"),
    [
        ("pass", "pass", ""),
        ("cli_error", "fail", "script_failed"),
        ("no_verdict", "fail", "script_failed"),
        ("timeout", "fail", "timeout"),
        ("relay_unreachable", "fail", "unavailable"),
    ],
)
async def test_the_step_shows_what_the_run_used_of_the_relay_whichever_way_the_job_ended(
    relay_socket: str, spy: Spy, how: str, outcome: str, kind: str
) -> None:
    """The counters are read when the token closes, which is when the node ends: a pass, a failure of the CLI, a timeout and a relay that could not be reached all show
    what the run used before they ended. A stop of the run has no step to show them in: the engine writes none for a node it cancelled
    (``test_the_token_always_ends_with_the_node_whatever_happens_to_the_job`` proves the token ends then); and a runner that raises ends the node in the engine's
    own sentence, as before (``tests/test_external_branch_holder.py``)."""

    class Asking(StandIn):
        async def run(self, job: Any) -> JobOutcome:
            self.jobs.append(job)
            _asked_the_relay(job.env["AGENT_MODEL_KEY"])
            if how == "timeout":
                return JobOutcome(exit_code=124, timed_out=True)
            if how == "relay_unreachable":
                return JobOutcome(
                    exit_code=17,
                    stdout=StreamOutput(
                        head='OA-STEP {"step":"relay","ok":false,"error":"The relay is not reachable: there is no socket at /relay/relay.sock"}\n',
                        tail="",
                    ),
                    stderr=StreamOutput(),
                )
            if how == "cli_error":
                return _ok(VERSION + PONG.replace('"reason": "stop"', '"reason": "error"'))
            if how == "no_verdict":
                return _ok(VERSION)
            return _ok(VERSION + PONG)

    result = await _agent(_node(), _limits(Asking(), relay_socket), _view())
    assert (result.outcome, result.error_kind) == (outcome, kind), result.reason
    assert (result.detail or {})["relay"] == USED
    assert (result.detail or {})["provider"]["interface"] == "openai_chat"  # beside the provider
    assert "relay" not in (result.data or {})
    # numbers and nothing else: no token, no key, no model name in them
    shown = json.dumps([result.data, result.detail, result.reason, result.output])
    assert spy.tokens[0] not in shown and PROVIDER_KEY not in shown
    assert all(isinstance(value, int) for value in result.detail["relay"].values())  # type: ignore[index]
    assert len(tokens.registry) == 0  # the token is gone, so nothing counts after the step


async def test_a_run_that_did_not_get_as_far_as_a_token_shows_no_counters_and_no_zeros(
    relay_socket: str, spy: Spy
) -> None:
    runtime = StandIn()
    relay_off = await _agent(_node(), _limits(runtime, ""), _view())
    assert relay_off.outcome == "fail" and "relay" not in (relay_off.detail or {})
    providers = dict(PROVIDERS)
    providers["p1"] = _provider("p1", MODEL, base_url="http://litellm:4000/v1", allow_http=False)
    config = {"agent_id": "a1", "inputs": "ticket = ${var.ticket}"}
    unusable = {
        "id": "n1",
        "name": "Code",
        "kind": "agent",
        "config": config,
        "agent": freeze(_agent_of(MAINTAINED), config, providers),
    }
    refused = await _agent(unusable, _limits(runtime, relay_socket), _view())
    assert refused.outcome == "fail" and "relay" not in (refused.detail or {})
    assert refused.reason is not None and refused.reason.startswith(
        "The relay refused the provider"
    )
    assert runtime.jobs == [] and spy.opened == []


# ── what the job gets ────────────────────────────────────────────────


async def test_the_job_gets_the_token_and_never_the_key_in_its_order_its_environment_or_its_program(
    relay_socket: str, spy: Spy
) -> None:
    echoed = PONG.replace(
        '"pong"', f'"pong {PROVIDER_KEY}"'
    )  # even a CLI that repeats the key is masked
    runtime = StandIn(_ok(VERSION + echoed))
    result = await _agent(_node(), _limits(runtime, relay_socket), _view())
    assert result.outcome == "pass", result.reason
    [job] = runtime.jobs
    token = spy.tokens[0]
    assert token.startswith("oar_") and PROVIDER_KEY not in token
    # the environment of the job is the token, as the model key of the run, and nothing else
    assert dict(job.env) == {"AGENT_MODEL_KEY": token}
    order = json.loads(job.context_json or "{}")
    assert order["cli"]["key_env"] == GATEWAY_KEY_VARIABLE
    assert order["relay"] == {"port": RELAY_PORT, "socket": RELAY_SOCKET}
    assert job.policy.relay is True
    # the key is nowhere in what the job is made of or told; the token is only where the key of a run goes
    everything = "\n".join([job.context_json or "", job.code, json.dumps(dict(job.env))])
    assert PROVIDER_KEY not in everything
    assert token not in (job.context_json or "") and token not in job.code
    # and nowhere in what comes back
    shown = json.dumps([result.output, result.data, result.detail, result.reason])
    assert PROVIDER_KEY not in shown and token not in shown and "***" in (result.output or "")


async def test_the_step_names_the_provider_and_the_interface_and_never_a_key_or_a_token(
    relay_socket: str, spy: Spy
) -> None:
    runtime = StandIn(_ok(VERSION + PONG))
    result = await _agent(_node(), _limits(runtime, relay_socket), _view())
    assert (result.data or {})["provider"] == {
        "id": "p1",
        "name": "LiteLLM",
        "interface": "openai_chat",
    }
    assert (result.detail or {})["provider"] == {
        "id": "p1",
        "name": "LiteLLM",
        "interface": "openai_chat",
    }
    assert (result.data or {})["model"] == MODEL
    assert "relay" not in (
        result.data or {}
    )  # the counters are the step's detail (ADR-184, 5.3), not its data
    assert (result.detail or {})["relay"] == NO_REQUESTS  # the stand-in job made no request
    shown = json.dumps([result.data, result.detail])
    assert PROVIDER_KEY not in shown and spy.tokens[0] not in shown and "LITELLM_KEY" not in shown


async def test_the_step_of_an_own_connection_has_no_provider_in_its_data_as_before(
    spy: Spy,
) -> None:
    own = _node(
        {
            "provider_id": None,
            "ext_provider": "openai-compatible",
            "ext_secret": "LITELLM_KEY",
            "ext_gateway": "http://litellm:4000/v1",
        }
    )
    result = await _agent(own, _limits(StandIn(_ok(VERSION + PONG)), ""), _view())
    assert "provider" not in (result.data or {}) and "provider" not in (result.detail or {})
    assert sorted(result.data or {}) == [
        "agent_id", "agent_version", "cli_version", "git", "model", "runtime", "usage",
    ]  # fmt: skip


async def test_the_secret_of_a_provider_that_is_not_stored_fails_the_node_with_its_name_before_any_token(
    relay_socket: str, spy: Spy
) -> None:
    providers = dict(PROVIDERS)
    providers["p1"] = _provider("p1", MODEL, secret="NOT_STORED")
    node = {
        "id": "n1",
        "name": "Code",
        "kind": "agent",
        "config": {"agent_id": "a1", "inputs": "ticket = ${var.ticket}"},
        "agent": freeze(_agent_of(MAINTAINED), {"agent_id": "a1"}, providers),
    }
    runtime = StandIn()
    result = await _agent(node, _limits(runtime, relay_socket), _view())
    assert (result.outcome, result.error_kind) == ("fail", "credentials_missing")
    assert result.reason == "The secret NOT_STORED is not stored"
    assert runtime.jobs == [] and spy.opened == []


async def test_a_provider_without_a_key_opens_a_token_with_no_key_and_the_job_still_gets_the_token(
    relay_socket: str, spy: Spy
) -> None:
    providers = dict(PROVIDERS)
    providers["p1"] = _provider("p1", MODEL, secret=None)
    node = {
        "id": "n1",
        "name": "Code",
        "kind": "agent",
        "config": {"agent_id": "a1", "inputs": "ticket = ${var.ticket}"},
        "agent": freeze(_agent_of(MAINTAINED), {"agent_id": "a1"}, providers),
    }
    runtime = StandIn(_ok(VERSION + PONG))
    result = await _agent(node, _limits(runtime, relay_socket), _view())
    assert result.outcome == "pass", result.reason
    assert spy.opened[0]["key"] == "" and dict(runtime.jobs[0].env) == {
        "AGENT_MODEL_KEY": spy.tokens[0]
    }


# ── the OpenCode config the job is given ─────────────────────────────


async def test_the_config_of_opencode_points_to_the_bridge_keeps_the_model_unchanged_and_names_the_small_model(
    relay_socket: str, spy: Spy
) -> None:
    runtime = StandIn(_ok(VERSION + PONG))
    await _agent(_node(), _limits(runtime, relay_socket), _view())
    [job] = runtime.jobs
    order = json.loads(job.context_json or "{}")
    text = order["cli"]["env"]["OPENCODE_CONFIG_CONTENT"]
    config = json.loads(text)
    gateway = config["provider"]["custom-gateway"]
    assert (
        gateway["options"]
        == {
            "baseURL": f"http://127.0.0.1:{RELAY_PORT}/v1",
            "apiKey": "{env:OPENARTIFACT_GATEWAY_KEY}",  # a reference by name: the token is not in the text
        }
    )
    assert gateway["models"] == {MODEL: {"name": MODEL}}  # the provider's model id, slashes and all
    assert order["cli"]["argv"][4:6] == ["-m", f"custom-gateway/{MODEL}"]
    assert config["small_model"] == f"custom-gateway/{MODEL}"  # the relay refuses any other name
    # neither the token nor the key is in an argument or in the text of the config
    secrets = [spy.tokens[0], PROVIDER_KEY]
    assert not [s for s in secrets if s in text or any(s in a for a in order["cli"]["argv"])]
    assert "litellm" not in text  # the address of the provider is not told to the job at all


async def test_a_dry_run_names_the_provider_the_model_and_the_relay_and_does_nothing_else(
    spy: Spy,
) -> None:
    dry = RunView(VIEW.context, VIEW.index, dry_run=True)
    runtime = StandIn()
    result = await _agent(
        _node(), _limits(runtime, ""), dry
    )  # (a dry run asks nothing of the relay: it may be off)
    assert result.outcome == "pass"
    assert (
        result.reason
        == f"Dry run: would have run OpenCode through the provider LiteLLM (model {MODEL}) by the relay"
    )
    assert runtime.jobs == [] and spy.opened == []
    assert PROVIDER_KEY not in json.dumps(result.data) and "LITELLM_KEY" not in (
        result.reason or ""
    )
    with_repo = _node(
        {"repo": "https://github.com/acme/site", "git_secret": "GITHUB_TOKEN", "push": None}
    )
    again = await _agent(with_repo, _limits(runtime, ""), dry)
    assert again.reason == (
        f"Dry run: would have run OpenCode through the provider LiteLLM (model {MODEL}) by the relay "
        "on the repository https://github.com/acme/site and push a new branch"
    )


def test_the_helpers_agree_on_what_a_provider_that_is_maintained_is(
    relay_socket: str,
) -> None:
    check: Callable[[str], str | None] = external_runner.relay_problem
    assert check(relay_socket) is None
    assert check("") == external_runner.RELAY_OFF


# ── Claude Code through the relay (ADR-184, increment 5) ──────────────────────────────────────────

ANTHROPIC = {"anthropic_messages": {"base_url": "http://litellm:4000", "key_header": "x-api-key"}}
CLAUDE_MAINTAINED: dict[str, Any] = {
    "runtime": "claude_code",
    "provider_id": "p1",
    "model": MODEL,
    "user_prompt": "Fix: ${input.ticket}",
    "inputs": [{"name": "ticket", "required": True}],
    "push": False,
}
CLAUDE_PONG = "".join(
    json.dumps(event) + "\n"
    for event in (
        {"type": "system", "subtype": "init", "claude_code_version": "2.1.346", "model": MODEL},
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": "pong",
            "num_turns": 1,
            "total_cost_usd": 0,
            "usage": {"input_tokens": 3, "output_tokens": 1},
            "permission_denials": [],
        },
    )
)


def _claude_node(
    settings: dict[str, Any] | None = None, *, key_header: str = "x-api-key", **provider: Any
) -> dict[str, Any]:
    """A node of a Claude Code agent whose provider offers both interfaces, the Anthropic one at ``http://litellm:4000``."""
    entry = {"anthropic_messages": {"base_url": "http://litellm:4000", "key_header": key_header}}
    providers = {"p1": _provider("p1", MODEL, interfaces=entry, **provider)}
    node_config = {"agent_id": "a1", "inputs": "ticket = ${var.ticket}"}
    agent = _agent_of({**CLAUDE_MAINTAINED, **(settings or {})})
    return {
        "id": "n1node-0000-0000",
        "name": "Code",
        "kind": "agent",
        "config": node_config,
        "agent": freeze(agent, node_config, providers),
    }


@pytest.mark.parametrize("key_header", ["x-api-key", "bearer"])
async def test_the_token_of_a_claude_code_run_is_opened_with_the_anthropic_interface_its_address_and_key_header(
    relay_socket: str, spy: Spy, key_header: str
) -> None:
    runtime = StandIn(_ok(CLAUDE_PONG))
    node = _claude_node(key_header=key_header)
    assert node["agent"]["error"] is None, node["agent"]["error"]
    result = await _agent(node, _limits(runtime, relay_socket), _view())
    assert (result.outcome, result.output) == ("pass", "pong"), result.reason
    [opened] = spy.opened
    assert opened == {
        "execution_id": EXECUTION,
        "node_id": "n1node-0000-0000",
        "provider_id": "p1",
        "provider_name": "LiteLLM",
        "provider_kind": "openai_compatible",
        "interface": "anthropic_messages",  # not the provider's address of the OpenAI chat interface
        "upstream_base": "http://litellm:4000",  # without /v1: the relay appends /v1/messages
        "key_header": key_header,
        "key": PROVIDER_KEY,
        "model": MODEL,
        "lifetime_seconds": runtimes.DEFAULT_TIMEOUT_SECONDS + 120,
        "allow_http": True,
        "allow_private": True,
    }
    assert spy.closed == spy.tokens and len(tokens.registry) == 0  # and it ended with the node


async def test_the_job_of_a_claude_code_run_gets_the_token_as_its_bearer_credential_and_never_the_providers_key(
    relay_socket: str, spy: Spy
) -> None:
    echoed = CLAUDE_PONG.replace(
        '"pong"', f'"pong {PROVIDER_KEY}"'
    )  # even a CLI that repeats the key is masked
    runtime = StandIn(_ok(echoed))
    result = await _agent(_claude_node(), _limits(runtime, relay_socket), _view())
    assert result.outcome == "pass", result.reason
    [job] = runtime.jobs
    token = spy.tokens[0]
    assert token.startswith("oar_") and dict(job.env) == {"AGENT_MODEL_KEY": token}
    order = json.loads(job.context_json or "{}")
    assert order["cli"]["key_env"] == "ANTHROPIC_AUTH_TOKEN"
    assert order["cli"]["env"]["ANTHROPIC_BASE_URL"] == f"http://127.0.0.1:{RELAY_PORT}"
    assert "ANTHROPIC_API_KEY" not in order["cli"]["env"]
    assert (
        order["relay"] == {"port": RELAY_PORT, "socket": RELAY_SOCKET} and job.policy.relay is True
    )
    argv = order["cli"]["argv"]
    assert argv[argv.index("--model") + 1] == MODEL  # the provider's id, slashes and all
    assert order["cli"]["env"]["ANTHROPIC_DEFAULT_HAIKU_MODEL"] == MODEL
    everything = "\n".join([job.context_json or "", job.code, json.dumps(dict(job.env))])
    assert PROVIDER_KEY not in everything and "litellm" not in (job.context_json or "")
    assert token not in (job.context_json or "") and token not in job.code
    shown = json.dumps([result.output, result.data, result.detail, result.reason])
    assert PROVIDER_KEY not in shown and token not in shown and "***" in (result.output or "")


async def test_the_step_of_a_claude_code_run_names_the_provider_and_the_anthropic_interface(
    relay_socket: str, spy: Spy
) -> None:
    result = await _agent(_claude_node(), _limits(StandIn(_ok(CLAUDE_PONG)), relay_socket), _view())
    expected = {"id": "p1", "name": "LiteLLM", "interface": "anthropic_messages"}
    assert (result.data or {})["provider"] == expected
    assert (result.detail or {})["provider"] == expected
    assert (result.data or {})["runtime"] == "claude_code"
    shown = json.dumps([result.data, result.detail])
    assert PROVIDER_KEY not in shown and spy.tokens[0] not in shown and "LITELLM_KEY" not in shown


async def test_a_claude_code_run_with_the_relay_off_is_refused_before_anything_starts_and_a_provider_without_the_interface_never_runs(
    relay_socket: str, spy: Spy
) -> None:
    runtime = StandIn(_ok(CLAUDE_PONG))
    off = await _agent(_claude_node(), _limits(runtime, ""), _view())
    assert (off.outcome, off.error_kind, off.reason) == (
        "fail",
        "unavailable",
        external_runner.RELAY_OFF,
    )
    # a provider that does not offer the interface never reaches the engine: the node is frozen with the reason
    openai_only = {
        "id": "n1",
        "name": "Code",
        "kind": "agent",
        "config": {"agent_id": "a1", "inputs": "ticket = ${var.ticket}"},
        "agent": freeze(
            _agent_of(CLAUDE_MAINTAINED),
            {"agent_id": "a1"},
            {"p1": _provider("p1", MODEL, name="LiteLLM")},
        ),
    }
    blocked = await _agent(openai_only, _limits(runtime, relay_socket), _view())
    assert blocked.outcome == "fail" and blocked.reason is not None
    assert (
        'Claude Code speaks the Anthropic Messages interface, which the provider "LiteLLM" does not offer'
        in blocked.reason
    )
    assert runtime.jobs == [] and spy.opened == []


async def test_a_dry_run_of_claude_code_names_the_provider_the_model_and_the_relay_and_does_nothing_else(
    spy: Spy,
) -> None:
    dry = RunView(VIEW.context, VIEW.index, dry_run=True)
    runtime = StandIn()
    result = await _agent(_claude_node(), _limits(runtime, ""), dry)
    assert result.outcome == "pass"
    assert (
        result.reason
        == f"Dry run: would have run Claude Code through the provider LiteLLM (model {MODEL}) by the relay"
    )
    assert runtime.jobs == [] and spy.opened == []
    assert PROVIDER_KEY not in json.dumps(result.data) and "LITELLM_KEY" not in (
        result.reason or ""
    )
