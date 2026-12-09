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
    return Copies(tmp_path / "copies", "tok", base_url=fake.api, allow_private=True, limits=LIMITS)


def _tool(
    server: Server,
    copies: Copies | None,
    name: str = "get_file_contents",
    *,
    takes: bool = True,
    **more: Any,
) -> GithubTool:
    return GithubTool(name, server.call, server.ask, takes_repository=takes, copies=copies, **more)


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
    assert answer.startswith(
        "The repository octo/nothing was not found, or the token cannot see it"
    )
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
    assert notes[1].startswith(
        "Tool Hub: no local copy of octo/denied (GitHub refused the download"
    )
    copies.close()


# ── the toolbox of the node ───────────────────────────────────────────────────────────────────────────────────────

from collections.abc import Iterator  # noqa: E402

import pytest  # noqa: E402

from openartifact.agents import github_copy, tools  # noqa: E402
from openartifact.agents.tools import ToolContext, open_toolbox  # noqa: E402
from tests.mcp_support import CALLS, TOKEN, mcp_server  # noqa: E402


@pytest.fixture(scope="module")
def github_endpoint() -> Iterator[str]:
    with mcp_server(github=True) as url:
        yield url


def _frozen(**config: Any) -> dict[str, Any]:
    return {
        "kind": "github_tool",
        "name": "Hub",
        "tool_name": "",
        "config": {"secret": "GH", **config},
    }


def _context(tmp_path: Path | None, **more: Any) -> ToolContext:
    return ToolContext(
        secrets={"GH": TOKEN},
        allow_private_networks=True,
        copy_root=tmp_path / "copies" if tmp_path is not None else None,
        **more,
    )


def _aim(monkeypatch: pytest.MonkeyPatch, endpoint: str, fake: Fake) -> None:
    monkeypatch.setattr(tools, "GITHUB_MCP_URL", endpoint)
    monkeypatch.setattr(github_copy, "API_BASE", fake.api)


def _left(tmp_path: Path) -> list[str]:
    root = tmp_path / "copies"
    return sorted(str(p.relative_to(root)) for p in root.rglob("*")) if root.exists() else []


