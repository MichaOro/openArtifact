"""The runtime of an agent (ADR-116, addendum 2): which settings apply to which runtime, what is refused with which text, what a
published version freezes and how a node overrides the runtime."""

from __future__ import annotations

from collections.abc import Generator, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.agents import runtimes
from openartifact.agents.external.adapter import BRANCH_NAME_RULE
from openartifact.agents.resolve import freeze
from openartifact.agents.schemas import OVERRIDABLE, AgentConfig
from openartifact.app import _create_app
from openartifact.config import Settings
from tests.agent_support import HEADERS, SECURE, FakeLlm, fake_llm, make_agent, make_provider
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


#: An agent that runs through the operator's own gateway (ADR-116, update of 2026-12-13): the OpenAI interface for OpenCode, the Anthropic one for Claude Code.
GATEWAY_OPEN: dict[str, Any] = {
    "runtime": "opencode",
    "ext_provider": "openai-compatible",
    "ext_secret": "LITELLM_KEY",
    "ext_gateway": "http://litellm:4000/v1",
    "model": "ai-hub/deepseek-v4-flash-sovereign",
    "push": False,
}
GATEWAY_CLAUDE: dict[str, Any] = {
    "runtime": "claude_code",
    "ext_provider": "anthropic-bearer",
    "ext_secret": "LITELLM_KEY",
    "ext_gateway": "http://litellm:4000",
    "model": "ai-hub/deepseek-v4-flash-sovereign",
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


def test_the_short_form_owner_name_of_a_repository_is_accepted_and_a_third_segment_is_not() -> None:
    assert (
        AgentConfig(**{**CLAUDE, "repo": "MichaOro/openArtifact"}).repo == "MichaOro/openArtifact"
    )
    with pytest.raises(ValueError, match="owner/name or a plain https address"):
        AgentConfig(**{**CLAUDE, "repo": "a/b/c"})


def test_a_reference_in_the_repository_is_not_checked_as_an_address_before_the_run() -> None:
    assert AgentConfig(**{**CLAUDE, "repo": "${card.repository}"}).repo == "${card.repository}"


NAME_RULE = "a branch name such as export-csv: it starts with a letter or digit"


def test_the_branch_is_a_setting_of_the_external_runtimes_and_is_not_set_with_the_internal_one() -> (
    None
):
    assert "branch" in runtimes.EXTERNAL_ONLY and "branch" in OVERRIDABLE
    assert AgentConfig(**{**CLAUDE, "branch": " export-csv "}).branch == "export-csv"
    assert (
        AgentConfig(**{**CLAUDE, "branch": "  "}).branch is None
    )  # empty: the run makes its own name
    with pytest.raises(ValueError, match="branch is a setting of the external runtimes"):
        AgentConfig(branch="export-csv")


@pytest.mark.parametrize(
    "name", ["-x", "a/../b", "x.lock", "x/", "a b", "x" * 102, "a:b", "export csv", ".hidden"]
)
def test_a_fixed_branch_that_is_no_branch_name_is_refused_when_saving_and_when_publishing(
    name: str,
) -> None:
    refused = f"The branch is {NAME_RULE}"
    with pytest.raises(ValueError, match=refused):
        AgentConfig(**{**CLAUDE, "branch": name})
    problems = runtimes.runtime_problems({**CLAUDE, "branch": name}, complete=True)
    assert len(problems) == 1 and problems[0].startswith(refused)


@pytest.mark.parametrize("name", ["export-csv", "work/50", "integration/export.v2", "A_1"])
def test_a_fixed_branch_that_is_a_branch_name_is_accepted(name: str) -> None:
    assert runtimes.runtime_problems({**CLAUDE, "branch": name}, complete=True) == []


def test_a_reference_in_the_branch_is_not_checked_as_a_name_before_the_run() -> None:
    assert AgentConfig(**{**CLAUDE, "branch": "${card.branch}"}).branch == "${card.branch}"
    assert AgentConfig(**{**CLAUDE, "branch": "work/${input.number}"}).branch is not None


def test_a_fixed_branch_that_is_the_base_branch_is_refused_and_the_base_may_be_left_to_its_default() -> (
    None
):
    same = runtimes.runtime_problems({**CLAUDE, "base": "develop", "branch": "develop"})
    assert same == [
        "The branch develop is the base branch: a run never pushes to it, so choose another name for its branch"
    ]
    # no base is main
    assert runtimes.runtime_problems({**CLAUDE, "branch": "main"}) == [
        "The branch main is the base branch: a run never pushes to it, so choose another name for its branch"
    ]
    assert runtimes.runtime_problems({**CLAUDE, "base": "develop", "branch": "main"}) == []
    # a reference on either side is only known at the run
    assert runtimes.runtime_problems({**CLAUDE, "base": "${card.base}", "branch": "main"}) == []
    assert runtimes.runtime_problems({**CLAUDE, "branch": "${card.branch}"}) == []


def test_a_node_may_set_the_branch_for_itself_and_an_internal_node_may_not() -> None:
    agent = _agent({"user_prompt": "x", **CLAUDE})
    frozen = freeze(agent, {"agent_id": "a1", "branch": "export-csv"}, {})
    assert frozen["error"] is None and frozen["settings"]["branch"] == "export-csv"
    assert frozen["overrides"] == {"branch": "export-csv"}
    bad = freeze(agent, {"agent_id": "a1", "branch": "a b"}, {})
    assert bad["error"] is not None and bad["error"].startswith(f"The branch is {NAME_RULE}")
    internal = freeze(
        _agent({"user_prompt": "x", "provider_id": "p1", "model": "m1"}),
        {"agent_id": "a1", "branch": "export-csv"},
        PROVIDERS,
    )
    assert internal["error"] is not None
    assert (
        "branch is a setting of the external runtimes: leave it empty with the runtime internal"
        in internal["error"]
    )


def test_a_node_may_take_repo_base_branch_and_target_from_the_run_for_itself() -> None:
    agent = _agent({"user_prompt": "x", **CLAUDE})
    own = {
        "repo": "${input.where}",
        "base": "${input.base_name}",
        "branch": "${input.work_branch}",
        "target": "${input.target_name}",
    }
    frozen = freeze(agent, {"agent_id": "a1", **own}, {})
    assert frozen["error"] is None, frozen["error"]
    assert frozen["overrides"] == own
    assert {k: frozen["settings"][k] for k in own} == own
    # the control: the same rule holds for a fixed value of the node, so the reference is what is let through
    bad = freeze(agent, {"agent_id": "a1", "branch": "a b"}, {})
    assert bad["error"] is not None and bad["error"].startswith(f"The branch is {NAME_RULE}")


def test_what_to_do_with_a_missing_branch_is_a_setting_of_the_external_runtimes_and_is_not_set_with_the_internal_one() -> (
    None
):
    assert "branch_missing" in runtimes.EXTERNAL_ONLY and "branch_missing" in OVERRIDABLE
    assert AgentConfig(**{**CLAUDE, "branch_missing": "fail"}).branch_missing == "fail"
    assert AgentConfig(**{**CLAUDE, "branch_missing": "create"}).branch_missing == "create"
    assert AgentConfig(**CLAUDE).branch_missing is None  # not set: the branch is created
    with pytest.raises(ValueError, match="branch_missing is a setting of the external runtimes"):
        AgentConfig(branch_missing="fail")
    with pytest.raises(ValueError, match="branch_missing"):  # the saved value is one of the two
        AgentConfig(**{**CLAUDE, "branch_missing": "maybe"})


def test_a_choice_for_a_missing_branch_that_is_neither_create_nor_fail_is_a_problem_of_the_merged_settings() -> (
    None
):
    """The node's override is not a field of the agent's schema: the check of the merged settings is what refuses it."""
    assert runtimes.runtime_problems({**CLAUDE, "branch_missing": "maybe"}) == [
        "The setting If the branch does not exist is create or fail"
    ]
    assert runtimes.runtime_problems({**CLAUDE, "branch_missing": "fail"}, complete=True) == []
    agent = _agent({"user_prompt": "x", **CLAUDE})
    bad = freeze(agent, {"agent_id": "a1", "branch_missing": "maybe"}, {})
    assert bad["error"] == "The setting If the branch does not exist is create or fail"
    good = freeze(agent, {"agent_id": "a1", "branch": "export-csv", "branch_missing": "fail"}, {})
    assert good["error"] is None and good["settings"]["branch_missing"] == "fail"
    assert good["overrides"] == {"branch": "export-csv", "branch_missing": "fail"}
    internal = freeze(
        _agent({"user_prompt": "x", "provider_id": "p1", "model": "m1"}),
        {"agent_id": "a1", "branch_missing": "fail"},
        PROVIDERS,
    )
    assert internal["error"] is not None
    assert (
        "branch_missing is a setting of the external runtimes: leave it empty with the runtime internal"
        in internal["error"]
    )


def test_the_target_is_a_setting_of_the_external_runtimes_and_is_not_set_with_the_internal_one() -> (
    None
):
    """ADR-183, increment 3: the branch the work goes back to; overridable on the node like the base branch."""
    assert "target" in runtimes.EXTERNAL_ONLY and "target" in OVERRIDABLE
    assert (
        AgentConfig(**{**CLAUDE, "target": " integration/export "}).target == "integration/export"
    )
    assert AgentConfig(**{**CLAUDE, "target": "  "}).target is None  # blank is not set
    assert AgentConfig(**CLAUDE).target is None
    assert AgentConfig(**{**CLAUDE, "target": "${card.target}"}).target == "${card.target}"
    with pytest.raises(ValueError, match="target is a setting of the external runtimes"):
        AgentConfig(target="integration")


@pytest.mark.parametrize("name", ["-D", "a/../b", "x.lock", "x/", "a b", "x" * 102])
def test_a_fixed_target_that_is_no_branch_name_is_refused_when_saving_and_when_publishing(
    name: str,
) -> None:
    refused = f"The target is {NAME_RULE}"
    with pytest.raises(ValueError, match="The target is a branch name such as export-csv"):
        AgentConfig(**{**CLAUDE, "target": name})
    problems = runtimes.runtime_problems({**CLAUDE, "target": name}, complete=True)
    assert len(problems) == 1 and problems[0].startswith(refused)


def test_a_target_that_is_the_branch_of_the_run_is_refused_and_one_that_is_the_base_is_not() -> (
    None
):
    assert runtimes.runtime_problems({**CLAUDE, "branch": "work", "target": "work"}) == [
        "The target work is the branch of the run itself: choose another branch to compare with"
    ]
    # the base branch as the target is the usual case (example 3 of the ADR): a branch made from it goes back to it
    assert runtimes.runtime_problems({**CLAUDE, "base": "main", "target": "main"}) == []
    assert runtimes.runtime_problems({**CLAUDE, "branch": "work", "target": "main"}) == []
    # a reference is not a name yet: it is checked when the step starts
    assert runtimes.runtime_problems({**CLAUDE, "branch": "work", "target": "${card.t}"}) == []
    assert runtimes.runtime_problems({**CLAUDE, "branch": "${card.b}", "target": "work"}) == []


def test_a_target_needs_a_repository_when_publishing_and_a_draft_may_be_unfinished() -> None:
    bare = {**CLAUDE, "repo": None, "git_secret": None, "push": False, "target": "main"}
    assert runtimes.runtime_problems(bare) == []
    assert runtimes.runtime_problems(bare, complete=True) == [
        "A target needs a repository: set the repository, or remove the target"
    ]
    assert runtimes.runtime_problems({**CLAUDE, "target": "main"}, complete=True) == []


def test_a_node_may_set_the_target_for_itself_and_an_internal_node_may_not() -> None:
    agent = _agent({"user_prompt": "x", **CLAUDE})
    frozen = freeze(agent, {"agent_id": "a1", "target": "integration/export"}, {})
    assert frozen["error"] is None and frozen["settings"]["target"] == "integration/export"
    assert frozen["overrides"] == {"target": "integration/export"}
    bad = freeze(agent, {"agent_id": "a1", "target": "a b"}, {})
    assert bad["error"] is not None and bad["error"].startswith(f"The target is {NAME_RULE}")
    same = freeze(agent, {"agent_id": "a1", "branch": "work", "target": "work"}, {})
    assert (
        same["error"]
        == "The target work is the branch of the run itself: choose another branch to compare with"
    )
    internal = freeze(
        _agent({"user_prompt": "x", "provider_id": "p1", "model": "m1"}),
        {"agent_id": "a1", "target": "integration"},
        PROVIDERS,
    )
    assert internal["error"] is not None
    assert (
        "target is a setting of the external runtimes: leave it empty with the runtime internal"
        in internal["error"]
    )


def test_bring_in_is_a_setting_of_the_external_runtimes_a_node_may_set_and_an_internal_agent_may_not() -> (
    None
):
    """ADR-183, increment 3: merge the target into the branch before the CLI starts; overridable on the node like the base branch."""
    assert "bring_in" in runtimes.EXTERNAL_ONLY and "bring_in" in OVERRIDABLE
    assert AgentConfig(**{**CLAUDE, "bring_in": True}).bring_in is True
    assert AgentConfig(**CLAUDE).bring_in is None  # not set: the target is not brought in
    with pytest.raises(ValueError, match="bring_in is a setting of the external runtimes"):
        AgentConfig(bring_in=True)
    agent = _agent({"user_prompt": "x", **{**CLAUDE, "target": "integration", "branch": "work"}})
    frozen = freeze(agent, {"agent_id": "a1", "bring_in": True}, {})
    assert frozen["error"] is None and frozen["settings"]["bring_in"] is True
    assert frozen["overrides"] == {"bring_in": True}
    bare = freeze(_agent({"user_prompt": "x", **CLAUDE}), {"agent_id": "a1", "bring_in": True}, {})
    assert (
        bare["error"]
        == "Bring in the target first needs a Target to bring in: set the target, or switch it off"
    )


BRING = {**CLAUDE, "target": "integration", "branch": "work"}
NEEDS_TARGET = (
    "Bring in the target first needs a Target to bring in: set the target, or switch it off"
)
NEEDS_BRANCH = "Bring in the target first needs a Branch with a name, which the merge is made into and pushed: set the branch, or switch it off"
NEEDS_PUSH = "Bring in the target first needs Push branch on, else the merge is lost: switch pushing on, or switch it off"


def test_bringing_the_target_in_needs_a_target_and_a_named_branch_when_publishing_and_a_push_always() -> (
    None
):
    assert runtimes.runtime_problems({**BRING, "bring_in": True}, complete=True) == []
    assert (
        runtimes.runtime_problems({**BRING, "bring_in": False, "target": None}, complete=True) == []
    )
    # a draft may still be missing the target or the branch
    assert runtimes.runtime_problems({**CLAUDE, "bring_in": True}) == []
    assert runtimes.runtime_problems(
        {**CLAUDE, "bring_in": True, "branch": "work"}, complete=True
    ) == [NEEDS_TARGET]
    assert runtimes.runtime_problems(
        {**CLAUDE, "bring_in": True, "target": "main"}, complete=True
    ) == [NEEDS_BRANCH]
    # a card field is a name that is not known yet: it is checked when the step starts
    both = {**CLAUDE, "bring_in": True, "target": "${card.target}", "branch": "${card.branch}"}
    assert runtimes.runtime_problems(both, complete=True) == []
    # a merge that is not pushed is lost: said at save, once, not only at publish
    no_push = {**BRING, "bring_in": True, "push": False}
    assert runtimes.runtime_problems(no_push) == [NEEDS_PUSH]
    assert runtimes.runtime_problems(no_push, complete=True) == [NEEDS_PUSH]
    with pytest.raises(ValueError, match="Bring in the target first needs Push branch on"):
        AgentConfig(**no_push)


def test_a_node_that_brings_the_target_in_without_a_push_is_refused_when_the_pipeline_is_frozen() -> (
    None
):
    agent = _agent({"user_prompt": "x", **BRING, "bring_in": True})
    frozen = freeze(agent, {"agent_id": "a1", "push": False}, {})
    assert frozen["error"] == NEEDS_PUSH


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


def test_a_repository_from_a_value_of_the_run_satisfies_the_push_rule() -> None:
    """``${input.NAME}`` is a repository that the run's mapping fills in: the check cannot see its text, and it is no 'missing repository'."""
    problems = runtimes.runtime_problems({**CLAUDE, "repo": "${input.last_repo}"}, complete=True)
    assert (
        "A run that pushes needs a repository: set the repository or switch pushing off"
        not in problems
    )
    assert problems == []


def test_a_base_branch_branch_and_target_from_the_run_are_accepted_when_publishing() -> None:
    """The references cannot be checked as names before the run (their text is not known): the same name rules apply to the resolved value at the run."""
    settings = {
        **CLAUDE,
        "base": "${input.base_name}",
        "branch": "${input.work_branch}",
        "target": "${input.target_name}",
        "bring_in": True,
    }
    assert runtimes.runtime_problems(settings, complete=True) == []
    # the control: the same rules still hold for a fixed value, so the references are what is skipped
    assert runtimes.runtime_problems({**CLAUDE, "branch": "bad..name"}) == [
        f"The branch is {BRANCH_NAME_RULE}"
    ]


def test_a_published_agent_with_a_branch_from_the_run_has_no_publish_problem() -> None:
    from openartifact.agents.schemas import AgentConfig
    from openartifact.agents.service import publish_problems

    config = AgentConfig(
        **{
            **CLAUDE,
            "user_prompt": "Work on it: ${input.ticket}",
            "inputs": [{"name": "ticket"}, {"name": "work_branch"}],
            "branch": "${input.work_branch}",
        }
    )
    assert publish_problems(config, {}) == []


def test_an_input_used_only_by_a_setting_of_the_run_is_not_reported_as_unused() -> None:
    from openartifact.agents.render import unused_inputs
    from openartifact.agents.service import _settings_with_references

    values = {**CLAUDE, "branch": "${input.work_branch}"}
    texts = ["Fix it", "", *_settings_with_references(values)]
    mapping = {"work_branch": "${node.Make.output}"}
    assert unused_inputs(mapping, texts, ["work_branch"]) == []
    # the control: without the setting the warning stays
    assert unused_inputs(mapping, ["Fix it", ""], ["work_branch"]) == [
        "Input work_branch is mapped but no prompt uses it: the agent does not receive it"
    ]
    # an internal agent has no such settings
    assert (
        _settings_with_references({"runtime": "internal", "branch": "${input.work_branch}"}) == []
    )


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


# ── the operator's own gateway (ADR-116, update of 2026-12-13) ──────


@pytest.mark.parametrize(
    "settings", [GATEWAY_OPEN, GATEWAY_CLAUDE], ids=["opencode", "claude_code"]
)
def test_an_agent_that_runs_through_a_gateway_is_complete_with_the_address_the_model_and_the_secret(
    settings: dict[str, Any],
) -> None:
    assert AgentConfig(**settings).ext_gateway == settings["ext_gateway"]
    assert runtimes.runtime_problems(settings, complete=True) == []


def test_the_model_at_a_gateway_has_no_provider_prefix_and_may_have_slashes_of_its_own() -> None:
    # for the fixed providers of OpenCode the model of a provider starts with it (tested above); the name at a gateway is what the gateway calls it
    for model in (
        "ai-hub/deepseek-v4-flash-sovereign",
        "gpt-4o",
        "team/a/b:v1.2",
        "Qwen3-Coder@q4",
    ):
        assert AgentConfig(**{**GATEWAY_OPEN, "model": model}).model == model
    for model in ("a b", "-x", "x{env:HOME}", "x" * 102, "x\ny"):
        with pytest.raises(
            ValueError, match="The model at the gateway is a name such as ai-hub/model"
        ):
            AgentConfig(**{**GATEWAY_OPEN, "model": model})
    # Claude Code takes a gateway's alias as it is, with slashes
    assert (
        AgentConfig(**{**GATEWAY_CLAUDE, "model": "team/sonnet-alias"}).model == "team/sonnet-alias"
    )


@pytest.mark.parametrize(
    "settings", [GATEWAY_OPEN, GATEWAY_CLAUDE], ids=["opencode", "claude_code"]
)
def test_the_address_of_a_gateway_is_a_plain_address_and_the_secret_is_a_name_not_the_key(
    settings: dict[str, Any],
) -> None:
    for address in (
        "https://user:pw@litellm.example/v1",
        "litellm:4000",
        "file:///etc/passwd",
        "http://a b",
    ):
        with pytest.raises(
            ValueError,
            match="The address of the model server is a plain address without credentials",
        ):
            AgentConfig(**{**settings, "ext_gateway": address})
    with pytest.raises(ValueError, match="ext_secret is the NAME of a stored secret"):
        AgentConfig(**{**settings, "ext_secret": "sk-litellm-thekeyitself"})


@pytest.mark.parametrize(
    ("settings", "provider"),
    [(GATEWAY_OPEN, "openai-compatible"), (GATEWAY_CLAUDE, "anthropic-bearer")],
)
def test_a_provider_that_needs_a_gateway_says_so_at_publish_and_a_draft_may_still_lack_it(
    settings: dict[str, Any], provider: str
) -> None:
    lacking = {**settings, "ext_gateway": None}
    assert AgentConfig(**lacking).ext_gateway is None  # a draft may be unfinished
    assert runtimes.runtime_problems(lacking) == []
    assert runtimes.runtime_problems(lacking, complete=True) == [
        f"The provider {provider} needs the address of the model server: set the Model server (gateway)"
    ]


def test_the_compatible_provider_needs_a_model_and_a_secret_at_publish() -> None:
    assert runtimes.runtime_problems({**GATEWAY_OPEN, "model": None}, complete=True) == [
        "The provider openai-compatible needs the name of the model at the gateway, such as ai-hub/model-name"
    ]
    assert runtimes.runtime_problems({**GATEWAY_OPEN, "ext_secret": None}, complete=True) == [
        "Name the secret that holds the model key"
    ]
    assert runtimes.runtime_problems({**GATEWAY_CLAUDE, "ext_secret": None}, complete=True) == [
        "Name the secret that holds the model key"
    ]


def test_the_new_providers_are_the_providers_of_their_runtime_and_the_other_runtime_refuses_them() -> (
    None
):
    assert runtimes.PROVIDERS["opencode"]["openai-compatible"] == "OPENARTIFACT_GATEWAY_KEY"
    assert runtimes.PROVIDERS["claude_code"] == {
        "anthropic": "ANTHROPIC_API_KEY",
        "anthropic-bearer": "ANTHROPIC_AUTH_TOKEN",
    }
    with pytest.raises(
        ValueError, match="The provider openai-compatible is not available for Claude Code"
    ):
        AgentConfig(**{**GATEWAY_CLAUDE, "ext_provider": "openai-compatible"})
    with pytest.raises(
        ValueError, match="The provider anthropic-bearer is not available for OpenCode"
    ):
        AgentConfig(**{**GATEWAY_OPEN, "ext_provider": "anthropic-bearer"})


def test_a_gateway_provider_needs_no_free_model_and_is_never_keyless() -> None:
    assert not runtimes.is_keyless("opencode", "openai-compatible", "opencode/x-free")
    assert not runtimes.is_keyless("claude_code", "anthropic-bearer", None)


# ── the API ─────────────────────────────────────────────────────────


def test_a_gateway_agent_is_saved_published_and_frozen_and_an_unfinished_one_is_refused_with_the_reason(
    api: TestClient,
) -> None:
    saved, agent = _draft(api, **{**GATEWAY_OPEN, "ext_gateway": None})
    assert saved.status_code == 200
    assert saved.json()["problems"] == [
        "The provider openai-compatible needs the address of the model server: set the Model server (gateway)"
    ]
    refused = api.post(f"/api/agents/{agent['id']}/publish")
    assert refused.status_code == 422
    assert "The provider openai-compatible needs the address of the model server" in refused.text
    bad = api.put(
        f"/api/agents/{agent['id']}/draft",
        json={"user_prompt": "Do it", **GATEWAY_OPEN, "ext_gateway": "https://u:p@litellm/v1"},
    )
    assert bad.status_code == 422 and "plain address without credentials" in bad.text
    done = api.put(
        f"/api/agents/{agent['id']}/draft", json={"user_prompt": "Do it", **GATEWAY_OPEN}
    )
    assert done.status_code == 200 and done.json()["problems"] == []
    assert api.post(f"/api/agents/{agent['id']}/publish").status_code == 200
    config = api.get(f"/api/agents/{agent['id']}/versions/1").json()["config"]
    assert (
        config["ext_provider"],
        config["ext_gateway"],
        config["model"],
        config["ext_secret"],
    ) == (
        "openai-compatible",
        "http://litellm:4000/v1",
        "ai-hub/deepseek-v4-flash-sovereign",
        "LITELLM_KEY",  # the NAME of the secret, never the key
    )


def test_saving_a_draft_with_a_setting_that_does_not_apply_is_a_422_with_the_reason(
    api: TestClient,
) -> None:
    saved, _ = _draft(api, **{**CLAUDE, "max_iterations": 3})
    assert saved.status_code == 422
    assert (
        "max_iterations is a setting of the internal runtime and does not apply to Claude Code"
        in saved.text
    )


def test_the_branch_is_saved_with_the_draft_and_a_name_that_is_none_is_a_422_with_the_rule(
    api: TestClient,
) -> None:
    saved, agent = _draft(api, **{**CLAUDE, "branch": "${card.slug}"})
    assert saved.status_code == 200 and saved.json()["draft"]["branch"] == "${card.slug}"

    def put(**fields: Any) -> Any:
        return api.put(f"/api/agents/{agent['id']}/draft", json={"user_prompt": "Do it", **fields})

    refused = put(**{**CLAUDE, "branch": "a b"})
    assert refused.status_code == 422 and f"The branch is {NAME_RULE}" in refused.text
    internal = put(branch="export-csv")
    assert internal.status_code == 422
    assert "branch is a setting of the external runtimes: leave it empty" in internal.text
    done = put(**{**CLAUDE, "branch": "export-csv", "branch_missing": "fail"})
    assert done.status_code == 200 and done.json()["problems"] == []
    assert done.json()["draft"]["branch_missing"] == "fail"
    assert put(**{**CLAUDE, "branch_missing": "maybe"}).status_code == 422
    internal = put(branch_missing="fail")
    assert internal.status_code == 422
    assert "branch_missing is a setting of the external runtimes" in internal.text
    done = put(**{**CLAUDE, "branch": "export-csv", "branch_missing": "fail"})
    api.post(f"/api/agents/{agent['id']}/publish")
    version = api.get(f"/api/agents/{agent['id']}/versions/1").json()
    assert version["config"]["branch"] == "export-csv"
    assert version["config"]["branch_missing"] == "fail"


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
    # ADR-116, update of 2026-12-13: the form of the key at a gateway is a provider, and a provider says whether it needs the gateway
    assert [
        (p["key"], p["key_variable"], p["keyless"], p["needs_gateway"])
        for p in kinds["claude_code"]["providers"]
    ] == [
        ("anthropic", "ANTHROPIC_API_KEY", False, False),
        ("anthropic-bearer", "ANTHROPIC_AUTH_TOKEN", False, True),
    ]
    opencode = {p["key"]: p for p in kinds["opencode"]["providers"]}
    assert list(opencode) == ["opencode", "openrouter", "anthropic", "openai", "openai-compatible"]
    assert (
        opencode["opencode"]["keyless"] is True
        and opencode["openrouter"]["key_variable"] == "OPENROUTER_API_KEY"
    )
    assert opencode["openai-compatible"]["key_variable"] == "OPENARTIFACT_GATEWAY_KEY"
    assert [key for key, p in opencode.items() if p["needs_gateway"]] == ["openai-compatible"]
    assert opencode["openai-compatible"]["models"] == []  # the names are the gateway's own
    assert "opencode/deepseek-v4.1-flash-free" in opencode["opencode"]["models"]
    assert kinds["claude_code"]["providers"][0]["models"][:3] == ["sonnet", "opus", "haiku"]


@pytest.fixture
def llm() -> Iterator[FakeLlm]:
    with fake_llm() as server:
        yield server


def test_a_claude_code_agent_with_a_provider_of_the_application_is_published_only_when_the_provider_offers_the_anthropic_interface(
    api: TestClient, llm: FakeLlm
) -> None:
    """ADR-184, increment 5, through the API and the database: a provider is a record with the interfaces it states, and Claude Code needs the second one."""
    openai_only = make_provider(api, llm, name="Only OpenAI chat", is_default=False)
    both = make_provider(
        api,
        llm,
        name="Gateway",
        is_default=False,
        interfaces={"anthropic_messages": {"base_url": llm.base(), "key_header": "x-api-key"}},
    )
    fields = {"runtime": "claude_code", "model": "small", "push": False}
    saved, agent = _draft(api, **fields, provider_id=openai_only["id"])
    assert saved.status_code == 200  # a draft may be unfinished, and the settings need no record
    refused = api.post(f"/api/agents/{agent['id']}/publish")
    assert refused.status_code == 422
    assert refused.json()["detail"] == (
        'Claude Code speaks the Anthropic Messages interface, which the provider "Only OpenAI chat" does not offer: '
        "add it to the provider, or choose another provider"
    )
    mixed = api.put(
        f"/api/agents/{agent['id']}/draft",
        json={
            "user_prompt": "Do it",
            **fields,
            "provider_id": both["id"],
            "ext_provider": "anthropic",
        },
    )
    assert (
        mixed.status_code == 422 and "ext_provider is a setting of an own connection" in mixed.text
    )
    done = api.put(
        f"/api/agents/{agent['id']}/draft",
        json={"user_prompt": "Do it", **fields, "provider_id": both["id"]},
    )
    assert done.status_code == 200 and done.json()["problems"] == []
    assert api.post(f"/api/agents/{agent['id']}/publish").status_code == 200
    config = api.get(f"/api/agents/{agent['id']}/versions/1").json()["config"]
    assert (config["runtime"], config["provider_id"], config["model"]) == (
        "claude_code",
        both["id"],
        "small",
    )
    assert [config[key] for key in runtimes.OWN_CONNECTION] == [None] * 3


def test_the_catalog_answer_names_the_interface_and_the_model_source_of_each_runtime(
    api: TestClient,
) -> None:
    """The editor's Model source (ADR-184, 5.2) reads these two keys from the answer of the API, not from the registry: a response model that leaves them out
    would hide the choice of a maintained provider without any error."""
    found = api.get("/api/agents/runtime-catalog")
    assert found.status_code == 200, found.text
    kinds = {kind["key"]: kind for kind in found.json()["runtimes"]}
    assert {key: (kind["interface"], kind["maintained"]) for key, kind in kinds.items()} == {
        "internal": ("openai_chat", False),
        "claude_code": (
            "anthropic_messages",
            True,
        ),  # ADR-184, increment 5: Claude Code uses a maintained provider through the relay too
        "opencode": ("openai_chat", True),
    }
