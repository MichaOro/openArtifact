"""What a GitHub MCP node answers from its local copy of a repository (ADR-166): the files and directories, the subset of GitHub's code
search syntax and the search itself (a regular expression runs in a child process with a time limit), and the search for file names."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from openartifact.agents import github_local
from openartifact.agents.github_copy import RepositoryCopy
from openartifact.agents.github_search_job import Query, Unsupported, parse_query

FILES = {
    "README.md": "# Hello\nThis project draws a Login page.\n",
    "src/app.css": ".login { color: red; }\n.logout { color: blue; }\n",
    "src/app.js": "function Login() {\n  return 'login';\n}\n",
    "src/deep/er/util.py": "def helper():\n    return 42\n",
    "docs/guide.md": "Use the Login page.\nAnd the logout page.\n",
    "image.png": "\x89PNG\r\n\x1a\n\0\0\0binary",
    "Makefile": "all:\n\techo hi\n",
}


def make_copy(
    tmp_path: Path, files: dict[str, str] | None = None, **more: dict[str, str]
) -> RepositoryCopy:
    root = tmp_path / "tree"
    sizes: dict[str, int] = {}
    for name, text in (files if files is not None else FILES).items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        data = text.encode("utf-8", "surrogateescape") if isinstance(text, str) else text
        path.write_bytes(data)
        sizes[name] = len(data)
    return RepositoryCopy(
        "octo",
        "hello",
        "",
        root,
        sizes,
        dict(more.get("skipped", {})),
        0,
        sum(sizes.values()),
    )


def parsed(text: str) -> Query:
    found = parse_query(text)
    assert isinstance(found, Query), found
    return found


# ── the query ─────────────────────────────────────────────────────────────────────────────────────────────────────


def test_words_phrases_regexes_and_qualifiers_are_read() -> None:
    query = parsed(
        'login "log out" /colou?r/ repo:octo/hello path:src extension:css filename:app.css language:CSS'
    )
    assert query.words == ["login"]
    assert query.phrases == ["log out"]
    assert query.regexes == ["colou?r"]
    assert query.repo == "octo/hello"
    assert query.paths == ["src"]
    assert query.extensions == ["css"]
    assert query.filenames == ["app.css"]
    assert query.languages == ["css"]


def test_a_quoted_value_of_a_qualifier_and_an_escaped_slash_in_a_regex() -> None:
    query = parsed('path:"my docs" /a\\/b/')
    assert query.paths == ["my docs"]
    assert query.regexes == ["a\\/b"]


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("login NOT logout", "NOT"),
        ("login OR logout", "OR"),
        ("login AND logout", "AND"),
        ("-path:docs login", "exclusion"),
        ("-login", "exclusion"),
        ("login in:file", "in"),
        ("login org:octo", "org"),
        ("login user:octo", "user"),
        ("login size:>100", "size"),
        ("symbol:Login", "symbol"),
        ("login language:brainfuck", "language"),
        ("login stars:>10", "stars"),
        ('login "unterminated', "quote"),
        ("login /unterminated", "slash"),
        ("login repo:hello", "repo"),
        ("login repo:a/b repo:c/d", "repo"),
        ("", "empty"),
        ("   ", "empty"),
        ('""', "empty"),
        ("path:src", "nothing to look for"),
    ],
)
def test_what_the_local_search_does_not_understand_is_not_guessed(text: str, why: str) -> None:
    found = parse_query(text)
    assert isinstance(found, Unsupported), text
    assert why.lower() in found.reason.lower()
    assert not found.invalid


def test_a_regular_expression_that_is_no_regular_expression_is_said_so() -> None:
    found = parse_query("/(unclosed/")
    assert isinstance(found, Unsupported) and found.invalid
    assert "regular expression" in found.reason


def test_a_regular_expression_that_is_too_long_is_refused() -> None:
    found = parse_query("/" + "a" * 400 + "/")
    assert isinstance(found, Unsupported) and found.invalid
    assert "300" in found.reason


def test_parentheses_and_colons_in_code_are_plain_text() -> None:
    assert parsed("getUser() render(x)").words == ["getuser()", "render(x)"]


# ── get_file_contents ─────────────────────────────────────────────────────────────────────────────────────────────


def test_a_file_is_answered_as_its_text(tmp_path: Path) -> None:
    copy = make_copy(tmp_path)
    assert github_local.read_contents(copy, {"path": "README.md"}) == FILES["README.md"]
    assert github_local.read_contents(copy, {"path": "/src/app.js"}) == FILES["src/app.js"]
    assert github_local.read_contents(copy, {"path": "./src/app.js"}) == FILES["src/app.js"]


def test_a_directory_is_answered_as_a_listing_like_githubs(tmp_path: Path) -> None:
    copy = make_copy(tmp_path)
    answer = json.loads(github_local.read_contents(copy, {"path": "src"}) or "")
    assert answer == [
        {"type": "dir", "name": "deep", "path": "src/deep", "size": 0},
        {
            "type": "file",
            "name": "app.css",
            "path": "src/app.css",
            "size": len(FILES["src/app.css"]),
        },
        {"type": "file", "name": "app.js", "path": "src/app.js", "size": len(FILES["src/app.js"])},
    ]


@pytest.mark.parametrize("path", ["", "/", None])
def test_the_root_is_a_listing(tmp_path: Path, path: object) -> None:
    copy = make_copy(tmp_path)
    arguments = {} if path is None else {"path": path}
    answer = json.loads(github_local.read_contents(copy, arguments) or "")
    assert [(e["type"], e["name"]) for e in answer] == [
        ("dir", "docs"),
        ("dir", "src"),
        ("file", "Makefile"),
        ("file", "README.md"),
        ("file", "image.png"),
    ]


def test_a_path_that_is_not_there_is_an_error_like_githubs(tmp_path: Path) -> None:
    copy = make_copy(tmp_path)
    answer = github_local.read_contents(copy, {"path": "src/missing.css"})
    assert answer is not None
    assert answer.startswith("Error:")
    assert "src/missing.css" in answer and "octo/hello" in answer and "not found" in answer


@pytest.mark.parametrize("path", ["../outside", "src/../../outside", "a/../../b"])
def test_a_path_that_goes_up_is_refused_in_a_sentence(tmp_path: Path, path: str) -> None:
    secret = tmp_path / "outside"
    secret.write_text("secret")
    copy = make_copy(tmp_path)
    answer = github_local.read_contents(copy, {"path": path})
    assert answer is not None and "not inside the repository" in answer
    assert "secret" not in answer


def test_a_binary_file_is_a_sentence_with_its_size(tmp_path: Path) -> None:
    copy = make_copy(tmp_path)
    answer = github_local.read_contents(copy, {"path": "image.png"})
    assert answer is not None
    assert "binary file" in answer.lower()
    assert f"{copy.files['image.png']} bytes" in answer
    assert "PNG" not in answer


def test_a_file_of_300_kilobytes_is_read_whole(tmp_path: Path) -> None:
    """ADR-142, second pass: the answer is the whole file (the agent's Tool result limit is the only bound, and it names itself)."""
    text = "".join(f"line {n} with an umlaut ä\n" for n in range(12000))
    assert len(text.encode()) > 250_000
    copy = make_copy(tmp_path, {"big.txt": text})
    assert github_local.read_contents(copy, {"path": "big.txt"}) == text
    one_line = "x" * 300_000
    copy = make_copy(tmp_path, {"min.js": one_line})
    assert github_local.read_contents(copy, {"path": "min.js"}) == one_line


def test_a_file_over_the_limit_of_the_answer_is_cut_at_a_line_and_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        github_local, "CONTENT_LIMIT", 100_000
    )  # the logic of the cut, for a smaller limit
    text = "".join(f"line {n}\n" for n in range(30000))
    copy = make_copy(tmp_path, {"big.txt": text})
    answer = github_local.read_contents(copy, {"path": "big.txt"}) or ""
    assert len(answer.encode()) <= 100_300
    shown, _, note = answer.partition("[cut: ")
    last = shown.count("\n")
    assert shown.startswith("line 0\n") and shown.endswith(f"line {last - 1}\n")
    assert note == f"lines 1-{last} of 30000 shown]"
    assert "line 29999" not in answer


