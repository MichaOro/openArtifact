"""The GitHub MCP node: an agent works with GitHub through GitHub's MCP server, held to reading unless the node allows writes."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from openartifact.agents import tools
from openartifact.agents.tools import ToolContext, open_toolbox, secret_names
from tests.mcp_support import CALLS, READONLY_HEADERS, TOKEN, mcp_server


@pytest.fixture(scope="module")
def endpoint() -> Iterator[str]:
    with mcp_server() as url:
        yield url


def _frozen(**config: Any) -> dict[str, Any]:
    return {
        "kind": "github_tool",
        "name": "Hub",
        "tool_name": "",
        "config": {"secret": "GH", **config},
    }


def _context() -> ToolContext:
    return ToolContext(secrets={"GH": TOKEN}, allow_private_networks=True)


async def test_the_node_reads_only_by_default_and_asks_the_server_to_hold_it_to_reading(
    endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tools, "GITHUB_MCP_URL", endpoint)
    READONLY_HEADERS.clear()
    async with open_toolbox([_frozen()], _context()) as box:
        names = [s["function"]["name"] for s in box.schemas()]
    assert names == ["get_issue", "list_issues", "explode"], (
        "the tool that changes something is left out"
    )
    assert READONLY_HEADERS and set(READONLY_HEADERS) == {"true"}


async def test_with_allow_writes_every_tool_is_offered_and_the_server_is_not_held_to_reading(
    endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tools, "GITHUB_MCP_URL", endpoint)
    READONLY_HEADERS.clear()
    async with open_toolbox([_frozen(allow_write=True)], _context()) as box:
        names = [s["function"]["name"] for s in box.schemas()]
        made = await box.call("c1", "create_issue", '{"title": "x"}')
    assert "create_issue" in names
    assert made.result == "Created #3" and ("create_issue", {"title": "x"}) in CALLS
    assert READONLY_HEADERS == []


def test_the_credential_of_the_node_is_a_secret_the_run_resolves() -> None:
    assert secret_names([_frozen()]) == ["GH"]


async def test_tools_to_include_selected_offers_only_the_named_tools_and_says_what_the_server_lacks(
    endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tools, "GITHUB_MCP_URL", endpoint)
    frozen = _frozen(tools_mode="selected", tool_names="get_issue\nnot_there\nlist_issues")
    async with open_toolbox([frozen], _context()) as box:
        names = [s["function"]["name"] for s in box.schemas()]
        notes = box.notes
    assert names == ["get_issue", "list_issues"], "only what was named, in the server's order"
    assert notes == ["Tool Hub: the server has no tool named not_there"], "not silent"


async def test_all_except_leaves_the_named_tools_out(
    endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tools, "GITHUB_MCP_URL", endpoint)
    frozen = _frozen(tools_mode="all_except", tool_names="explode")
    async with open_toolbox([frozen], _context()) as box:
        names = [s["function"]["name"] for s in box.schemas()]
    assert names == [
        "get_issue",
        "list_issues",
    ]  # explode is out, create_issue is held back by the read-only connection


async def test_the_selection_works_on_top_of_the_read_only_hold(
    endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tool the server announces as changing something stays out while Allow writes is off, even when it is named."""
    monkeypatch.setattr(tools, "GITHUB_MCP_URL", endpoint)
    named = _frozen(tools_mode="selected", tool_names="get_issue\ncreate_issue")
    async with open_toolbox([named], _context()) as box:
        assert [s["function"]["name"] for s in box.schemas()] == ["get_issue"]
        assert box.notes == [
            "Tool Hub: create_issue not offered (it changes something and Allow writes is off)"
        ]
    with_writes = _frozen(
        tools_mode="selected", tool_names="get_issue\ncreate_issue", allow_write=True
    )
    async with open_toolbox([with_writes], _context()) as box:
        assert [s["function"]["name"] for s in box.schemas()] == ["get_issue", "create_issue"]
        assert box.notes == []


async def test_a_node_that_names_nothing_offers_all_as_before(
    endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tools, "GITHUB_MCP_URL", endpoint)
    async with open_toolbox([_frozen(tools_mode="selected", tool_names="")], _context()) as box:
        assert not box, "selected with an empty list offers nothing (as the MCP Client does)"
    async with open_toolbox([_frozen()], _context()) as box:
        assert len(box.schemas()) == 3


@pytest.fixture(scope="module")
def github_endpoint() -> Iterator[str]:
    with mcp_server(github=True) as url:
        yield url


async def _run(
    endpoint: str, monkeypatch: pytest.MonkeyPatch, name: str, arguments: str, **config: Any
) -> str:
    monkeypatch.setattr(tools, "GITHUB_MCP_URL", endpoint)
    async with open_toolbox([_frozen(**config)], _context()) as box:
        return (await box.call("c1", name, arguments)).result


