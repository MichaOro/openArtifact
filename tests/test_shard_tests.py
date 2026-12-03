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