def test_one_very_long_line_is_cut_too_for_a_smaller_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(github_local, "CONTENT_LIMIT", 100_000)
    copy = make_copy(tmp_path, {"min.js": "x" * 300_000})
    answer = github_local.read_contents(copy, {"path": "min.js"}) or ""
    assert len(answer.encode()) <= 100_300 and "[cut:" in answer


def test_a_file_left_out_of_the_copy_is_left_to_github(tmp_path: Path) -> None:
    copy = make_copy(tmp_path, skipped={"data/huge.bin": "larger than 5242880 bytes"})
    assert github_local.read_contents(copy, {"path": "data/huge.bin"}) is None


def test_bytes_that_are_no_utf8_are_replaced(tmp_path: Path) -> None:
    root = tmp_path / "tree"
    root.mkdir()
    (root / "latin.txt").write_bytes(b"caf\xe9 au lait\n")
    copy = RepositoryCopy("o", "r", "", root, {"latin.txt": 14}, {}, 0, 14)
    assert github_local.read_contents(copy, {"path": "latin.txt"}) == "caf� au lait\n"


def test_the_listing_is_cut_and_says_so(tmp_path: Path) -> None:
    files = {f"many/f{n:04d}.txt": "x" for n in range(400)}
    copy = make_copy(tmp_path, files)
    answer = github_local.read_contents(copy, {"path": "many"}) or ""
    body, _, note = answer.partition("\n[cut:")
    assert len(json.loads(body)) == 300
    assert "300 of 400" in note


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ({}, ""),
        ({"ref": ""}, ""),
        ({"ref": "main"}, "main"),
        ({"ref": "refs/heads/main"}, "main"),
        ({"ref": "refs/heads/feature/x"}, "feature/x"),
        ({"ref": "refs/tags/v1.2"}, "v1.2"),
        ({"ref": "refs/pull/7/head"}, None),
        ({"ref": "main", "sha": "0a1b2c3"}, "0a1b2c3"),
        ({"sha": "0a1b2c3d4e5f"}, "0a1b2c3d4e5f"),
        ({"ref": "bad ref"}, None),
        ({"ref": "a/../b"}, None),
        ({"ref": "-rf"}, None),
    ],
)
def test_the_ref_of_a_read_is_the_one_of_an_archive_or_none(
    arguments: dict[str, str], expected: str | None
) -> None:
    assert github_local.archive_ref(arguments) == expected


