"""What the GitHub MCP node does with the arguments of the model and the answers of GitHub: the reading of owner and repository, the
repository a node binds, the budget of searches (ADR-165). The pieces are plain functions and a small class with a clock of its own, so
these tests wait for nothing."""

from __future__ import annotations

import pytest

from openartifact.agents.github_scope import Reading, read_repository


@pytest.mark.parametrize(
    ("owner", "repo", "expected"),
    [
        # written right: untouched, no note
        ("MichaOro", "openArtifact", Reading("MichaOro", "openArtifact", False)),
        ("  MichaOro ", " openArtifact\n", Reading("MichaOro", "openArtifact", False)),
        # owner/repo in the owner
        ("MichaOro/openArtifact", "", Reading("MichaOro", "openArtifact", True)),
        ("MichaOro/openArtifact", None, Reading("MichaOro", "openArtifact", True)),
        ("MichaOro/openArtifact", "openArtifact", Reading("MichaOro", "openArtifact", True)),
        # the repository argument says another name: it is what the model asked for
        ("MichaOro/openArtifact", "other", Reading("MichaOro", "other", True)),
        # owner/repo in the repo
        (None, "MichaOro/openArtifact", Reading("MichaOro", "openArtifact", True)),
        ("", "MichaOro/openArtifact", Reading("MichaOro", "openArtifact", True)),
        ("MichaOro", "MichaOro/openArtifact", Reading("MichaOro", "openArtifact", True)),
        ("someone", "MichaOro/openArtifact", Reading("MichaOro", "openArtifact", True)),
        # an address
        (
            "https://github.com/MichaOro/openArtifact",
            "",
            Reading("MichaOro", "openArtifact", True),
        ),
        (
            "https://github.com/MichaOro/openArtifact.git",
            None,
            Reading("MichaOro", "openArtifact", True),
        ),
        (
            "https://github.com/MichaOro/openArtifact/",
            "",
            Reading("MichaOro", "openArtifact", True),
        ),
        (
            "http://www.github.com/MichaOro/openArtifact/tree/main/src?x=1#top",
            "",
            Reading("MichaOro", "openArtifact", True),
        ),
        ("github.com/MichaOro/openArtifact", "", Reading("MichaOro", "openArtifact", True)),
        ("git@github.com:MichaOro/openArtifact.git", "", Reading("MichaOro", "openArtifact", True)),
        ("", "https://github.com/MichaOro/openArtifact", Reading("MichaOro", "openArtifact", True)),
        ("MichaOro", "openArtifact.git", Reading("MichaOro", "openArtifact", True)),
        # only a name: the owner is the token's user, asked later (empty here)
        (None, "openArtifact", Reading("", "openArtifact", True)),
        ("", "openArtifact", Reading("", "openArtifact", True)),
        # nothing to read: left to the server, which says what is missing
        ("MichaOro", "", Reading("MichaOro", "", False)),
        (None, None, Reading("", "", False)),
    ],
)
def test_the_owner_and_the_repository_are_read_from_what_an_agent_writes(
    owner: object, repo: object, expected: Reading
) -> None:
    assert read_repository(owner, repo) == expected


@pytest.mark.parametrize(
    ("owner", "repo", "match"),
    [
        ("https://example.com/MichaOro/openArtifact", "", "example.com"),
        ("", "https://gitlab.com/MichaOro/openArtifact", "gitlab.com"),
        ("Micha Oro", "openArtifact", "Micha Oro"),
        ("MichaOro", "open Artifact", "open Artifact"),
        ("MichaOro", "..", r"\.\."),
        ("MichaOro/open Artifact", "", "open Artifact"),
    ],
)
def test_what_is_no_repository_is_said_in_a_sentence_not_sent(
    owner: str, repo: str, match: str
) -> None:
    said = read_repository(owner, repo)
    assert isinstance(said, str)
    assert "MichaOro/openArtifact" in said, "the sentence shows the form that works"
    import re

    assert re.search(match, said), said


# ── the tool that reads owner and repository before the call ──────────────────────────────────────────────────────

from collections.abc import Mapping  # noqa: E402
from typing import Any  # noqa: E402

from openartifact.agents.github_scope import GithubTool, Login  # noqa: E402

