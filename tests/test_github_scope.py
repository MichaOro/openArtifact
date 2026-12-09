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
