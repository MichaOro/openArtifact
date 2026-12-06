"""tools/check_arc42.py: the files, ADR numbers and affected chapters that arc42 names hold for the repository."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "tools" / "check_arc42.py"
_SPEC = importlib.util.spec_from_file_location("check_arc42", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
tool = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(tool)

REPO = Path(__file__).resolve().parents[1]


def _write(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, "utf-8")


def _repository(tmp_path: Path, chapter: str, adr_affected: str = "") -> Path:
    """A repository of a few files: a module, a test, a static script, one chapter and one ADR."""
    _write(tmp_path, "openartifact/tasks/service.py", "")
    _write(tmp_path, "tests/test_service.py", "")
    _write(tmp_path, "openartifact/static/js/tasks/board.js", "")
    _write(tmp_path, "docs/architecture/arc42/05-building-block-view/05.03-backend.md", chapter)
    _write(
        tmp_path,
        "docs/architecture/adr/021-executors.md",
        f"# ADR-021: Executors\n\n**Affected chapters:** {adr_affected}\n",
    )
    return tmp_path


def test_a_repository_whose_names_all_exist_has_no_problem(tmp_path: Path) -> None:
    chapter = "`openartifact/tasks/service.py` and `tests/test_service.py`, `board.js`, `tasks/board.js`, ADR-021."
    assert tool.problems_of(_repository(tmp_path, chapter)) == []


def test_a_path_with_a_root_that_does_not_exist_is_named_with_its_line(tmp_path: Path) -> None:
    chapter = "Text.\n\nThe file `openartifact/tasks/removed.py` holds it."
    assert tool.problems_of(_repository(tmp_path, chapter)) == [
        "docs/architecture/arc42/05-building-block-view/05.03-backend.md:3: "
        "`openartifact/tasks/removed.py` is no file of the repository"
    ]


def test_a_bare_script_name_is_found_by_its_ending_and_a_missing_one_is_named(
    tmp_path: Path,
) -> None:
    problems = tool.problems_of(
        _repository(tmp_path, "`board.js` `parameter-form.js` `tasks/parameters.js`")
    )
    assert [p.split("`")[1] for p in problems] == ["parameter-form.js", "tasks/parameters.js"]
    assert all(p.endswith("is no file of the repository") for p in problems)


def test_a_pattern_needs_a_match_and_a_name_that_is_no_code_file_is_not_looked_up(
    tmp_path: Path,
) -> None:
    ok = "`openartifact/tasks/*.py`, `tasks/*.js`, `context.json`, `/api/tasks`, `ghcr.io/x/y`, `a b.py`, `tools/list`"
    assert tool.problems_of(_repository(tmp_path, ok)) == []
    assert len(tool.problems_of(_repository(tmp_path, "`openartifact/engine/*.py`"))) == 1


def test_an_adr_number_without_an_adr_file_is_named(tmp_path: Path) -> None:
    problems = tool.problems_of(_repository(tmp_path, "ADR-021 and ADR-999."))
    assert problems == [
        "docs/architecture/arc42/05-building-block-view/05.03-backend.md:1: ADR-999 is no ADR file"
    ]


def test_a_chapter_that_an_adr_lists_must_name_that_adr(tmp_path: Path) -> None:
    link = "[5.3](../arc42/05-building-block-view/05.03-backend.md)"
    repository = _repository(tmp_path, "Nothing about it.", adr_affected=link)
    assert tool.problems_of(repository) == [
        "021-executors.md: docs/architecture/arc42/05-building-block-view/05.03-backend.md does not name ADR-021"
    ]
    for naming in ("It is ADR-021.", "See [ADR](../../adr/021-executors.md)."):
        assert tool.problems_of(_repository(tmp_path, naming, adr_affected=link)) == []


def test_a_chapter_link_of_an_adr_that_points_nowhere_is_named(tmp_path: Path) -> None:
    repository = _repository(tmp_path, "Text.", adr_affected="[x](../arc42/09-gone.md)")
    assert tool.problems_of(repository) == [
        "021-executors.md: the chapter ../arc42/09-gone.md does not exist"
    ]


def test_main_prints_the_problems_and_ends_with_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repository = _repository(tmp_path, "`openartifact/gone.py`")
    assert tool.main(["--root", str(repository)]) == 1
    printed = capsys.readouterr().out
    assert "`openartifact/gone.py` is no file of the repository" in printed
    assert "1 statement(s) of arc42 do not hold" in printed


def test_the_chapters_of_this_repository_name_only_files_adrs_and_chapters_that_exist() -> None:
    assert tool.problems_of(REPO) == []