FILE_NOT_FOUND = (
    "Error: failed to get file contents: GET https://api.github.com/repos/MichaOro/nothing/contents/README.md: "
    "404 Not Found []"
)


class Server:
    """A stand-in for the connection: what the tool calls, and what `ask` (the calls the model never sees) answers."""

    def __init__(self, **answers: str) -> None:
        self.answers = answers
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.asked: list[tuple[str, dict[str, Any]]] = []

    async def call(self, name: str, arguments: Mapping[str, Any]) -> str:
        self.calls.append((name, dict(arguments)))
        return self.answers.get(name, "the answer")

    async def ask(self, name: str, arguments: Mapping[str, Any]) -> str:
        self.asked.append((name, dict(arguments)))
        return self.answers.get(f"hidden:{name}", "Error: the tool is not there")


def _tool(server: Server, name: str = "get_file_contents", **more: Any) -> GithubTool:
    return GithubTool(name, server.call, server.ask, takes_repository=True, **more)


async def test_a_call_written_right_is_sent_as_it_is_without_a_note() -> None:
    server = Server()
    answer = await _tool(server).run({"owner": "MichaOro", "repo": "openArtifact", "path": "a.md"})
    assert answer == "the answer"
    assert server.calls == [
        ("get_file_contents", {"owner": "MichaOro", "repo": "openArtifact", "path": "a.md"})
    ]


async def test_owner_and_repo_in_the_owner_are_split_and_the_answer_says_so() -> None:
    server = Server()
    answer = await _tool(server).run({"owner": "MichaOro/openArtifact", "path": "a.md"})
    assert server.calls == [
        ("get_file_contents", {"owner": "MichaOro", "repo": "openArtifact", "path": "a.md"})
    ]
    assert answer == "Read as owner MichaOro, repo openArtifact.\nthe answer"


async def test_only_a_name_takes_the_owner_of_the_token_asked_once_for_the_run() -> None:
    server = Server(**{"hidden:get_me": '{"login": "MichaOro", "id": 7}'})
    tool = _tool(server)
    first = await tool.run({"repo": "openArtifact", "path": "a.md"})
    second = await tool.run({"repo": "openArtifact", "path": "b.md"})
    assert [c[1]["owner"] for c in server.calls] == ["MichaOro", "MichaOro"]
    assert server.asked == [("get_me", {})], "kept for the run: asked once"
    note = "Read as owner MichaOro (the owner of the token), repo openArtifact.\nthe answer"
    assert first == second == note


async def test_the_tools_of_one_run_share_the_login_and_another_run_asks_again() -> None:
    answers = {"hidden:get_me": '{"login": "MichaOro"}'}
    one, two = Server(**answers), Server(**answers)
    login = Login(one.ask)
    await _tool(one, login=login).run({"repo": "openArtifact"})
    await _tool(one, "list_issues", login=login).run({"repo": "openArtifact"})
    await _tool(two, login=Login(two.ask)).run({"repo": "openArtifact"})
    assert one.asked == two.asked == [("get_me", {})]


async def test_an_owner_that_cannot_be_found_is_said_and_nothing_is_sent() -> None:
    server = Server()  # get_me is not there
    answer = await _tool(server).run({"repo": "openArtifact"})
    assert not server.calls
    assert "owner" in answer and "MichaOro/openArtifact" in answer
    assert not answer.startswith("Error:"), "a sentence to act on, not a failed call"


async def test_what_is_no_repository_is_answered_without_a_call() -> None:
    server = Server()
    answer = await _tool(server).run({"owner": "https://example.com/a/b"})
    assert not server.calls and not server.asked
    assert "example.com is not a github.com address" in answer


async def test_the_note_of_a_corrected_call_follows_an_error_so_that_it_still_is_one() -> None:
    server = Server(get_file_contents="Error: something else went wrong")
    answer = await _tool(server).run({"owner": "MichaOro/openArtifact"})
    assert answer == "Error: something else went wrong\nRead as owner MichaOro, repo openArtifact."


async def test_a_repository_that_is_not_there_is_one_sentence() -> None:
    server = Server(
        get_file_contents=FILE_NOT_FOUND,
        **{
            "hidden:list_branches": "Error: failed to list branches: GET .../branches: 404 Not Found []"
        },
    )
    answer = await _tool(server).run({"owner": "MichaOro", "repo": "nothing", "path": "README.md"})
    assert answer == (
        "The repository MichaOro/nothing was not found, or the token cannot see it. "
        "Check the name and say in your answer that it could not be read."
    )
    assert server.asked == [
        ("list_branches", {"owner": "MichaOro", "repo": "nothing", "perPage": 1})
    ]


