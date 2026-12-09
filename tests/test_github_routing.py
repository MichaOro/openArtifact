"""The GitHub MCP node answers what a local copy of the repository can answer from the copy and sends the rest to GitHub (ADR-166): the
routing of ``GithubTool``, with the real copies of a run and a stand-in for GitHub's API."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from openartifact.agents.github_copy import Copies, CopyLimits
from openartifact.agents.github_scope import (
    Bound,
    Budget,
    GithubTool,
    Limits,
    Login,
    token_key,
)
from tests.github_copy_support import TOP, Fake, Member, github, tarball

LIMITS = CopyLimits(
    download_bytes=10**6, extracted_bytes=10**6, files=100, file_bytes=50_000, seconds=10
)


def _archive() -> bytes:
    return tarball(
        [
            Member(f"{TOP}/README.md", b"# Hello\nThe Login page is in src.\n"),
            Member(f"{TOP}/src/app.css", b".login { color: red; }\n"),
            Member(f"{TOP}/src/app.js", b"function Login() {}\n"),
            Member(f"{TOP}/big.dat", b"x" * 60_000),
        ]
    )


class Server:
    """A stand-in for the connection of the node: the calls that reach GitHub's server and the calls the model never sees."""

    def __init__(self, **answers: str) -> None:
        self.answers = answers
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.asked: list[tuple[str, dict[str, Any]]] = []

    async def call(self, name: str, arguments: Mapping[str, Any]) -> str:
        self.calls.append((name, dict(arguments)))
        return self.answers.get(name, f"GitHub answers {name}")

    async def ask(self, name: str, arguments: Mapping[str, Any]) -> str:
        self.asked.append((name, dict(arguments)))
        return self.answers.get(f"hidden:{name}", '[{"name": "main"}]')


def _copies(tmp_path: Path, fake: Fake) -> Copies:
    return Copies(
        tmp_path / "copies", "tok", base_url=fake.api, allow_private=True, limits=LIMITS
    )


def _tool(
    server: Server,
    copies: Copies | None,
    name: str = "get_file_contents",
    *,
    takes: bool = True,
    **more: Any,
) -> GithubTool:
    return GithubTool(
        name, server.call, server.ask, takes_repository=takes, copies=copies, **more
    )


FILE = {"owner": "octo", "repo": "hello", "path": "README.md"}


async def test_a_file_is_read_from_the_copy_and_github_is_not_asked(tmp_path: Path) -> None:
    server = Server()
    with github(_archive()) as fake:
        copies = _copies(tmp_path, fake)
        answer = await _tool(server, copies).run(FILE)
        again = await _tool(server, copies).run({**FILE, "path": "src/app.js"})
    assert answer == "# Hello\nThe Login page is in src.\n"
    assert again == "function Login() {}\n"
    assert server.calls == [] and server.asked == []
    assert len(fake.api_requests) == 1, "one download for both reads"
    copies.close()


async def test_a_directory_is_listed_from_the_copy(tmp_path: Path) -> None:
    server = Server()
    with github(_archive()) as fake:
        copies = _copies(tmp_path, fake)
        answer = await _tool(server, copies).run({**FILE, "path": "src"})
    assert [e["name"] for e in json.loads(answer)] == ["app.css", "app.js"]
    copies.close()


async def test_a_repository_written_in_the_wrong_shape_is_read_first_and_the_note_stays(
    tmp_path: Path,
) -> None:
    server = Server()
    with github(_archive()) as fake:
        copies = _copies(tmp_path, fake)
        answer = await _tool(server, copies).run({"owner": "octo/hello", "path": "README.md"})
    assert answer == "Read as owner octo, repo hello.\n# Hello\nThe Login page is in src.\n"
    assert fake.api_requests[0][0] == "/repos/octo/hello/tarball"
    copies.close()


