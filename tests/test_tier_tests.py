"""tools/tier_tests.py and tests/ci_tiers.json: the tests are ranked into ``core`` (every pull request) and ``extended`` (the
full run only), and no test may be lost or ranked twice because of it (card #465). A new file is core, security is always core,
and the marker on a test beats the exception, the exception beats the area."""

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import tests.conftest as root_conftest

_PATH = Path(__file__).resolve().parents[1] / "tools" / "tier_tests.py"
_SPEC = importlib.util.spec_from_file_location("tier_tests", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
tool = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(tool)

THREE_TESTS = "def test_a():\n    pass\n\n\ndef test_b():\n    pass\n\n\ndef test_c():\n    pass\n"


def ranking_of(**parts: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "comment": "x",
        "default": "core",
        "security": [],
        "areas": [],
        "tests": {},
    }
    data.update(parts)
    return data


def area(name: str, tier: str, *patterns: str) -> dict[str, Any]:
    return {"name": name, "tier": tier, "patterns": list(patterns), "reason": "because"}


@pytest.fixture
def repo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[..., None]:
    """A small fake repository: the files (path -> source) and the ranking file."""

    def make(files: dict[str, str], ranking: dict[str, Any]) -> None:
        target = tmp_path / "ci_tiers.json"
        target.write_text(json.dumps(ranking), encoding="utf-8")
        monkeypatch.setattr(tool, "TIERS_FILE", target)
        monkeypatch.setattr(tool.shards, "discover", lambda: sorted(files))
        monkeypatch.setattr(tool.shards, "read", lambda path: files[path])
        monkeypatch.setattr(tool, "shard_entries", lambda: {})

    return make


# ── the committed file ───────────────────────────────────────────────────────


def test_the_committed_ranking_names_every_test_file_and_is_valid(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert tool.check(strict=True) == 0, capsys.readouterr()
    err = capsys.readouterr().err
    assert "matches no test file" not in err  # a pattern without a file is a stale entry
    assert "no test of that name" not in err  # an exception names a test that exists


def test_the_committed_ranking_keeps_security_core_and_every_area_gives_its_reason() -> None:
    data = tool.load()
    assert data["default"] == "core"
    assert data["security"], "the security patterns are the owner's rule: always core"
    assert all(a["reason"].strip() for a in data["areas"])
    rank = tool.Ranking(data)
    for path in tool.shards.discover():
        if rank.is_security(path):
            assert rank.file_tier(path) == ("core", "security"), path


def test_the_core_is_the_minimum_and_what_is_comfort_or_a_connector_is_extended() -> None:
    """Core is what the application cannot work or be started without, what keeps data correct and what keeps it secure,
    plus the base case of each behaviour. The quota, the connectors, the telemetry of the agents, the external agents, the
    second rank of the board in the browser, colours, the Workbench at its edges, the extras of the assistant, the handbook
    examples and appearance run in the full run: a failure there is seen the next morning."""
    rank = tool.ranking()
    tiers = {a["name"]: a["tier"] for a in rank.areas}
    for path in (
        "tests/test_quota.py",
        "tests/test_github_node.py",
        "tests/test_agent_usage.py",
        "tests/test_external_adapter.py",
        "tests/e2e/test_board_search.py",
        "tests/test_card_format.py",
        "tests/test_workbench_upload.py",
        "tests/test_assistant_long_texts.py",
        "tests/test_handbook_examples_board.py",
        "tests/e2e/test_layout.py",
    ):
        assert rank.file_tier(path)[0] == "extended", path
    assert rank.file_tier("tests/test_sqlite_shadow.py") == ("core", "security")
    for path in ("tests/test_engine.py", "tests/test_tasks.py", "tests/test_graphs.py"):
        assert rank.file_tier(path)[0] == "core", path
    # the base case of the quota is still core: an exception of an extended file
    assert (
        rank.test_tier("tests/test_quota.py::test_a_start_that_ends_exactly_at_the_quota_fits")
        == "core"
    )
    assert {"core", "extended"} <= set(tiers.values())


def test_core_and_extended_together_are_every_test_file_and_none_is_twice_in_an_area() -> None:
    both = set(tool.files_of("core")) | set(tool.files_of("extended"))
    assert both == set(tool.shards.discover())
    rank = tool.ranking()
    for path in tool.shards.discover():
        hits = [a["name"] for a in rank.areas if any(tool.matches(path, p) for p in a["patterns"])]
        assert len(hits) <= 1, f"{path} is named by several areas {hits}: only the first counts"


# ── the rules ────────────────────────────────────────────────────────────────


def test_the_first_area_that_matches_wins_and_the_star_crosses_directories() -> None:
    rank = tool.Ranking(
        ranking_of(
            areas=[
                area("one", "extended", "tests/e2e/test_x.py"),
                area("two", "core", "tests/e2e/*"),
            ]
        )
    )
    assert rank.file_tier("tests/e2e/test_x.py") == ("extended", "one")
    assert rank.file_tier("tests/e2e/sub/test_y.py") == ("core", "two")


def test_a_file_no_area_names_is_the_default_and_security_beats_an_area() -> None:
    rank = tool.Ranking(
        ranking_of(
            security=["tests/test_s*.py"],
            areas=[area("slow", "extended", "tests/test_s*.py")],
        )
    )
    assert rank.file_tier("tests/test_other.py") == ("core", "(default)")
    assert rank.file_tier("tests/test_sso.py") == ("core", "security")
    assert rank.test_tier("tests/test_sso.py::test_a", marked="extended") == "core"


def test_the_marker_beats_the_exception_and_the_exception_beats_the_area() -> None:
    rank = tool.Ranking(
        ranking_of(
            areas=[area("rare", "extended", "tests/test_r.py")],
            tests={"tests/test_r.py::test_kept": "core"},
        )
    )
    assert rank.test_tier("tests/test_r.py::test_other") == "extended"
    assert rank.test_tier("tests/test_r.py::test_kept") == "core"
    assert rank.test_tier("tests/test_r.py::test_kept", marked="extended") == "extended"
    assert rank.test_tier("tests/test_r.py::test_other", marked="core") == "core"


def test_an_exception_covers_the_parametrized_and_class_tests_and_the_longest_entry_wins() -> None:
    rank = tool.Ranking(
        ranking_of(
            areas=[area("rare", "extended", "tests/test_r.py")],
            tests={
                "tests/test_r.py::TestGroup": "core",
                "tests/test_r.py::TestGroup::test_one": "extended",
                "tests/test_r.py::test_many": "core",
            },
        )
    )
    assert rank.test_tier("tests/test_r.py::test_many[3]") == "core"
    assert rank.test_tier("tests/test_r.py::test_many_more") == "extended"  # not the same name
    assert rank.test_tier("tests/test_r.py::TestGroup::test_two") == "core"
    assert rank.test_tier("tests/test_r.py::TestGroup::test_one[a]") == "extended"


def test_markers_in_the_source_are_found_on_a_function_a_class_and_the_module() -> None:
    text = (
        "import pytest\n"
        "pytestmark = pytest.mark.slow\n"
        "@pytest.mark.extended\n"
        "def test_a(): pass\n"
        "def test_plain(): pass\n"
        "@pytest.mark.core\n"
        "class TestG:\n"
        "    def test_b(self): pass\n"
    )
    assert dict(tool.source_markers(text)) == {"test_a": {"extended"}, "TestG::test_b": {"core"}}
    assert dict(
        tool.source_markers(
            "import pytest\npytestmark = [pytest.mark.extended]\ndef test_a(): pass\n"
        )
    ) == {"test_a": {"extended"}}


# ── the check ────────────────────────────────────────────────────────────────


def test_a_new_file_without_an_area_runs_as_core_and_strict_makes_it_an_error(
    repo: Callable[..., None], capsys: pytest.CaptureFixture[str]
) -> None:
    repo(
        {"tests/test_old.py": THREE_TESTS, "tests/test_new.py": THREE_TESTS},
        ranking_of(areas=[area("old", "extended", "tests/test_old.py")]),
    )
    assert tool.check(strict=False) == 0
    assert "tests/test_new.py" in capsys.readouterr().err  # named, not silent
    assert tool.files_of("core") == ["tests/test_new.py"]
    assert tool.check(strict=True) == 1
    assert "a test file is in no area" in capsys.readouterr().err


def test_a_pattern_without_a_file_is_a_warning_and_not_an_error(
    repo: Callable[..., None], capsys: pytest.CaptureFixture[str]
) -> None:
    repo(
        {"tests/test_a.py": THREE_TESTS},
        ranking_of(areas=[area("all", "core", "tests/test_a.py", "tests/test_gone.py")]),
    )
    assert tool.check(strict=True) == 0
    assert "the pattern 'tests/test_gone.py' matches no test file" in capsys.readouterr().err


def test_a_shadowed_area_is_reported_because_its_files_are_taken_by_an_earlier_one(
    repo: Callable[..., None], capsys: pytest.CaptureFixture[str]
) -> None:
    repo(
        {"tests/test_a.py": THREE_TESTS},
        ranking_of(
            areas=[area("first", "core", "tests/*"), area("second", "extended", "tests/test_a.py")]
        ),
    )
    assert tool.check(strict=True) == 0
    assert "area 'second' is empty" in capsys.readouterr().err


def test_a_security_file_cannot_be_ranked_extended_by_an_area_an_exception_or_a_marker(
    repo: Callable[..., None], capsys: pytest.CaptureFixture[str]
) -> None:
    marked = "import pytest\n\n\n@pytest.mark.extended\ndef test_a():\n    pass\n"
    repo(
        {
            "tests/test_sec.py": THREE_TESTS,
            "tests/test_sec2.py": marked,
            "tests/test_sec3.py": THREE_TESTS,
        },
        ranking_of(
            security=["tests/test_sec*.py"],
            areas=[area("rare", "extended", "tests/test_sec.py")],
            tests={"tests/test_sec3.py::test_a": "extended"},
        ),
    )
    assert tool.check(strict=True) == 1
    err = capsys.readouterr().err
    assert "tests/test_sec.py is a security file and the area 'rare' says extended" in err
    assert "the exception 'tests/test_sec3.py::test_a' makes a security test extended" in err
    assert "tests/test_sec2.py::test_a is a security test marked extended" in err


def test_a_test_with_both_markers_is_an_error(
    repo: Callable[..., None], capsys: pytest.CaptureFixture[str]
) -> None:
    both = "import pytest\n\n\n@pytest.mark.core\n@pytest.mark.extended\ndef test_a():\n    pass\n"
    repo({"tests/test_a.py": both}, ranking_of())
    assert tool.check(strict=False) == 1
    assert "carries both markers core and extended" in capsys.readouterr().err


def test_an_exception_for_a_missing_file_or_test_is_a_warning(
    repo: Callable[..., None], capsys: pytest.CaptureFixture[str]
) -> None:
    repo(
        {"tests/test_a.py": THREE_TESTS},
        ranking_of(
            areas=[area("rare", "extended", "tests/test_a.py")],
            tests={
                "tests/test_gone.py::test_a": "core",
                "tests/test_a.py::test_missing": "core",
                "tests/test_a.py::test_b": "extended",
            },
        ),
    )
    assert tool.check(strict=True) == 0
    err = capsys.readouterr().err
    assert "'tests/test_gone.py::test_a' names a file that does not exist" in err
    assert "'tests/test_a.py::test_missing': no test of that name" in err
    assert "'tests/test_a.py::test_b' says the tier its file has anyway" in err


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"default": "later"}, "'default' must be one of"),
        ({"security": "tests/*"}, "'security' must be a list"),
        ({"areas": [area("x", "soon", "a")]}, "'tier' must be one of"),
        ({"areas": [{"name": "x", "tier": "core", "patterns": ["a"]}]}, "every area says why"),
        (
            {"areas": [{"name": "x", "tier": "core", "patterns": [], "reason": "r"}]},
            "non-empty list",
        ),
        ({"areas": [area("x", "core", "a"), area("x", "core", "b")]}, "appears twice"),
        ({"core_block_tests": -1}, "core_block_tests"),
        ({"core_block_tests": "many"}, "core_block_tests"),
        ({"tests": {"tests/test_a.py": "core"}}, "write it file::test"),
        ({"tests": {"tests/test_a.py::test_a": "maybe"}}, "the tier must be one of"),
    ],
)
def test_a_ranking_that_is_not_valid_is_refused_with_the_reason(
    change: dict[str, Any], message: str, tmp_path: Path
) -> None:
    target = tmp_path / "ci_tiers.json"
    target.write_text(json.dumps(ranking_of(**change)), encoding="utf-8")
    with pytest.raises(tool.TierError, match=message):
        tool.load(target)


