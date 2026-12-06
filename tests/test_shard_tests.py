"""tools/shard_tests.py and tests/ci_shards.json: the CI runs the test files in blocks, and no test may be lost or run twice
because of it (card #441). A file is in exactly one block of exactly one group; a new file is not left out."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

_PATH = Path(__file__).resolve().parents[1] / "tools" / "shard_tests.py"
_SPEC = importlib.util.spec_from_file_location("shard_tests", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
tool = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(tool)


def _blocks_of(group: str) -> dict[int, list[str]]:
    data = tool.load()
    count = int(data["groups"][group]["blocks"])
    return {i: tool.select(group, f"{i}/{count}") for i in range(1, count + 1)}


def test_every_test_file_of_the_repository_runs_in_exactly_one_block_of_one_group() -> None:
    chosen = [f for group in tool.GROUPS for files in _blocks_of(group).values() for f in files]
    assert sorted(chosen) == tool.discover()  # none left out, none twice


def test_the_browser_tests_are_the_group_e2e_and_nothing_else_is() -> None:
    e2e = [f for files in _blocks_of("e2e").values() for f in files]
    others = [f for g in ("rules", "python") for files in _blocks_of(g).values() for f in files]
    assert e2e
    assert all(f.startswith("tests/e2e/") for f in e2e)
    assert not any(f.startswith("tests/e2e/") for f in others)


def test_the_committed_file_is_in_the_form_the_tool_writes() -> None:
    """A hand edit that breaks the one-line-per-file form would make every later regeneration a big diff."""
    assert tool.DISTRIBUTION.read_text(encoding="utf-8") == tool.dump(tool.load())


def test_check_passes_on_the_committed_distribution(capsys: pytest.CaptureFixture[str]) -> None:
    assert tool.check(strict=False) == 0
    assert "each in exactly one block" in capsys.readouterr().out


def _group(blocks: int, files: dict[str, tuple[int, float]]) -> dict[str, Any]:
    return {
        "blocks": blocks,
        "files": {
            p: {"block": b, "tests": 1, "seconds": s, "basis": "measured"}
            for p, (b, s) in files.items()
        },
    }


def test_a_file_that_is_not_in_the_distribution_goes_to_the_lightest_block() -> None:
    group = _group(2, {"tests/a.py": (1, 100.0), "tests/b.py": (2, 10.0)})
    plan = tool.plan(group, ["tests/a.py", "tests/b.py", "tests/test_shard_tests.py"])
    assert plan == {"tests/a.py": 1, "tests/b.py": 2, "tests/test_shard_tests.py": 2}


def test_check_refuses_a_file_in_two_groups(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tool.load()
    some = next(iter(data["groups"]["python"]["files"].items()))
    data["groups"]["e2e"]["files"][some[0]] = some[1]
    monkeypatch.setattr(tool, "load", lambda: data)
    assert tool.check(strict=False) == 1
    assert "is in two groups" in capsys.readouterr().err


def test_check_refuses_a_block_the_group_does_not_have(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tool.load()
    path, entry = next(iter(data["groups"]["python"]["files"].items()))
    entry["block"] = int(data["groups"]["python"]["blocks"]) + 1
    monkeypatch.setattr(tool, "load", lambda: data)
    assert tool.check(strict=False) == 1
    assert f"{path}: block" in capsys.readouterr().err


def test_check_names_a_stale_entry_and_strict_refuses_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tool.load()
    data["groups"]["python"]["files"]["tests/test_gone_for_good.py"] = {
        "block": 1,
        "tests": 1,
        "seconds": 1.0,
        "basis": "estimate",
    }
    monkeypatch.setattr(tool, "load", lambda: data)
    assert tool.check(strict=False) == 0  # the files that exist still run once each
    assert "no longer exist" in capsys.readouterr().err
    assert tool.check(strict=True) == 1


def test_a_number_of_blocks_the_file_does_not_have_is_refused() -> None:
    with pytest.raises(SystemExit, match="not 3"):
        tool.select("python", "1/3")
    with pytest.raises(SystemExit, match="does not exist"):
        tool.select("python", "5/4")


def test_the_blocks_are_balanced_by_seconds_not_by_number_of_files() -> None:
    data = tool.load()
    group = data["groups"]["python"]
    totals = [0.0] * int(group["blocks"])
    for entry in group["files"].values():
        totals[entry["block"] - 1] += entry["seconds"]
    longest = max(e["seconds"] for e in group["files"].values())
    # greedy longest-first: no block is heavier than the lightest by more than the longest single file
    assert max(totals) - min(totals) <= longest


def test_the_times_of_a_junit_file_are_summed_per_test_file(tmp_path: Path) -> None:
    xml = tmp_path / "junit.xml"
    xml.write_text(
        "<testsuites><testsuite>"
        '<testcase classname="tests.test_tasks" name="test_a" time="1.5"/>'
        '<testcase classname="tests.test_tasks.TestX" name="test_b" time="2.0"/>'
        '<testcase classname="tests.e2e.test_dialog" name="test_c" time="3.0"/>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )
    assert tool.read_junit([str(xml)]) == {
        "tests/test_tasks.py": (2, 3.5),
        "tests/e2e/test_dialog.py": (1, 3.0),
    }


def test_the_distribution_file_is_valid_json_with_every_key_once() -> None:
    """A repeated key would silently drop a file from the distribution in a plain json.loads."""
    json.loads(tool.DISTRIBUTION.read_text(encoding="utf-8"), object_pairs_hook=tool._no_duplicates)
    with pytest.raises(ValueError, match="appears twice"):
        json.loads('{"a": 1, "a": 2}', object_pairs_hook=tool._no_duplicates)


# ── the measured run times: tests/ci_durations.json and the distribution made from it ─────────────


@pytest.fixture
def repo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """A small fake repository: test files with the given sources, its own distribution and durations files."""
    root = tmp_path / "repo"
    (root / "tests" / "e2e").mkdir(parents=True)
    monkeypatch.setattr(tool, "ROOT", root)
    monkeypatch.setattr(tool, "DISTRIBUTION", root / "tests" / "ci_shards.json")
    monkeypatch.setattr(tool, "DURATIONS", root / "tests" / "ci_durations.json")
    return root


def _write_tests(root: Path, names: list[str], source: str = "def test_a():\n    pass\n") -> None:
    for name in names:
        (root / name).write_text(source, encoding="utf-8")


def _junit(path: Path, *suites: list[tuple[str, str, float, bool]]) -> Path:
    """One JUnit file: a ``<testsuite>`` per list of (classname, name, time, skipped)."""
    body = ""
    for cases in suites:
        body += "<testsuite>"
        for classname, name, seconds, skipped in cases:
            inner = '<skipped type="pytest.skip" message="no docker"/>' if skipped else ""
            body += f'<testcase classname="{classname}" name="{name}" time="{seconds}">{inner}</testcase>'
        body += "</testsuite>"
    path.write_text(f"<testsuites>{body}</testsuites>", encoding="utf-8")
    return path


def test_the_durations_are_the_times_of_the_test_cases_summed_per_file_and_skipped_tests_count_nothing(
    repo: Path, tmp_path: Path
) -> None:
    _write_tests(repo, ["tests/test_a.py", "tests/test_b.py", "tests/e2e/test_c.py"])
    xml = _junit(
        tmp_path / "junit.xml",
        # a file in two <testsuite> elements, a class inside a file, a skipped test that still reports a time
        [("tests.test_a", "t1", 1.04, False), ("tests.test_b.TestX", "t2", 2.0, False)],
        [("tests.test_a", "t3", 2.02, False), ("tests.test_a", "t4", 9.0, True)],
        [("tests.e2e.test_c", "t5", 0.449, False)],
    )
    notes: list[str] = []
    found = tool.durations_from_junit([xml], notes)
    assert found == {"tests/test_a.py": 3.1, "tests/test_b.py": 2.0, "tests/e2e/test_c.py": 0.4}
    assert notes == []


def test_a_directory_of_junit_files_is_read_through_all_its_folders_in_a_fixed_order(
    repo: Path, tmp_path: Path
) -> None:
    run = tmp_path / "run"
    (run / "x").mkdir(parents=True)
    (run / "y" / "junit").mkdir(parents=True)
    _write_tests(repo, ["tests/test_a.py", "tests/test_b.py"])
    _junit(run / "y" / "junit" / "python-2.xml", [("tests.test_b", "t", 2.0, False)])
    _junit(run / "x" / "python-1.xml", [("tests.test_a", "t", 1.0, False)])
    (run / "x" / "notes.txt").write_text("not a junit file", encoding="utf-8")
    assert [p.name for p in tool.junit_paths([str(run)])] == ["python-1.xml", "python-2.xml"]
    assert tool.durations_from_junit(tool.junit_paths([str(run)]), []) == {
        "tests/test_a.py": 1.0,
        "tests/test_b.py": 2.0,
    }


def test_a_test_file_in_the_junit_data_that_the_repository_does_not_have_is_ignored_with_a_note(
    repo: Path, tmp_path: Path
) -> None:
    _write_tests(repo, ["tests/test_a.py"])
    xml = _junit(
        tmp_path / "junit.xml",
        [("tests.test_a", "t", 1.0, False), ("tests.test_gone", "t", 40.0, False)],
    )
    notes: list[str] = []
    assert tool.durations_from_junit([xml], notes) == {"tests/test_a.py": 1.0}
    assert len(notes) == 1
    assert "tests.test_gone" in notes[0]
    assert "ignored" in notes[0]


def _entries(files: dict[str, int], durations: dict[str, float]) -> dict[str, dict[str, Any]]:
    entries: dict[str, dict[str, Any]] = tool.build_entries(sorted(files), files, durations)
    return entries


def test_a_file_without_a_measurement_gets_its_tests_times_the_median_time_per_test_of_the_measured_files(
    repo: Path,
) -> None:
    _write_tests(
        repo, ["tests/test_a.py", "tests/test_b.py", "tests/test_c.py", "tests/test_new.py"]
    )
    entries = _entries(
        {
            "tests/test_a.py": 10,
            "tests/test_b.py": 10,
            "tests/test_c.py": 10,
            "tests/test_new.py": 7,
        },
        # 1.0, 3.0 and 100.0 s per test: the median is 3.0, the slow file does not drag the estimate up
        {"tests/test_a.py": 10.0, "tests/test_b.py": 30.0, "tests/test_c.py": 1000.0},
    )
    assert entries["tests/test_a.py"] == {"tests": 10, "seconds": 10.0, "basis": "measured"}
    assert entries["tests/test_new.py"] == {"tests": 7, "seconds": 21.0, "basis": "estimate"}


def test_the_median_is_taken_per_kind_of_file_and_a_kind_without_data_falls_back_to_the_rates(
    repo: Path,
) -> None:
    _write_tests(repo, ["tests/test_a.py", "tests/test_new.py", "tests/e2e/test_new_e2e.py"])
    entries = _entries(
        {"tests/test_a.py": 4, "tests/test_new.py": 2, "tests/e2e/test_new_e2e.py": 2},
        {"tests/test_a.py": 8.0},
    )
    assert (
        entries["tests/test_new.py"]["seconds"] == 4.0
    )  # 2 s per test of the measured python file
    # no measured browser test: the rate of the tool (seconds per browser test, see RATES)
    assert entries["tests/e2e/test_new_e2e.py"] == {
        "tests": 2,
        "seconds": round(2 * tool.RATES["e2e"], 1),
        "basis": "estimate",
    }


def test_a_measurement_of_a_file_the_repository_no_longer_has_is_dropped(repo: Path) -> None:
    _write_tests(repo, ["tests/test_a.py"])
    entries = _entries({"tests/test_a.py": 2}, {"tests/test_a.py": 2.0, "tests/test_gone.py": 99.0})
    assert sorted(entries) == ["tests/test_a.py"]


def _args(**parts: Any) -> Any:
    import argparse

    return argparse.Namespace(**{"blocks": None, "junit": None, **parts})


def _counts(monkeypatch: pytest.MonkeyPatch, counts: dict[str, int]) -> None:
    monkeypatch.setattr(tool, "discover", lambda: sorted(counts))
    monkeypatch.setattr(tool, "collect_counts", lambda: counts)


def test_the_distribution_is_balanced_by_the_measured_seconds_with_the_longest_file_alone_when_it_is_longer_than_the_rest(
    repo: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sizes = {"tests/test_big.py": 100.0, **{f"tests/test_s{i}.py": 10.0 for i in range(6)}}
    _write_tests(repo, list(sizes))
    _counts(monkeypatch, dict.fromkeys(sizes, 1))
    xml = _junit(
        tmp_path / "j.xml", [(p[:-3].replace("/", "."), "t", s, False) for p, s in sizes.items()]
    )
    assert tool.regenerate(_args(junit=[str(xml)], blocks=["python=3"])) == 0
    files = tool.load()["groups"]["python"]["files"]
    block_of_big = files["tests/test_big.py"]["block"]
    assert [p for p, e in files.items() if e["block"] == block_of_big] == ["tests/test_big.py"]
    others = [sum(e["seconds"] for e in files.values() if e["block"] == b) for b in (1, 2, 3)]
    assert sorted(others) == [30.0, 30.0, 100.0]


def test_equal_files_fall_into_the_blocks_in_a_fixed_order_and_one_block_takes_everything(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    names = [f"tests/test_t{i}.py" for i in range(4)]
    _write_tests(repo, names)
    _counts(monkeypatch, dict.fromkeys(names, 1))
    tool.DURATIONS.write_text(json.dumps(dict.fromkeys(names, 5.0)), encoding="utf-8")
    assert tool.regenerate(_args(blocks=["python=2"])) == 0
    blocks = {p: e["block"] for p, e in tool.load()["groups"]["python"]["files"].items()}
    assert blocks == {names[0]: 1, names[1]: 2, names[2]: 1, names[3]: 2}
    assert tool.regenerate(_args(blocks=["python=1"])) == 0
    assert {e["block"] for e in tool.load()["groups"]["python"]["files"].values()} == {1}


def test_regenerating_twice_gives_the_same_files_byte_for_byte_and_drops_what_the_repository_lost(
    repo: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    names = ["tests/test_a.py", "tests/test_b.py", "tests/test_c.py", "tests/e2e/test_d.py"]
    _write_tests(repo, names)
    _counts(monkeypatch, {n: 3 for n in names})
    tool.DURATIONS.write_text(
        json.dumps({"tests/test_a.py": 4.0, "tests/test_gone.py": 50.0}), encoding="utf-8"
    )
    xml = _junit(
        tmp_path / "j.xml",
        [("tests.test_b", "t", 2.0, False), ("tests.e2e.test_d", "t", 6.0, False)],
    )
    assert tool.regenerate(_args(junit=[str(xml)])) == 0
    first = (tool.DISTRIBUTION.read_bytes(), tool.DURATIONS.read_bytes())
    # the new measurements are added to the old ones, the file the repository lost is gone, the keys are sorted
    assert json.loads(first[1]) == {
        "tests/e2e/test_d.py": 6.0,
        "tests/test_a.py": 4.0,
        "tests/test_b.py": 2.0,
    }
    assert "test_gone" in capsys.readouterr().out
    assert (
        tool.regenerate(_args()) == 0
    )  # no JUnit this time: the committed durations are the input
    assert (tool.DISTRIBUTION.read_bytes(), tool.DURATIONS.read_bytes()) == first
    assert tool.check(strict=True) == 0


def test_strict_check_names_a_distribution_that_does_not_follow_the_durations(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    names = ["tests/test_a.py", "tests/test_b.py"]
    _write_tests(repo, names)
    _counts(monkeypatch, dict.fromkeys(names, 1))
    tool.DURATIONS.write_text(json.dumps({"tests/test_a.py": 4.0}), encoding="utf-8")
    assert tool.regenerate(_args()) == 0
    capsys.readouterr()
    assert tool.check(strict=True) == 0
    tool.DURATIONS.write_text(json.dumps({"tests/test_a.py": 9.0}), encoding="utf-8")
    assert tool.check(strict=False) == 0  # the blocks are still valid, only not current
    assert tool.check(strict=True) == 1
    assert "durations" in capsys.readouterr().err


def test_a_file_that_is_not_yet_in_the_distribution_is_estimated_like_the_others_in_the_lightest_block(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_tests(
        repo, ["tests/test_new.py"], "def test_a():\n    pass\n\n\ndef test_b():\n    pass\n"
    )
    # (block, seconds) of one test each: 1, 2 and 300 s per test, the median is 2 s, so the new file (2 tests) weighs 4 s
    group = _group(2, {"tests/a.py": (1, 1.0), "tests/b.py": (2, 2.0), "tests/c.py": (1, 300.0)})
    assert tool.estimate_in_group(group, "tests/test_new.py") == (2, 4.0)
    assert (
        tool.plan(group, ["tests/a.py", "tests/b.py", "tests/c.py", "tests/test_new.py"])[
            "tests/test_new.py"
        ]
        == 2
    )  # block 1 holds 301 s, block 2 holds 2 s