async def test_a_file_that_is_not_there_is_not_taken_for_a_repository_that_is_not_there() -> None:
    server = Server(
        get_file_contents=FILE_NOT_FOUND, **{"hidden:list_branches": '[{"name": "main"}]'}
    )
    answer = await _tool(server).run({"owner": "MichaOro", "repo": "openArtifact", "path": "x"})
    assert answer == FILE_NOT_FOUND, "the repository is there: GitHub's own answer stands"


async def test_when_the_probe_fails_in_another_way_the_answer_of_the_tool_stands() -> None:
    server = Server(
        get_file_contents=FILE_NOT_FOUND,
        **{"hidden:list_branches": "Error: the call failed (timeout)"},
    )
    answer = await _tool(server).run({"owner": "MichaOro", "repo": "nothing", "path": "x"})
    assert answer == FILE_NOT_FOUND


async def test_a_tool_without_owner_and_repo_is_passed_on_untouched() -> None:
    server = Server()
    tool = GithubTool("get_me", server.call, server.ask, takes_repository=False)
    answer = await tool.run({"owner": "MichaOro/openArtifact"})
    assert answer == "the answer"
    assert server.calls == [("get_me", {"owner": "MichaOro/openArtifact"})]


# ── a repository the node holds ───────────────────────────────────────────────────────────────────────────────────

from openartifact.agents.github_scope import (  # noqa: E402
    Bound,
    bound_repository,
    narrow_query,
    offered_schema,
)
from openartifact.engine.context import ContextError  # noqa: E402

CARD = {"repository": "MichaOro/openArtifact", "name": "openArtifact", "empty": ""}


def _render(text: str) -> str:
    """What ``RunView.render`` does for the card references of a setting, for these tests."""
    out = text
    for key, value in CARD.items():
        out = out.replace("${card." + key + "}", str(value))
    if "${card." in out:
        raise ContextError(f"{out}: the artifact has no such field")
    return out


@pytest.mark.parametrize(
    ("owner", "repository", "expected"),
    [
        ("", "", None),
        ("", "MichaOro/openArtifact", Bound("MichaOro", "openArtifact")),
        ("", "${card.repository}", Bound("MichaOro", "openArtifact")),
        ("MichaOro", "${card.name}", Bound("MichaOro", "openArtifact")),
        ("", "${card.name}", Bound("", "openArtifact")),
        ("", "https://github.com/MichaOro/openArtifact.git", Bound("MichaOro", "openArtifact")),
    ],
)
def test_the_repository_of_the_node_is_read_with_the_card_of_the_run(
    owner: str, repository: str, expected: Bound | None
) -> None:
    assert bound_repository({"owner": owner, "repository": repository}, _render) == expected


@pytest.mark.parametrize(
    ("config", "words"),
    [
        ({"repository": "${card.nothing}"}, ("could not be read", "no such field")),
        ({"repository": "${card.empty}"}, ("is empty on this card",)),
        ({"owner": "MichaOro"}, ("no repository",)),
        ({"repository": "https://example.com/a/b"}, ("example.com",)),
    ],
)
def test_a_repository_that_cannot_be_used_stays_bound_and_says_why(
    config: dict[str, str], words: tuple[str, ...]
) -> None:
    bound = bound_repository(config, _render)
    assert isinstance(bound, Bound) and bound.problem
    for word in words:
        assert word in bound.problem


async def test_a_bound_node_sends_its_repository_whatever_the_model_passes() -> None:
    server = Server()
    tool = _tool(server, fixed=Bound("MichaOro", "openArtifact"))
    answer = await tool.run({"owner": "someone", "repo": "else", "path": "a.md"})
    assert server.calls == [
        ("get_file_contents", {"owner": "MichaOro", "repo": "openArtifact", "path": "a.md"})
    ]
    assert answer == "the answer", "nothing was corrected: the model never saw these parameters"


