"""The git token goes only to the host of its credential's GitHub server (ADR-116, addendum 3). A card field names the repository and anyone who
edits the board can change it, so the address must never decide where the token goes: the engine withholds it for every other host, and the
askpass helper of the image answers for that host only (a redirect to another one gets nothing)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, cast

import pytest

from openartifact.agents.external import token_host
from openartifact.agents.external.claude_code import ClaudeCodeAdapter
from openartifact.agents.external.opencode import OpenCodeAdapter
from openartifact.engine.context import NodeIndex, RunContext, RunView
from openartifact.engine.executors import Limits, _agent
from openartifact.runtime.protocol import JobOutcome, StreamOutput
from tests.test_external_node import GIT_LINE, SECRETS, _node, _resolve
from tests.test_external_service import TOKEN, TRANSCRIPT, StandIn, _ok

ASKPASS = Path(__file__).parent.parent / "scripts" / "oa-git-askpass"


# ── the rule ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("server", "host"),
    [
        ("", "github.com"),
        ("https://api.github.com", "github.com"),
        ("https://API.GitHub.com/", "github.com"),
        ("https://api.octo.ghe.com", "octo.ghe.com"),
        ("https://ghe.example.org/api/v3", "ghe.example.org"),
        ("https://ghe.example.org:8443/api/v3", "ghe.example.org:8443"),
        ("not an address", ""),
    ],
)
def test_the_host_of_a_credentials_server_is_the_host_its_repositories_are_on(
    server: str, host: str
) -> None:
    assert token_host.server_host(server) == host


@pytest.mark.parametrize(
    ("url", "server", "allowed"),
    [
        ("https://github.com/acme/site", "", True),
        ("https://GitHub.com/acme/site", "https://api.github.com", True),
        ("https://github.com:443/acme/site", "", True),
        ("https://ghe.example.org/acme/site", "https://ghe.example.org/api/v3", True),
        # a host the owner did not name never gets the token
        ("https://evil.example.org/acme/site", "", False),
        ("https://github.com.evil.example.org/acme/site", "", False),
        ("https://api.github.com/acme/site", "", False),
        ("https://ghe.example.org/acme/site", "", False),
        ("https://github.com/acme/site", "https://ghe.example.org/api/v3", False),
        ("https://ghe.example.org:9999/acme/site", "https://ghe.example.org/api/v3", False),
        ("https://github.com/acme/site", "not an address", False),
        ("", "", False),
    ],
)
def test_the_token_is_allowed_for_the_host_of_the_credentials_server_and_no_other(
    url: str, server: str, allowed: bool
) -> None:
    assert token_host.allows(url, server) is allowed


def test_the_message_names_the_host_the_token_is_used_for() -> None:
    assert (
        token_host.withheld_message("https://ghe.example.org/api/v3")
        == "No git token for this address: the token is only used for ghe.example.org"
    )


# ── the short form owner/name ────────────────────────────────────────


@pytest.mark.parametrize(
    ("value", "server", "expected"),
    [
        ("MichaOro/openArtifact", "", "https://github.com/MichaOro/openArtifact"),
        (
            "MichaOro/openArtifact",
            "https://api.github.com",
            "https://github.com/MichaOro/openArtifact",
        ),
        ("acme/site.git", "", "https://github.com/acme/site"),
        ("/acme/site/", "", "https://github.com/acme/site"),
        ("acme/site", "https://ghe.example.org/api/v3", "https://ghe.example.org/acme/site"),
        ("acme/my.repo-1_x", "", "https://github.com/acme/my.repo-1_x"),
        # a host is never invented: a server without a usable host leaves the value, so the refusal of the token rule applies
        ("acme/site", "not a url", "acme/site"),
        # everything else stays exactly as it is
        ("https://github.com/acme/site", "", "https://github.com/acme/site"),
        ("http://github.com/acme/site", "", "http://github.com/acme/site"),
        ("https://evil.example.org/acme/site", "", "https://evil.example.org/acme/site"),
        ("git@github.com:acme/site", "", "git@github.com:acme/site"),
        ("github.com/acme/site", "", "github.com/acme/site"),
        ("a/b/c", "", "a/b/c"),
        ("acme", "", "acme"),
        ("acme/ site", "", "acme/ site"),
        ("acme/site@x", "", "acme/site@x"),
        ("", "", ""),
    ],
)
def test_expand_shorthand_makes_the_address_of_owner_name_and_leaves_all_else(
    value: str, server: str, expected: str
) -> None:
    assert token_host.expand_shorthand(value, server) == expected


def test_a_server_that_has_no_host_yields_a_value_the_token_rule_refuses() -> None:
    value = token_host.expand_shorthand("acme/site", "not a url")
    assert token_host.allows(value, "not a url") is False


# ── what the run does with it ────────────────────────────────────────

VIEW = RunView(RunContext({"vars": {"ticket": "Login is broken"}, "card": {}}), NodeIndex())


def _limits(runtime: StandIn, server: str = "") -> Limits:
    async def settings(name: str) -> dict[str, str]:
        assert name == "GITHUB_TOKEN"
        return {"base_url": server} if server else {}

    return Limits(
        runtime=runtime,
        secrets=_resolve,
        external_agents_network_allowed=True,
        credential_settings=settings,
    )


def _git(runtime: StandIn) -> dict[str, Any]:
    [job] = runtime.jobs
    return cast(dict[str, Any], json.loads(job.context_json or "{}")["git"])


async def _run(url: str, server: str = "", push: bool = False) -> tuple[Any, StandIn]:
    runtime = StandIn(_ok(TRANSCRIPT + GIT_LINE))
    node = _node({"repo": url, "git_secret": "GITHUB_TOKEN", "push": push})
    return await _agent(node, _limits(runtime, server), VIEW), runtime


async def test_the_token_reaches_the_clone_of_a_repository_on_the_credentials_host_only() -> None:
    result, runtime = await _run("https://github.com/acme/site")
    assert result.outcome == "pass", result.reason
    assert dict(runtime.jobs[0].env)["AGENT_GIT_TOKEN"] == TOKEN
    assert _git(runtime)["token_host"] == "github.com"
    assert (result.detail or {})["git_token"] == "used"


async def test_the_token_of_an_enterprise_server_goes_to_its_host_and_not_to_github_com() -> None:
    server = "https://ghe.example.org/api/v3"
    result, runtime = await _run("https://ghe.example.org/acme/site", server)
    assert result.outcome == "pass", result.reason
    assert dict(runtime.jobs[0].env)["AGENT_GIT_TOKEN"] == TOKEN
    assert _git(runtime)["token_host"] == "ghe.example.org"
    result, runtime = await _run("https://github.com/acme/site", server)
    assert result.outcome == "pass", result.reason
    assert (
        "AGENT_GIT_TOKEN" not in runtime.jobs[0].env
    )  # a public repository on another host: no token
    assert _git(runtime)["token_host"] == ""


async def test_owner_name_from_the_card_reaches_the_job_as_a_full_address_with_the_token() -> None:
    result, runtime = await _run("MichaOro/openArtifact", push=True)
    assert result.outcome == "pass", result.reason
    assert _git(runtime)["url"] == "https://github.com/MichaOro/openArtifact"
    assert dict(runtime.jobs[0].env)["AGENT_GIT_TOKEN"] == TOKEN
    assert _git(runtime)["token_host"] == "github.com"
    assert (result.detail or {})["settings"]["repo"] == "https://github.com/MichaOro/openArtifact"


async def test_owner_name_in_a_card_field_is_expanded_at_run_start() -> None:
    runtime = StandIn(_ok(TRANSCRIPT + GIT_LINE))
    node = _node({"repo": "${card.repository}", "git_secret": "GITHUB_TOKEN", "push": True})
    view = RunView(
        RunContext({"vars": {"ticket": "x"}, "card": {"repository": "MichaOro/openArtifact"}}),
        NodeIndex(),
    )
    result = await _agent(node, _limits(runtime), view)
    assert result.outcome == "pass", result.reason
    assert _git(runtime)["url"] == "https://github.com/MichaOro/openArtifact"
    assert dict(runtime.jobs[0].env)["AGENT_GIT_TOKEN"] == TOKEN


async def test_owner_name_takes_the_host_of_an_enterprise_credential() -> None:
    result, runtime = await _run("acme/site", "https://ghe.example.org/api/v3", push=True)
    assert result.outcome == "pass", result.reason
    assert _git(runtime)["url"] == "https://ghe.example.org/acme/site"
    assert _git(runtime)["token_host"] == "ghe.example.org"


async def test_a_full_address_of_another_host_is_still_refused_when_the_run_pushes() -> None:
    result, runtime = await _run("https://evil.example.org/MichaOro/openArtifact", push=True)
    assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
    assert result.reason == (
        "No git token for this address: the token is only used for github.com; the run pushes a branch"
    )
    assert runtime.jobs == []


async def test_a_card_field_that_names_a_foreign_host_clones_without_the_token() -> None:
    result, runtime = await _run("https://evil.example.org/acme/site")
    assert result.outcome == "pass", result.reason
    assert "AGENT_GIT_TOKEN" not in runtime.jobs[0].env
    assert TOKEN not in cast(str, runtime.jobs[0].context_json)
    assert (result.detail or {})["git_token"] == "withheld"


async def test_a_clone_that_fails_without_the_token_says_why_there_was_none() -> None:
    step = 'OA-STEP {"step":"clone","ok":false,"error":"fatal: could not read Username"}\n'
    runtime = StandIn(JobOutcome(exit_code=11, stdout=StreamOutput(head=step, tail=step)))
    node = _node(
        {"repo": "https://evil.example.org/acme/site", "git_secret": "GITHUB_TOKEN", "push": False}
    )
    result = await _agent(node, _limits(runtime), VIEW)
    assert result.outcome == "fail"
    assert result.reason is not None
    assert result.reason.startswith("The clone step failed")
    assert result.reason.endswith(
        "No git token for this address: the token is only used for github.com"
    )


async def test_a_push_to_a_host_without_the_token_is_refused_before_anything_runs() -> None:
    result, runtime = await _run("https://evil.example.org/acme/site", push=True)
    assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
    assert result.reason == (
        "No git token for this address: the token is only used for github.com; the run pushes a branch"
    )
    assert runtime.jobs == []


async def test_a_public_repository_that_is_only_read_runs_without_any_credential() -> None:
    runtime = StandIn(_ok(TRANSCRIPT))
    node = _node({"repo": "https://github.com/acme/site", "push": False, "git_secret": None})
    result = await _agent(node, _limits(runtime), VIEW)
    assert result.outcome == "pass", result.reason
    assert "AGENT_GIT_TOKEN" not in runtime.jobs[0].env
    assert _git(runtime)["push"] is False and _git(runtime)["token_host"] == ""


def test_the_secrets_of_the_tests_hold_the_token_the_assertions_look_for() -> None:
    assert SECRETS["GITHUB_TOKEN"] == TOKEN


# ── the helper of the image ──────────────────────────────────────────


def _ask(prompt: str, host: str | None) -> str:
    env = {"PATH": "/usr/bin:/bin", "GIT_TOKEN": TOKEN}
    if host is not None:
        env["GIT_TOKEN_HOST"] = host
    done = subprocess.run(
        ["/bin/sh", str(ASKPASS), prompt], env=env, capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


@pytest.mark.parametrize(
    ("prompt", "host", "answer"),
    [
        ("Password for 'https://x-access-token@github.com': ", "github.com", TOKEN),
        ("Password for 'https://github.com': ", "github.com", TOKEN),
        ("Password for 'https://GitHub.com': ", "github.com", TOKEN),
        ("Password for 'https://github.com:443': ", "github.com", TOKEN),
        ("Password for 'https://ghe.example.org:8443': ", "ghe.example.org:8443", TOKEN),
        ("Username for 'https://github.com': ", "github.com", "x-access-token"),
        # a redirect to another host, a look-alike host or another port gets nothing
        ("Password for 'https://other.example.org': ", "github.com", ""),
        ("Password for 'https://github.com.evil.example.org': ", "github.com", ""),
        ("Password for 'https://ghe.example.org:9': ", "ghe.example.org:8443", ""),
        ("Username for 'https://other.example.org': ", "github.com", ""),
        # without a host in the order the helper answers as it always did
        ("Password for 'https://x': ", None, TOKEN),
    ],
)
def test_the_askpass_helper_answers_only_for_the_host_of_the_order(
    prompt: str, host: str | None, answer: str
) -> None:
    assert _ask(prompt, host) == answer


@pytest.mark.parametrize("adapter", [ClaudeCodeAdapter(), OpenCodeAdapter()])
def test_an_adapter_builds_a_read_only_repository_job_without_a_token_and_refuses_a_push_without_one(
    adapter: Any,
) -> None:
    from openartifact.agents.external.adapter import AdapterError, AgentTask, GitTarget

    url = "https://github.com/acme/site"
    spec = adapter.build(
        AgentTask(
            "Review",
            model="opencode/big-pickle" if adapter.name == "opencode" else "sonnet",
            git=GitTarget(url, branch="openartifact/run-1", push=False),
        ),
        model_key="k",
    )
    assert "AGENT_GIT_TOKEN" not in spec.env
    with pytest.raises(AdapterError, match="A repository run that pushes needs a git token"):
        adapter.build(
            AgentTask(
                "Review",
                model="opencode/big-pickle" if adapter.name == "opencode" else "sonnet",
                git=GitTarget(url, branch="openartifact/run-1", push=True),
            ),
            model_key="k",
        )