# ── search_code ───────────────────────────────────────────────────────────────────────────────────────────────────


async def _search(copy: RepositoryCopy, text: str, **more: float) -> dict[str, Any]:
    answer = await github_local.search_code(copy, parsed(text), **more)
    found: dict[str, Any] = json.loads(answer)
    return found


async def test_all_words_must_occur_in_a_file_ignoring_case(tmp_path: Path) -> None:
    copy = make_copy(tmp_path)
    found = await _search(copy, "LOGIN page")
    assert sorted(i["path"] for i in found["items"]) == ["README.md", "docs/guide.md"]
    assert found["total_count"] == 2 and found["incomplete_results"] is False


async def test_the_answer_has_the_shape_of_githubs(tmp_path: Path) -> None:
    copy = make_copy(tmp_path)
    found = await _search(copy, "helper")
    assert found["items"] == [
        {
            "name": "util.py",
            "path": "src/deep/er/util.py",
            "repository": {"full_name": "octo/hello"},
            "text_matches": [{"line": 1, "fragment": "def helper():"}],
        }
    ]


async def test_a_phrase_must_occur_as_written_ignoring_case(tmp_path: Path) -> None:
    copy = make_copy(tmp_path)
    assert [i["path"] for i in (await _search(copy, '"login the page"'))["items"]] == []
    for text in ('"the login page"', '"THE LOGIN PAGE"'):
        assert [i["path"] for i in (await _search(copy, text))["items"]] == ["docs/guide.md"]


async def test_the_matching_lines_are_shown_up_to_three_and_cut(tmp_path: Path) -> None:
    text = "".join(f"needle {n} " + "x" * 400 + "\n" for n in range(10))
    copy = make_copy(tmp_path, {"a.txt": text})
    item = (await _search(copy, "needle"))["items"][0]
    assert [m["line"] for m in item["text_matches"]] == [1, 2, 3]
    assert all(len(m["fragment"]) <= 200 for m in item["text_matches"])


async def test_the_qualifiers_narrow_the_files(tmp_path: Path) -> None:
    copy = make_copy(tmp_path)

    async def paths(text: str) -> list[str]:
        return sorted(i["path"] for i in (await _search(copy, text))["items"])

    assert await paths("login extension:css") == ["src/app.css"]
    assert await paths("login extension:.css") == ["src/app.css"]
    assert await paths("login filename:app.js") == ["src/app.js"]
    assert await paths("login filename:APP.JS") == ["src/app.js"]
    assert await paths("login path:src") == ["src/app.css", "src/app.js"]
    assert await paths("login path:/src/") == ["src/app.css", "src/app.js"]
    assert await paths("login path:/app") == []
    assert await paths("helper path:deep/er") == ["src/deep/er/util.py"]
    assert await paths("helper path:deep") == ["src/deep/er/util.py"], "a directory anywhere"
    assert await paths("login path:*.md") == ["README.md", "docs/guide.md"]
    assert await paths("login language:javascript") == ["src/app.js"]
    assert await paths("login language:CSS") == ["src/app.css"]
    assert await paths("login repo:octo/hello extension:md") == ["README.md", "docs/guide.md"]