async def test_a_repository_written_as_owner_slash_name_reaches_the_server_split(
    github_endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    CALLS.clear()
    answer = await _run(
        github_endpoint,
        monkeypatch,
        "get_file_contents",
        '{"owner": "MichaOro/openArtifact", "repo": "", "path": "a.md"}',
    )
    assert answer == "Read as owner MichaOro, repo openArtifact.\nMichaOro/openArtifact:a.md"
    assert CALLS == [
        ("get_file_contents", {"owner": "MichaOro", "repo": "openArtifact", "path": "a.md"})
    ]


async def test_only_a_name_takes_the_owner_of_the_token_even_when_the_node_does_not_offer_get_me(
    github_endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    CALLS.clear()
    answer = await _run(
        github_endpoint,
        monkeypatch,
        "get_file_contents",
        '{"repo": "openArtifact", "path": "a.md"}',
        tools_mode="selected",
        tool_names="get_file_contents",
    )
    assert answer.startswith("Read as owner octo (the owner of the token), repo openArtifact.\n")
    assert [c[0] for c in CALLS] == ["get_me", "get_file_contents"]


async def test_a_repository_the_server_does_not_know_is_one_sentence_not_an_exception(
    github_endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer = await _run(
        github_endpoint,
        monkeypatch,
        "get_file_contents",
        '{"owner": "MichaOro", "repo": "nothing", "path": "a.md"}',
    )
    assert answer.startswith(
        "The repository MichaOro/nothing was not found, or the token cannot see it."
    )


def _card_context(**card: str) -> ToolContext:
    from openartifact.engine.context import RunContext, RunView

    return ToolContext(
        secrets={"GH": TOKEN},
        allow_private_networks=True,
        view=RunView(RunContext.initial(card)),
    )


async def test_a_node_that_holds_a_repository_hides_owner_and_repo_and_sends_its_own(
    github_endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tools, "GITHUB_MCP_URL", github_endpoint)
    frozen = _frozen(
        repository="${card.repository}",
        tools_mode="selected",
        tool_names="get_file_contents\nsearch_code",
    )
    context = _card_context(repository="MichaOro/openArtifact")
    CALLS.clear()
    async with open_toolbox([frozen], context) as box:
        schemas = {s["function"]["name"]: s["function"] for s in box.schemas()}
        read = await box.call(
            "c1", "get_file_contents", '{"owner": "someone", "repo": "else", "path": "a.md"}'
        )
        found = await box.call("c2", "search_code", '{"query": "needle repo:other/x"}')
    assert list(schemas["get_file_contents"]["parameters"]["properties"]) == ["path"]
    assert schemas["get_file_contents"]["description"].endswith(
        "This node works on the repository MichaOro/openArtifact only."
    )
    assert read.result == "MichaOro/openArtifact:a.md"
    assert found.result == "code for needle repo:MichaOro/openArtifact"
    assert CALLS == [
        ("get_file_contents", {"owner": "MichaOro", "repo": "openArtifact", "path": "a.md"}),
        ("search_code", {"query": "needle repo:MichaOro/openArtifact"}),
    ]


async def test_a_card_without_the_field_leaves_the_node_bound_and_the_step_says_why(
    github_endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tools, "GITHUB_MCP_URL", github_endpoint)
    frozen = _frozen(
        repository="${card.repository}", tools_mode="selected", tool_names="get_file_contents"
    )
    CALLS.clear()
    async with open_toolbox([frozen], _card_context(title="x")) as box:
        answer = await box.call("c1", "get_file_contents", '{"path": "a.md"}')
        notes = box.notes
    assert answer.result.startswith(
        "The repository of this node comes from the card and could not be read"
    )
    assert not answer.error and not CALLS, "an answer to act on, no call, no failed step"
    assert len(notes) == 1 and notes[0].startswith(
        "Tool Hub: The repository of this node comes from the card"
    )


async def test_two_runs_with_one_token_share_the_search_budget_and_the_node_sets_the_numbers(
    github_endpoint: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openartifact.agents import github_scope

    monkeypatch.setattr(tools, "GITHUB_MCP_URL", github_endpoint)
    monkeypatch.setattr(github_scope, "BUDGET", github_scope.Budget(lambda: 1000.0))
    frozen = _frozen(
        tools_mode="selected",
        tool_names="search_code\nsearch_repositories",
        search_code_per_minute=2,
    )
    CALLS.clear()
    answers = []
    for _run_of_the_agent in range(2):  # a toolbox is opened for every run
        async with open_toolbox([frozen], _context()) as box:
            answers.append((await box.call("c", "search_code", '{"query": "x"}')).result)
    async with open_toolbox([frozen], _context()) as box:
        third = await box.call("c", "search_code", '{"query": "x"}')
        other = await box.call("c", "search_repositories", '{"query": "x"}')
    assert answers == ["code for x", "code for x"]
    assert third.result == (
        "Search budget used up, available again in 60 s. Do not repeat this call now: use other tools (for example read files directly) or continue with other work."
    )
    assert not third.error, "an answer to act on, not a failed call"
    assert other.result == "repositories for x", "the other searches count apart"
    assert [c[0] for c in CALLS] == ["search_code", "search_code", "search_repositories"]