async def test_a_name_alone_is_the_repository_of_the_owner_of_the_token(tmp_path: Path) -> None:
    server = Server(**{"hidden:get_me": '{"login": "octo"}'})
    with github(_archive()) as fake:
        copies = _copies(tmp_path, fake)
        answer = await _tool(server, copies).run({"repo": "hello", "path": "README.md"})
    assert "# Hello" in answer
    assert fake.api_requests[0][0] == "/repos/octo/hello/tarball"
    copies.close()


async def test_a_node_that_holds_a_repository_reads_that_one_whatever_the_model_passes(
    tmp_path: Path,
) -> None:
    server = Server()
    with github(_archive()) as fake:
        copies = _copies(tmp_path, fake)
        tool = _tool(server, copies, fixed=Bound("octo", "hello"))
        answer = await tool.run({"owner": "evil", "repo": "other", "path": "README.md"})
    assert "# Hello" in answer
    assert [p for p, _ in fake.api_requests] == ["/repos/octo/hello/tarball"]
    copies.close()


async def test_a_ref_of_a_read_is_fetched_as_that_ref(tmp_path: Path) -> None:
    server = Server()
    with github(_archive()) as fake:
        copies = _copies(tmp_path, fake)
        tool = _tool(server, copies)
        await tool.run({**FILE, "ref": "refs/heads/dev"})
        await tool.run({**FILE, "sha": "abc1234"})
        await tool.run({**FILE, "ref": "refs/tags/v1"})
    assert [p for p, _ in fake.api_requests] == [
        "/repos/octo/hello/tarball/dev",
        "/repos/octo/hello/tarball/abc1234",
        "/repos/octo/hello/tarball/v1",
    ]
    assert server.calls == []
    copies.close()


async def test_a_ref_that_is_no_archive_ref_goes_to_github(tmp_path: Path) -> None:
    server = Server()
    with github(_archive()) as fake:
        copies = _copies(tmp_path, fake)
        answer = await _tool(server, copies).run({**FILE, "ref": "refs/pull/7/head"})
    assert answer == "GitHub answers get_file_contents"
    assert fake.api_requests == []
    assert server.calls[0][1]["ref"] == "refs/pull/7/head", "the arguments reach GitHub as written"
    copies.close()


async def test_a_second_repository_gets_a_copy_of_its_own(tmp_path: Path) -> None:
    server = Server()
    with github(_archive()) as fake:
        copies = _copies(tmp_path, fake)
        tool = _tool(server, copies)
        await tool.run(FILE)
        await tool.run({**FILE, "repo": "second"})
        await tool.run({**FILE, "repo": "Second"})
    assert [p for p, _ in fake.api_requests] == [
        "/repos/octo/hello/tarball",
        "/repos/octo/second/tarball",
    ]
    copies.close()


async def test_a_file_the_copy_left_out_is_read_from_github_with_a_note(tmp_path: Path) -> None:
    server = Server()
    with github(_archive()) as fake:
        copies = _copies(tmp_path, fake)
        answer = await _tool(server, copies).run({**FILE, "path": "big.dat"})
    assert answer.endswith("GitHub answers get_file_contents") and "larger than" in answer
    assert server.calls[0][0] == "get_file_contents"
    copies.close()


# ── the budget ────────────────────────────────────────────────────────────────────────────────────────────────────


def _searching(server: Server, copies: Copies | None, **more: Any) -> GithubTool:
    return _tool(
        server,
        copies,
        "search_code",
        takes=False,
        budget=Budget(),
        key=token_key("tok"),
        limits=Limits(code=2, search=2),
        login=Login(server.ask),
        **more,
    )


async def test_searches_of_the_copy_are_not_counted_and_github_is_not_asked(
    tmp_path: Path,
) -> None:
    server = Server()
    with github(_archive()) as fake:
        copies = _copies(tmp_path, fake)
        tool = _searching(server, copies, fixed=Bound("octo", "hello"))
        answers = [json.loads(await tool.run({"query": "login"})) for _ in range(6)]
    assert [a["total_count"] for a in answers] == [3] * 6, "past the budget of two"
    assert {i["path"] for i in answers[0]["items"]} == {"README.md", "src/app.css", "src/app.js"}
    assert server.calls == []
    copies.close()