async def test_a_regular_expression_is_searched_by_line(tmp_path: Path) -> None:
    copy = make_copy(tmp_path)
    found = await _search(copy, r"/colo[u]?r: (red|blue)/ extension:css")
    assert [i["path"] for i in found["items"]] == ["src/app.css"]
    assert [m["line"] for m in found["items"][0]["text_matches"]] == [1, 2]


async def test_a_regular_expression_and_words_together_must_all_hold(tmp_path: Path) -> None:
    copy = make_copy(tmp_path)
    assert (await _search(copy, "/colou?r: red/ logout"))["total_count"] == 1
    assert (await _search(copy, "/colou?r: red/ nothinghere"))["total_count"] == 0


async def test_a_pattern_that_would_run_for_ever_is_stopped_and_says_so(tmp_path: Path) -> None:
    copy = make_copy(tmp_path, {"trap.txt": "a" * 60 + "b\n", **FILES})
    began = time.monotonic()
    found = await _search(copy, "/^(a+)+$/", seconds=1.0)
    assert time.monotonic() - began < 8, "the child was stopped, the loop was never blocked"
    assert found["incomplete_results"] is True
    assert "regular expression" in found["note"] and "did not finish" in found["note"]


async def test_the_loop_stays_free_while_a_pattern_runs(tmp_path: Path) -> None:
    import asyncio

    copy = make_copy(tmp_path, {"trap.txt": "a" * 60 + "b\n"})
    ticks = 0

    async def beat() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.05)
            ticks += 1

    task = asyncio.create_task(beat())
    await _search(copy, "/^(a+)+$/", seconds=1.0)
    task.cancel()
    assert ticks >= 10, "the event loop went on while the pattern ran"


async def test_binary_files_and_large_files_are_not_searched(tmp_path: Path) -> None:
    files = {"b.bin": "needle\0needle", "huge.txt": "needle " * 400_000, "ok.txt": "needle\n"}
    copy = make_copy(tmp_path, files)
    found = await _search(copy, "needle")
    assert [i["path"] for i in found["items"]] == ["ok.txt"]


async def test_at_most_twenty_files_are_answered_and_the_total_is_said(tmp_path: Path) -> None:
    copy = make_copy(tmp_path, {f"f{n:02d}.txt": "needle\n" for n in range(35)})
    found = await _search(copy, "needle")
    assert len(found["items"]) == 20 and found["total_count"] == 35


async def test_a_search_that_runs_out_of_time_says_it_is_incomplete(tmp_path: Path) -> None:
    copy = make_copy(tmp_path, {f"f{n:03d}.txt": "needle\n" for n in range(300)})
    found = await _search(copy, "needle", seconds=0.0)
    assert found["incomplete_results"] is True and "time" in found["note"]


async def test_a_search_with_no_hit_is_an_empty_answer_not_an_error(tmp_path: Path) -> None:
    copy = make_copy(tmp_path)
    found = await _search(copy, "zzzzzz")
    assert found == {"total_count": 0, "incomplete_results": False, "items": []}


# ── find_files ────────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("pattern", "expected"),
    [
        ("*.css", ["src/app.css"]),
        ("app.*", ["src/app.css", "src/app.js"]),
        ("**/*.md", ["README.md", "docs/guide.md"]),
        ("src/*.js", ["src/app.js"]),
        ("src/**/*.py", ["src/deep/er/util.py"]),
        ("docs/*", ["docs/guide.md"]),
        ("MAKEFILE", ["Makefile"]),
        ("*.nothing", []),
    ],
)
def test_files_are_found_by_a_glob_on_the_path(
    tmp_path: Path, pattern: str, expected: list[str]
) -> None:
    copy = make_copy(tmp_path)
    answer = github_local.find_files(copy, pattern)
    lines = [line for line in answer.splitlines()[1:] if line and not line.startswith("[")]
    assert lines == expected
    assert answer.splitlines()[0].startswith(f"{len(expected)} file")


def test_a_hundred_paths_at_most_are_listed(tmp_path: Path) -> None:
    copy = make_copy(tmp_path, {f"d/f{n:03d}.txt": "x" for n in range(250)})
    answer = github_local.find_files(copy, "*.txt")
    assert answer.splitlines()[0].startswith("250 files")
    assert len([ln for ln in answer.splitlines() if ln.startswith("d/")]) == 100
    assert "[showing the first 100 of 250]" in answer


def test_an_empty_pattern_is_a_sentence(tmp_path: Path) -> None:
    copy = make_copy(tmp_path)
    assert "needs a pattern" in github_local.find_files(copy, "  ")