def test_a_key_that_appears_twice_in_the_file_is_refused(tmp_path: Path) -> None:
    target = tmp_path / "ci_tiers.json"
    target.write_text('{"default": "core", "default": "core"}', encoding="utf-8")
    with pytest.raises(tool.TierError, match="appears twice"):
        tool.load(target)


# ── the lists, the numbers and the blocks ────────────────────────────────────


def test_a_file_with_an_exception_is_in_both_lists_and_the_numbers_split(
    repo: Callable[..., None],
) -> None:
    repo(
        {"tests/test_mixed.py": THREE_TESTS, "tests/test_rare.py": THREE_TESTS},
        ranking_of(
            areas=[area("rare", "extended", "tests/test_*.py")],
            tests={"tests/test_mixed.py::test_a": "core"},
        ),
    )
    assert tool.files_of("core") == ["tests/test_mixed.py"]
    assert tool.files_of("extended") == ["tests/test_mixed.py", "tests/test_rare.py"]
    mixed = next(f for f in tool.facts() if f.path == "tests/test_mixed.py")
    assert mixed.counts == {"extended": 2, "core": 1}
    assert mixed.seconds_in("core") + mixed.seconds_in("extended") == pytest.approx(mixed.seconds)


def test_a_marker_in_the_source_moves_a_test_and_counts_in_the_numbers(
    repo: Callable[..., None],
) -> None:
    text = "import pytest\n\n\n@pytest.mark.extended\ndef test_a():\n    pass\n\n\ndef test_b():\n    pass\n"
    repo({"tests/test_a.py": text}, ranking_of())
    facts = tool.facts()
    assert [f.counts for f in facts] == [{"core": 1, "extended": 1}]
    assert tool.files_of("extended") == ["tests/test_a.py"]