async def test_a_node_with_copies_reads_code_locally_offers_find_files_and_removes_the_copy(
    github_endpoint: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with github(_archive()) as fake:
        _aim(monkeypatch, github_endpoint, fake)
        CALLS.clear()
        async with open_toolbox([_frozen()], _context(tmp_path)) as box:
            names = [s["function"]["name"] for s in box.schemas()]
            read = await box.call(
                "c1", "get_file_contents", '{"owner": "octo", "repo": "hello", "path": "README.md"}'
            )
            found = await box.call(
                "c2", "find_files", '{"owner": "octo", "repo": "hello", "pattern": "*.js"}'
            )
            during = _left(tmp_path)
            notes = box.current_notes()
    assert "find_files" in names
    assert read.result == "# Hello\nThe Login page is in src.\n" and not read.error
    assert found.result.splitlines()[1:] == ["src/app.js"]
    assert [c[0] for c in CALLS] == [], "GitHub's server was not asked"
    assert any("c1/tree/README.md" in p for p in during), "there was a copy during the run"
    assert _left(tmp_path) == [], "and nothing is left after it"
    assert notes == [
        "Tool Hub: read from a local copy of octo/hello (default branch, 4 files), "
        "2 call(s) answered locally"
    ]


async def test_the_copy_is_removed_when_the_run_fails_inside_the_toolbox(
    github_endpoint: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with github(_archive()) as fake:
        _aim(monkeypatch, github_endpoint, fake)
        with pytest.raises(RuntimeError, match="the run broke"):
            async with open_toolbox([_frozen()], _context(tmp_path)) as box:
                await box.call(
                    "c1",
                    "get_file_contents",
                    '{"owner": "octo", "repo": "hello", "path": "README.md"}',
                )
                assert _left(tmp_path)
                raise RuntimeError("the run broke")
    assert _left(tmp_path) == []


async def test_the_copy_is_removed_when_the_run_is_stopped(
    github_endpoint: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import asyncio

    with github(_archive()) as fake:
        _aim(monkeypatch, github_endpoint, fake)
        opened = asyncio.Event()

        async def run() -> None:
            async with open_toolbox([_frozen()], _context(tmp_path)) as box:
                await box.call(
                    "c1",
                    "get_file_contents",
                    '{"owner": "octo", "repo": "hello", "path": "README.md"}',
                )
                opened.set()
                await asyncio.sleep(30)

        task = asyncio.create_task(run())
        await asyncio.wait_for(opened.wait(), 10)
        assert _left(tmp_path)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert _left(tmp_path) == []


@pytest.mark.parametrize("how", ["setting off", "no place for copies"])
async def test_a_node_without_copies_asks_github_as_before_and_has_no_find_files(
    github_endpoint: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, how: str
) -> None:
    with github(_archive()) as fake:
        _aim(monkeypatch, github_endpoint, fake)
        CALLS.clear()
        frozen = _frozen(local_copy=False) if how == "setting off" else _frozen()
        context = _context(tmp_path if how == "setting off" else None)
        async with open_toolbox([frozen], context) as box:
            names = [s["function"]["name"] for s in box.schemas()]
            read = await box.call(
                "c1", "get_file_contents", '{"owner": "octo", "repo": "hello", "path": "a.md"}'
            )
    assert "find_files" not in names
    assert read.result == "octo/hello:a.md"
    assert fake.api_requests == [] and _left(tmp_path) == []
    assert ("get_file_contents", {"owner": "octo", "repo": "hello", "path": "a.md"}) in CALLS


@pytest.mark.parametrize(
    ("config", "offered"),
    [
        ({}, True),
        ({"tools_mode": "selected", "tool_names": "get_file_contents"}, False),
        ({"tools_mode": "selected", "tool_names": "get_file_contents\nfind_files"}, True),
        ({"tools_mode": "selected", "tool_names": "search_code\nfind_files"}, False),
        ({"tools_mode": "all_except", "tool_names": "find_files"}, False),
        ({"tools_mode": "all_except", "tool_names": "search_code"}, True),
    ],
)
async def test_find_files_follows_tools_to_include_and_needs_the_tool_that_reads_files(
    github_endpoint: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    config: dict[str, str],
    offered: bool,
) -> None:
    with github(_archive()) as fake:
        _aim(monkeypatch, github_endpoint, fake)
        async with open_toolbox([_frozen(**config)], _context(tmp_path)) as box:
            names = [s["function"]["name"] for s in box.schemas()]
            notes = box.notes
    assert ("find_files" in names) is offered
    assert not any("find_files" in note for note in notes), "a tool the node adds is not missing"


async def test_a_node_that_holds_a_repository_offers_find_files_without_owner_and_repo(
    github_endpoint: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with github(_archive()) as fake:
        _aim(monkeypatch, github_endpoint, fake)
        frozen = _frozen(repository="octo/hello")
        async with open_toolbox([frozen], _context(tmp_path)) as box:
            schema = next(
                s["function"] for s in box.schemas() if s["function"]["name"] == "find_files"
            )
            answer = await box.call("c1", "find_files", '{"pattern": "src/*.css"}')
    assert list(schema["parameters"]["properties"]) == ["pattern"]
    assert schema["parameters"]["required"] == ["pattern"]
    assert schema["description"].endswith("This node works on the repository octo/hello only.")
    assert answer.result.splitlines()[1:] == ["src/app.css"]


async def test_a_dry_run_reads_the_copy_too(
    github_endpoint: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with github(_archive()) as fake:
        _aim(monkeypatch, github_endpoint, fake)
        context = _context(tmp_path, dry_run=True)
        async with open_toolbox([_frozen()], context) as box:
            read = await box.call(
                "c1", "get_file_contents", '{"owner": "octo", "repo": "hello", "path": "README.md"}'
            )
    assert read.result.startswith("# Hello") and not read.error