async def test_a_search_names_the_repository_in_its_query_when_the_node_holds_none(
    tmp_path: Path,
) -> None:
    server = Server()
    with github(_archive()) as fake:
        copies = _copies(tmp_path, fake)
        answer = json.loads(
            await _searching(server, copies).run({"query": "login repo:octo/hello extension:css"})
        )
    assert [i["path"] for i in answer["items"]] == ["src/app.css"]
    assert server.calls == []
    copies.close()


async def test_a_search_that_names_no_repository_goes_to_github_and_is_counted(
    tmp_path: Path,
) -> None:
    server = Server()
    with github(_archive()) as fake:
        copies = _copies(tmp_path, fake)
        tool = _searching(server, copies)
        answers = [await tool.run({"query": "login"}) for _ in range(3)]
    assert answers[:2] == ["GitHub answers search_code"] * 2
    assert answers[2].startswith("Search budget used up"), "the budget of ADR-165 still holds"
    assert len(server.calls) == 2 and fake.api_requests == []
    copies.close()


async def test_a_query_the_copy_does_not_understand_goes_to_github_and_is_counted(
    tmp_path: Path,
) -> None:
    server = Server()
    with github(_archive()) as fake:
        copies = _copies(tmp_path, fake)
        tool = _searching(server, copies, fixed=Bound("octo", "hello"))
        for query in ("login NOT logout", "login in:path"):
            assert await tool.run({"query": query}) == "GitHub answers search_code"
        over = await tool.run({"query": "login language:brainfuck"})
    assert [c[1]["query"] for c in server.calls] == [
        "login NOT logout repo:octo/hello",
        "login in:path repo:octo/hello",
    ]
    assert over.startswith("Search budget used up")
    assert fake.api_requests == [], "nothing was downloaded for a query the copy cannot run"
    copies.close()


async def test_a_regular_expression_that_is_not_valid_is_said_not_sent(tmp_path: Path) -> None:
    server = Server()
    with github(_archive()) as fake:
        copies = _copies(tmp_path, fake)
        answer = await _searching(server, copies, fixed=Bound("octo", "hello")).run(
            {"query": "/(open/"}
        )
    assert "regular expression" in answer and "not valid" in answer
    assert server.calls == []
    copies.close()


async def test_the_other_tools_are_untouched(tmp_path: Path) -> None:
    server = Server()
    with github(_archive()) as fake:
        copies = _copies(tmp_path, fake)
        issues = _tool(server, copies, "list_issues", takes=True)
        answer = await issues.run({"owner": "octo", "repo": "hello"})
    assert answer == "GitHub answers list_issues"
    assert fake.api_requests == []
    copies.close()


# ── a copy that cannot be made ────────────────────────────────────────────────────────────────────────────────────


async def test_when_no_copy_can_be_made_the_call_goes_to_github_with_a_note(
    tmp_path: Path,
) -> None:
    server = Server()
    with github(_archive()) as fake:
        fake.answers["/repos/octo/hello/tarball"] = (403, {}, b"{}")
        copies = _copies(tmp_path, fake)
        answer = await _tool(server, copies).run(FILE)
    assert answer.startswith("Read from GitHub, not from a local copy: ")
    assert "refused the download" in answer
    assert answer.endswith("GitHub answers get_file_contents")
    assert server.calls[0][0] == "get_file_contents"
    copies.close()