def _sized_files(
    sizes: list[int], *, group: str = "tests"
) -> tuple[dict[str, str], dict[str, Any]]:
    files = {f"{group}/test_f{i}.py": "def test_a():\n    pass\n" for i in range(len(sizes))}
    entries = {
        path: {"tests": n, "seconds": float(i + 1), "basis": "measured"}
        for i, (path, n) in enumerate(zip(files, sizes, strict=True))
    }
    return files, entries


def test_an_exception_for_a_parametrized_function_moves_all_its_cases(
    repo: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    text = (
        "import pytest\n\n\n@pytest.mark.parametrize('n', [1, 2, 3, 4])\ndef test_many(n):\n    pass\n\n\n"
        "def test_one():\n    pass\n"
    )
    repo(
        {"tests/test_p.py": text},
        ranking_of(
            areas=[area("rare", "extended", "tests/test_p.py")],
            tests={"tests/test_p.py::test_many": "core"},
        ),
    )
    entry = {"tests/test_p.py": {"tests": 5, "seconds": 5.0, "basis": "measured"}}
    monkeypatch.setattr(tool, "shard_entries", lambda: entry)
    (fact,) = tool.facts()
    assert fact.counts == {"extended": 1, "core": 4}
    assert tool.function_counts(text) == {"test_many": 4, "test_one": 1}


def test_core_has_about_the_block_size_in_each_block_and_the_other_tiers_the_blocks_of_the_whole(
    repo: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    files, entries = _sized_files([9, 8, 7, 6, 5, 4])
    repo(files, ranking_of(core_block_tests=10))
    monkeypatch.setattr(tool, "shard_entries", lambda: entries)
    whole = int(tool.shards.load()["groups"]["python"]["blocks"])
    assert tool.block_count("core", "python") == 4  # 39 tests, 10 in a block
    assert tool.block_count("core", "e2e") == 1  # a group with fewer tests is one block
    assert tool.block_count("extended", "python") == whole
    assert tool.block_count("full", "python") == whole
    repo(files, ranking_of())  # no size: the blocks of the whole, as before
    assert tool.block_count("core", "python") == whole


def test_the_matrix_of_a_tier_has_its_own_block_numbers_and_the_full_run_the_whole_ones(
    repo: Callable[..., None], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    files, entries = _sized_files([9, 8, 7, 6, 5, 4])
    repo(files, ranking_of(core_block_tests=10))
    monkeypatch.setattr(tool, "shard_entries", lambda: entries)
    assert tool.matrix("core").splitlines() == [
        "python=[1, 2, 3, 4]",
        "e2e=[1]",
        "python_count=4",
        "e2e_count=1",
    ]
    whole = tool.shards.load()["groups"]
    full = tool.matrix("full").splitlines()
    assert full[-2:] == [
        f"python_count={whole['python']['blocks']}",
        f"e2e_count={whole['e2e']['blocks']}",
    ]
    monkeypatch.setattr(sys, "argv", ["tier_tests.py", "--matrix", "core"])
    assert tool.main() == 0
    assert capsys.readouterr().out == tool.matrix("core") + "\n"


def test_the_committed_block_size_gives_blocks_of_about_five_hundred_tests() -> None:
    assert tool.load()["core_block_tests"] == 500
    n = tool.block_count("core", "python")
    rules = set(tool.shards.load()["groups"]["rules"]["files"])
    tests = sum(
        f.counts["core"] for f in tool.facts() if f.group == "python" and f.path not in rules
    )
    assert (n - 1) * 500 < tests <= n * 500


def test_the_blocks_of_a_tier_hold_each_file_of_it_once_and_the_same_every_time() -> None:
    for tier in tool.TIERS:
        for group in tool.GROUPS:
            n = 4
            blocks = [tool.select(tier, group, f"{i}/{n}") for i in range(1, n + 1)]
            chosen = [p for b in blocks for p in b]
            rules = (
                set(tool.shards.load()["groups"]["rules"]["files"]) if group == "python" else set()
            )
            assert sorted(chosen) == sorted(set(tool.files_of(tier, group)) - rules), (tier, group)
            assert blocks == [tool.select(tier, group, f"{i}/{n}") for i in range(1, n + 1)]


def test_the_blocks_of_a_tier_are_about_as_long_as_each_other() -> None:
    blocks = tool.blocks_of("extended", "python", 4)
    seconds = [tool.block_seconds("extended", b) for b in blocks]
    assert max(seconds) - min(seconds) < 0.1 * max(seconds)  # greedy, longest file first


def test_the_blocks_of_core_are_about_as_long_as_each_other() -> None:
    blocks = tool.blocks_of("core", "python", tool.block_count("core", "python"))
    seconds = [tool.block_seconds("core", b) for b in blocks]
    by_path = {f.path: f for f in tool.facts()}
    longest_file = max(by_path[p].seconds_in("core") for b in blocks for p in b)
    # greedy, longest file first: no block is longer than the shortest by more than the longest single file
    assert max(seconds) - min(seconds) <= longest_file
    assert max(seconds) - min(seconds) < 0.1 * max(seconds)


def test_a_block_that_does_not_exist_is_refused() -> None:
    with pytest.raises(SystemExit, match="block 5 of 4 does not exist"):
        tool.select("core", "python", "5/4")
    with pytest.raises(SystemExit, match="written i/N"):
        tool.select("core", "python", "two")


def test_the_marker_expression_keeps_the_browser_tests_apart_from_the_others() -> None:
    assert tool.marker_expression("core", "python") == "not e2e and core"
    assert tool.marker_expression("extended", "e2e") == "e2e and extended"


def test_the_listing_and_the_marker_of_the_command_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def run(*args: str) -> str:
        monkeypatch.setattr(sys, "argv", ["tier_tests.py", *args])
        assert tool.main() == 0
        return capsys.readouterr().out

    assert run("--tier", "core", "--marker", "python") == "not e2e and core\n"
    assert run("--tier", "full", "--marker", "e2e") == "e2e\n"
    full = run("--tier", "full").split()
    assert full == tool.shards.discover()  # the full run is every file
    core_e2e = run("--tier", "core", "--group", "e2e").split()
    assert core_e2e and all(p.startswith("tests/e2e/") for p in core_e2e)
    assert "extended" in run()  # the distribution names both tiers


def test_the_full_run_takes_the_blocks_of_the_whole_and_the_gate_keeps_its_rule_tests(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """tier full is core plus extended in the blocks of tests/ci_shards.json, so its --verify stays the one of the whole."""

    def run(*args: str) -> list[str]:
        monkeypatch.setattr(sys, "argv", ["tier_tests.py", *args])
        assert tool.main() == 0
        return capsys.readouterr().out.split()

    for group in ("python", "e2e"):
        n = int(tool.shards.load()["groups"][group]["blocks"])
        for i in range(1, n + 1):
            assert run("--select", "full", group, f"{i}/{n}") == tool.shards.select(
                group, f"{i}/{n}"
            )
    assert run("--select", "full", "rules", "1/1") == tool.shards.select("rules", "1/1")
    # a tier other than full has no rules group: they stay in the gate for every tier
    monkeypatch.setattr(sys, "argv", ["tier_tests.py", "--select", "core", "rules", "1/1"])
    with pytest.raises(SystemExit, match="GROUP"):
        tool.main()


# ── verify and the marker hook ───────────────────────────────────────────────


def test_ids_equal_up_to_an_unstable_parameter_are_the_same_tests() -> None:
    assert tool._same_ids(["a::t[1]", "a::u"], ["a::u", "a::t[1]"])
    assert tool._same_ids(["a::t[1]"], ["a::t[2]"])  # the parameter came from the time
    assert not tool._same_ids(["a::t[1]", "a::u"], ["a::t[1]"])  # a test lost
    assert not tool._same_ids(["a::t[1]"], ["a::t[1]", "a::t[1]"])  # a test twice


class _Item:
    def __init__(self, nodeid: str, *marks: str) -> None:
        self.nodeid = nodeid
        self.marks = list(marks)

    def get_closest_marker(self, name: str) -> object | None:
        return object() if name in self.marks else None

    def add_marker(self, mark: Any) -> None:
        self.marks.append(mark.name)


def test_every_test_gets_the_marker_of_its_tier_and_nothing_is_deselected() -> None:
    rank = tool.ranking()
    some_extended = next(p for p in tool.files_of("extended") if rank.file_tier(p)[0] == "extended")
    items = [_Item("tests/test_health.py::test_a"), _Item(f"{some_extended}::test_a")]
    before = list(items)
    root_conftest.pytest_collection_modifyitems(items)  # type: ignore[arg-type]
    assert items == before  # the same tests in the same order
    assert items[0].marks == ["core"]
    assert items[1].marks == ["extended"]


def test_a_marker_on_the_test_is_kept_and_a_test_cannot_have_both_or_make_security_extended() -> (
    None
):
    kept = _Item("tests/test_health.py::test_a", "extended")
    root_conftest.pytest_collection_modifyitems([kept])  # type: ignore[list-item]
    assert kept.marks == ["extended"]
    both = _Item("tests/test_health.py::test_a", "core", "extended")
    with pytest.raises(pytest.UsageError, match="marked core and extended"):
        root_conftest.pytest_collection_modifyitems([both])  # type: ignore[list-item]
    secure = _Item("tests/test_security.py::test_a", "extended")
    with pytest.raises(pytest.UsageError, match="a security test is always core"):
        root_conftest.pytest_collection_modifyitems([secure])  # type: ignore[list-item]


def test_the_registered_markers_do_not_warn_under_strict_markers(
    pytestconfig: pytest.Config,
) -> None:
    registered = {line.split(":", 1)[0] for line in pytestconfig.getini("markers")}
    assert {"core", "extended", "e2e"} <= registered
    assert tool.TIERS == ("core", "extended")


def test_the_blocks_of_core_are_even_in_time_while_their_number_follows_the_tests(
    repo: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    # six files of 40, 10, 10, 10, 10, 10 s and 5, 4, 3, 2, 2, 1 tests: by tests the 40 s file would share a block
    files, _ = _sized_files([5, 4, 3, 2, 2, 1])
    entries = {
        path: {"tests": n, "seconds": s, "basis": "measured"}
        for (path, n), s in zip(
            zip(files, [5, 4, 3, 2, 2, 1], strict=True), [40.0, 10, 10, 10, 10, 10], strict=True
        )
    }
    repo(files, ranking_of(core_block_tests=9))
    monkeypatch.setattr(tool, "shard_entries", lambda: entries)
    count = tool.block_count("core", "python")
    assert count == 2  # 17 tests, 9 in a block: the number of blocks still follows the tests
    blocks = tool.blocks_of("core", "python", count)
    seconds = sorted(tool.block_seconds("core", b) for b in blocks)
    assert seconds == [40.0, 50.0]  # the long file is alone, by tests it would have been 9 and 8
    assert sorted(p for b in blocks for p in b) == sorted(files)
    assert blocks == tool.blocks_of("core", "python", count)


def test_a_file_missing_from_the_distribution_weighs_its_tests_times_the_median_of_the_measured_ones(
    repo: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    files = {
        "tests/test_a.py": "def test_a():\n    pass\n",
        "tests/test_new.py": "def test_a():\n    pass\n\n\ndef test_b():\n    pass\n",
    }
    repo(files, ranking_of())
    entries = {"tests/test_a.py": {"tests": 4, "seconds": 12.0, "basis": "measured"}}
    monkeypatch.setattr(tool, "shard_entries", lambda: entries)
    by_path = {f.path: f for f in tool.facts()}
    assert by_path["tests/test_new.py"].seconds == 6.0  # 3 s per test, 2 tests
    assert by_path["tests/test_new.py"].basis == "estimate"