async def test_a_bound_node_without_an_owner_takes_the_owner_of_the_token() -> None:
    server = Server(**{"hidden:get_me": '{"login": "octo"}'})
    await _tool(server, fixed=Bound("", "openArtifact")).run({"path": "a.md"})
    assert server.calls == [
        ("get_file_contents", {"owner": "octo", "repo": "openArtifact", "path": "a.md"})
    ]


async def test_a_bound_node_that_has_no_usable_repository_answers_and_calls_nothing() -> None:
    server = Server()
    bound = Bound("", "", "The repository of this node is empty on this card (x).")
    answer = await _tool(server, fixed=bound).run({"path": "a.md"})
    assert answer == "The repository of this node is empty on this card (x)."
    assert not server.calls and not server.asked


def test_a_search_query_is_narrowed_to_the_repository() -> None:
    assert (
        narrow_query("class Foo", "MichaOro", "openArtifact")
        == "class Foo repo:MichaOro/openArtifact"
    )
    assert (
        narrow_query(
            "class Foo repo:other/x org:big user:me -repo:no/pe", "MichaOro", "openArtifact"
        )
        == "class Foo -repo:no/pe repo:MichaOro/openArtifact"
    ), "a place the model names is replaced, an exclusion is kept"
    assert narrow_query("", "MichaOro", "openArtifact") == "repo:MichaOro/openArtifact"


@pytest.mark.parametrize(
    "name", ["search_code", "search_issues", "search_pull_requests", "search_commits"]
)
async def test_a_bound_search_is_narrowed_even_without_owner_and_repo_parameters(name: str) -> None:
    server = Server()
    tool = GithubTool(
        name,
        server.call,
        server.ask,
        takes_repository=False,
        fixed=Bound("MichaOro", "openArtifact"),
    )
    await tool.run({"query": "class Foo repo:other/x"})
    assert server.calls == [(name, {"query": "class Foo repo:MichaOro/openArtifact"})]


async def test_a_search_that_looks_for_repositories_is_left_as_it_is() -> None:
    server = Server()
    tool = GithubTool(
        "search_repositories",
        server.call,
        server.ask,
        takes_repository=False,
        fixed=Bound("MichaOro", "openArtifact"),
    )
    await tool.run({"query": "topic:x"})
    assert server.calls == [("search_repositories", {"query": "topic:x"})]


SCHEMA = {
    "type": "object",
    "properties": {
        "owner": {"type": "string", "description": "Repository owner"},
        "repo": {"type": "string", "description": "Repository name"},
        "path": {"type": "string"},
    },
    "required": ["owner", "repo"],
}


def test_a_bound_node_takes_owner_and_repo_out_of_what_the_model_is_told() -> None:
    schema, description = offered_schema(
        SCHEMA, "Read a file.", Bound("MichaOro", "openArtifact"), takes_repository=True
    )
    assert list(schema["properties"]) == ["path"]
    assert schema["required"] == []
    assert (
        description
        == "Read a file.\n\nThis node works on the repository MichaOro/openArtifact only."
    )
    assert "owner" in SCHEMA["properties"], "the server's own schema is not changed"


def test_a_node_without_a_repository_lets_the_owner_be_left_out_and_says_what_may_stand_there() -> (
    None
):
    schema, description = offered_schema(SCHEMA, "Read a file.", None, takes_repository=True)
    assert list(schema["properties"]) == ["owner", "repo", "path"]
    assert schema["required"] == ["repo"]
    assert "owner/repo" in schema["properties"]["owner"]["description"]
    assert schema["properties"]["owner"]["description"].startswith("Repository owner")
    assert description == "Read a file."