async def test_a_repository_that_does_not_exist_is_the_one_sentence_of_the_node(
    tmp_path: Path,
) -> None:
    server = Server(**{"hidden:list_branches": "Error: GET .../branches: 404 Not Found []"})
    with github(_archive()) as fake:
        copies = _copies(tmp_path, fake)
        answer = await _tool(server, copies).run({**FILE, "repo": "nothing"})
    assert answer.startswith("The repository octo/nothing was not found, or the token cannot see it")
    assert server.calls == []
    copies.close()


async def test_a_ref_that_does_not_exist_in_a_repository_that_is_there_is_one_sentence(
    tmp_path: Path,
) -> None:
    server = Server()  # list_branches works: the repository is there
    with github(_archive()) as fake:
        fake.answers["/repos/octo/hello/tarball/nope"] = (404, {}, b"{}")
        copies = _copies(tmp_path, fake)
        answer = await _tool(server, copies).run({**FILE, "ref": "nope"})
    assert answer.startswith("The ref nope was not found in the repository octo/hello")
    assert server.calls == []
    copies.close()


async def test_a_repository_without_an_archive_is_read_from_github(tmp_path: Path) -> None:
    server = Server()  # the repository is there, but GitHub has no archive (an empty repository)
    with github(_archive()) as fake:
        fake.answers["/repos/octo/hello/tarball"] = (404, {}, b"{}")
        copies = _copies(tmp_path, fake)
        answer = await _tool(server, copies).run(FILE)
    assert answer.startswith("Read from GitHub, not from a local copy: ")
    assert server.calls[0][0] == "get_file_contents"
    copies.close()


async def test_without_copies_everything_goes_to_github_as_before(tmp_path: Path) -> None:
    server = Server()
    answer = await _tool(server, None).run(FILE)
    assert answer == "GitHub answers get_file_contents"
    assert server.calls == [("get_file_contents", FILE)]


# ── find_files ────────────────────────────────────────────────────────────────────────────────────────────────────


async def test_files_are_found_in_the_copy_and_a_fixed_repository_is_used(
    tmp_path: Path,
) -> None:
    server = Server()
    with github(_archive()) as fake:
        copies = _copies(tmp_path, fake)
        tool = _tool(server, copies, "find_files", fixed=Bound("octo", "hello"))
        answer = await tool.run({"pattern": "*.css"})
    assert answer.splitlines() == [
        '1 file match "*.css" in octo/hello (default branch, local copy)',
        "src/app.css",
    ]
    assert server.calls == []
    copies.close()


async def test_find_files_says_why_it_cannot_read_and_never_asks_github(tmp_path: Path) -> None:
    server = Server()
    with github(_archive()) as fake:
        fake.answers["/repos/octo/hello/tarball"] = (401, {}, b"{}")
        copies = _copies(tmp_path, fake)
        answer = await _tool(server, copies, "find_files").run({**FILE, "pattern": "*.css"})
        no_repo = await _tool(server, copies, "find_files").run({"owner": "octo", "pattern": "*"})
    assert "did not accept the token" in answer and "get_file_contents" in answer
    assert "needs a repository" in no_repo
    assert server.calls == []
    copies.close()


# ── what the step says ────────────────────────────────────────────────────────────────────────────────────────────


async def test_the_notes_of_the_step_say_what_was_read_locally_and_what_was_refused(
    tmp_path: Path,
) -> None:
    server = Server()
    with github(_archive()) as fake:
        fake.answers["/repos/octo/denied/tarball"] = (403, {}, b"{}")
        copies = _copies(tmp_path, fake)
        tool = _tool(server, copies)
        await tool.run(FILE)
        await tool.run({**FILE, "path": "src/app.js"})
        await tool.run({**FILE, "repo": "denied"})
        notes = copies.notes("Hub")
    assert notes[0] == (
        "Tool Hub: read from a local copy of octo/hello (default branch, 3 files), "
        "2 call(s) answered locally; 1 file(s) too large for the copy are read from GitHub"
    )
    assert notes[1].startswith("Tool Hub: no local copy of octo/denied (GitHub refused the download")
    copies.close()
