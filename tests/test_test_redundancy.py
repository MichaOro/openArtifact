"""tools/test_redundancy.py (card #443): a list of suspects from the source of example test files; it changes nothing."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "tools" / "test_redundancy.py"
_SPEC = importlib.util.spec_from_file_location("test_redundancy", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
tool = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = tool  # a dataclass of the tool looks its module up
_SPEC.loader.exec_module(tool)

LONG = "the_answer_that_is_long_enough_to_be_compared_between_two_files"

FILE_A = f'''
import pytest

CASES = [1, 2, 3, 4]

@pytest.mark.parametrize("n", CASES)
@pytest.mark.parametrize("m", ["a", "b"])
def test_many(n, m):
    assert n

@pytest.mark.parametrize("n", [1, 2, 2])
def test_a_repeated_case(n):
    assert n

@pytest.mark.parametrize("n", make_cases())
def test_not_countable(n):
    assert n

def test_same_body_one():
    """First."""
    x = 1
    y = x + 1
    assert y == 2

def test_without_assertion():
    x = 1
    x += 1

def test_checks_through_a_helper():
    check_everything()

def test_the_shared_assertion():
    value = "{LONG}"
    assert value == "{LONG}"
'''

FILE_B = f'''
def test_same_body_two():
    """Second, same statements."""
    x = 1
    y = x + 1
    assert y == 2

def test_also_the_shared_assertion():
    value = "{LONG}"
    assert value == "{LONG}"
'''


@pytest.fixture
def tests_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "tests"
    folder.mkdir()
    (folder / "test_a.py").write_text(FILE_A)
    (folder / "test_b.py").write_text(FILE_B)
    return folder


def test_the_groups_are_ordered_by_their_cases_and_stacked_lists_multiply(tests_dir: Path) -> None:
    fns = tool.functions(tests_dir.parent, tests_dir)
    groups = [(f.name, n, exact) for f, n, exact in tool.biggest_groups(fns, 10)]
    assert groups[0] == ("test_many", 8, True)  # a named list (4) times two
    assert ("test_a_repeated_case", 3, True) in groups
    assert ("test_not_countable", 1, False) in groups


def test_the_same_body_in_two_files_is_a_suspect_and_the_docstring_does_not_count(
    tests_dir: Path,
) -> None:
    fns = tool.functions(tests_dir.parent, tests_dir)
    groups = tool.identical_bodies(fns, 3)
    assert [sorted(f.label for f in g) for g in groups] == [
        ["tests/test_a.py::test_same_body_one", "tests/test_b.py::test_same_body_two"]
    ]


def test_the_same_long_assertion_in_two_files_is_a_suspect(tests_dir: Path) -> None:
    found = tool.same_assertion_in_two_files(tool.functions(tests_dir.parent, tests_dir))
    assert len(found) == 1
    assert LONG in found[0][0]
    assert sorted(f.path for f in found[0][1]) == ["tests/test_a.py", "tests/test_b.py"]


def test_a_repeated_entry_of_a_parametrize_list_is_found(tests_dir: Path) -> None:
    found = tool.repeated_entries(tool.functions(tests_dir.parent, tests_dir))
    assert [(f.name, entry) for f, entry in found] == [("test_a_repeated_case", "2")]


def test_a_test_without_an_assertion_is_listed_and_one_that_calls_a_checking_helper_is_not(
    tests_dir: Path,
) -> None:
    bare = [
        f.name for f in tool.functions(tests_dir.parent, tests_dir) if not tool.has_assertion(f)
    ]
    assert bare == ["test_without_assertion"]


def test_the_report_names_every_section_and_the_tool_changes_no_file(
    tests_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = {p: p.read_text() for p in tests_dir.iterdir()}
    assert tool.main(["--tests", str(tests_dir)]) == 0
    out = capsys.readouterr().out
    for heading in (
        "Parametrized groups",
        "the same body",
        "the same assertion",
        "repeated entry",
        "without an assertion",
    ):
        assert heading in out
    assert "tests/test_a.py::test_many" in out
    assert {p: p.read_text() for p in tests_dir.iterdir()} == before
    assert sorted(p.name for p in tests_dir.parent.iterdir()) == [
        "tests"
    ]  # nothing written beside them