def test_a_tool_without_the_repository_parameters_keeps_its_schema() -> None:
    schema, description = offered_schema(
        {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
        "Search.",
        None,
        takes_repository=False,
    )
    assert schema["required"] == ["query"] and description == "Search."


def test_a_bound_search_without_the_parameters_says_where_it_looks() -> None:
    _, description = offered_schema(
        {"type": "object", "properties": {"query": {"type": "string"}}},
        "Search code.",
        Bound("MichaOro", "openArtifact"),
        takes_repository=False,
        scoped=True,
    )
    assert description.endswith("This node works on the repository MichaOro/openArtifact only.")


# ── the budget of searches ────────────────────────────────────────────────────────────────────────────────────────

from openartifact.agents.github_scope import Budget, Limits, token_key, wait_of  # noqa: E402


class Clock:
    """A clock the test moves by hand: the budget never sleeps."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_the_seventh_call_of_a_minute_has_to_wait_for_the_first_to_leave_the_window() -> None:
    clock = Clock()
    budget = Budget(clock)
    waits = []
    for _ in range(6):
        waits.append(budget.take("t", "code", 6))
        clock.now += 1
    assert waits == [0] * 6
    assert budget.take("t", "code", 6) == 54, "the first call was 6 s ago: 60 - 6"
    assert budget.take("t", "code", 6) == 54, "a refused call is not counted and moves nothing"


def test_the_window_slides_one_call_at_a_time() -> None:
    clock = Clock()
    budget = Budget(clock)
    for _ in range(3):
        assert budget.take("t", "code", 3) == 0
        clock.now += 10
    clock.now += 29  # the first call is 59 s old
    assert budget.take("t", "code", 3) == 1
    clock.now += 1  # now it is 60 s old: its place is free
    assert budget.take("t", "code", 3) == 0
    assert budget.take("t", "code", 3) > 0


def test_two_tokens_and_two_groups_have_a_budget_each() -> None:
    budget = Budget(Clock())
    assert budget.take("one", "code", 1) == 0
    assert budget.take("one", "code", 1) > 0
    assert budget.take("two", "code", 1) == 0, "another token"
    assert budget.take("one", "search", 1) == 0, "another group"


def test_a_lower_limit_waits_until_enough_calls_have_left_the_window() -> None:
    clock = Clock()
    budget = Budget(clock)
    for _ in range(4):  # at 0, 5, 10 and 15 s
        assert budget.take("t", "search", 20) == 0
        clock.now += 5
    # it is 20 s; a limit of 2 needs the calls at 0, 5 and 10 s gone: the one at 10 s leaves in 10 + 60 - 20 s
    assert budget.take("t", "search", 2) == 50


def test_a_group_that_github_closed_stays_closed_for_the_time_it_named() -> None:
    clock = Clock()
    budget = Budget(clock)
    budget.close("t", "code", 38)
    assert budget.take("t", "code", 6) == 38
    clock.now += 37.5
    assert budget.take("t", "code", 6) == 1, "a part of a second counts as a second"
    clock.now += 0.5
    assert budget.take("t", "code", 6) == 0
    assert budget.take("t", "search", 20) == 0, "the other group was not closed"


def test_the_key_of_a_token_is_not_the_token() -> None:
    assert token_key("ghp_secret") == token_key("ghp_secret") != token_key("ghp_other")
    assert "secret" not in token_key("ghp_secret")
    assert token_key(None) == token_key("")


@pytest.mark.parametrize(
    ("text", "seconds"),
    [
        ("Error: GitHub API rate limit exceeded. Retry after 27-46s", 46),
        ("Error: rate limit exceeded, retry after 12s", 12),
        ("Error: You have exceeded a secondary rate limit.", 60),
        ("Error: failed to search: 403 API rate limit exceeded [retry after 7 s]", 7),
    ],
)
def test_the_rate_limit_answer_of_github_names_its_wait(text: str, seconds: int) -> None:
    assert wait_of(text) == seconds


@pytest.mark.parametrize(
    "text",
    [
        "Error: Not Found",
        "the rate limit exceeded is a phrase in a file",  # an answer, not an error
        "Error: invalid owner: must be a single URL path segment",
    ],
)
def test_other_answers_are_no_rate_limit(text: str) -> None:
    assert wait_of(text) is None


def test_the_limits_of_a_node_are_its_settings_held_to_what_makes_sense() -> None:
    assert Limits.of({}) == Limits(6, 20)
    assert Limits.of({"search_code_per_minute": 3, "search_per_minute": "9"}) == Limits(3, 9)
    assert Limits.of({"search_code_per_minute": 0, "search_per_minute": 100000}) == Limits(1, 600)
    assert Limits.of({"search_code_per_minute": "x", "search_per_minute": None}) == Limits(6, 20)


def _searching(
    server: Server, budget: Budget, name: str = "search_code", **more: Any
) -> GithubTool:
    return GithubTool(
        name,
        server.call,
        server.ask,
        takes_repository=False,
        budget=budget,
        key="t",
        limits=Limits(6, 20),
        **more,
    )


async def test_the_seventh_code_search_of_a_minute_is_answered_without_a_call() -> None:
    clock = Clock()
    server, budget = Server(), Budget(clock)
    tool = _searching(server, budget)
    answers = []
    for _ in range(7):
        answers.append(await tool.run({"query": "x"}))
        clock.now += 1
    assert answers[:6] == ["the answer"] * 6
    assert answers[6] == (
        "Search budget used up, available again in 54 s. "
        "Do not repeat this call now: use other tools (for example read files directly) or continue with other work."
    )
    assert len(server.calls) == 6, "the seventh did not reach GitHub"


async def test_other_searches_have_their_own_larger_budget_and_other_tools_none() -> None:
    server, budget = Server(), Budget(Clock())
    issues = _searching(server, budget, "search_issues")
    for _ in range(20):
        assert await issues.run({"query": "x"}) == "the answer"
    assert (await issues.run({"query": "x"})).startswith("Search budget used up")
    other = _searching(server, budget, "search_users")
    assert (await other.run({"query": "x"})).startswith("Search budget used up"), "the same group"
    code = _searching(server, budget)
    assert await code.run({"query": "x"}) == "the answer", "code searches count apart"
    file = _searching(server, budget, "get_file_contents")
    for _ in range(30):
        assert await file.run({"path": "x"}) == "the answer", (
            "a tool that does not search is not counted"
        )


async def test_two_runs_with_the_same_token_share_the_budget() -> None:
    server, budget = Server(), Budget(Clock())
    first, second = _searching(server, budget), _searching(server, budget)  # a tool of each run
    for _ in range(3):
        await first.run({"query": "x"})
        await second.run({"query": "x"})
    assert (await first.run({"query": "x"})).startswith("Search budget used up")
    assert (await second.run({"query": "x"})).startswith("Search budget used up")
    assert len(server.calls) == 6


async def test_the_budget_of_a_node_comes_from_its_limits() -> None:
    server, budget = Server(), Budget(Clock())
    tool = GithubTool(
        "search_code",
        server.call,
        server.ask,
        takes_repository=False,
        budget=budget,
        key="t",
        limits=Limits(2, 20),
    )
    await tool.run({"query": "x"})
    await tool.run({"query": "x"})
    assert (await tool.run({"query": "x"})).startswith("Search budget used up")


async def test_the_answer_of_github_about_its_rate_limit_becomes_the_same_kind_of_answer() -> None:
    clock = Clock()
    server = Server(search_code="Error: GitHub API rate limit exceeded. Retry after 27-46s")
    budget = Budget(clock)
    tool = _searching(server, budget)
    assert await tool.run({"query": "x"}) == (
        "Search budget used up, available again in 46 s. Do not repeat this call now: use other tools (for example read files directly) or continue with other work."
    )
    again = await tool.run({"query": "x"})
    assert again.startswith("Search budget used up, available again in 46 s")
    assert len(server.calls) == 1, "GitHub said wait: the group is closed, nobody calls it"
    clock.now += 46
    await tool.run({"query": "x"})
    assert len(server.calls) == 2


async def test_a_rate_limit_of_a_tool_that_is_no_search_is_said_and_closes_nothing() -> None:
    server = Server(get_file_contents="Error: rate limit exceeded. Retry after 5s")
    tool = GithubTool(
        "get_file_contents",
        server.call,
        server.ask,
        takes_repository=False,
        budget=Budget(Clock()),
        key="t",
        limits=Limits(6, 20),
    )
    first = await tool.run({"path": "x"})
    assert (
        first
        == "GitHub's rate limit is used up, available again in 5 s. Do not repeat this call now: use other tools (for example read files directly) or continue with other work."
    )
    await tool.run({"path": "x"})
    assert len(server.calls) == 2


async def test_a_call_that_is_not_made_does_not_use_the_budget() -> None:
    server, budget = Server(), Budget(Clock())
    tool = GithubTool(
        "search_issues",
        server.call,
        server.ask,
        takes_repository=True,
        budget=budget,
        key="t",
        limits=Limits(6, 1),
    )
    assert "example.com" in await tool.run({"owner": "https://example.com/a/b", "query": "x"})
    assert (await tool.run({"owner": "o", "repo": "r", "query": "x"})) == "the answer", (
        "the first real call"
    )
