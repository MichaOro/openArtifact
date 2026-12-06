"""tools/test_blocks.py: the Python tests run in blocks, each in a fresh process, with the peak memory of every block measured and
a budget per block. No test here starts pytest: the runner is a fake that answers with an exit code and a peak, and one test runs
a small child process to prove that the real runner reads the peak of that process."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import threading
from collections.abc import Mapping
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "tools" / "test_blocks.py"
_SPEC = importlib.util.spec_from_file_location("test_blocks_tool", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
tool = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = tool
_SPEC.loader.exec_module(tool)

COUNTS = {
    f"tests/test_f{i:02}.py": n for i, n in enumerate([700, 600, 500, 400, 300, 300, 200, 100], 1)
}


class FakeRunner:
    """Records every command; answers (exit code, peak kB) per block slug (found in the command) and writes the files a real run
    writes (a log line, a coverage data file), so that the tool finds them."""

    def __init__(
        self, peaks_mb: Mapping[str, float] | None = None, codes: dict[str, int] | None = None
    ) -> None:
        self.commands: list[list[str]] = []
        self.peaks = peaks_mb or {}
        self.codes = codes or {}

    def __call__(self, cmd: list[str], log: Path) -> tuple[int, int]:
        self.commands.append(cmd)
        log.write_text("12 passed in 1.00s\n", encoding="utf-8")
        for word in cmd:
            if word.startswith("--data-file=") and ".coverage." in word:
                Path(word.split("=", 1)[1]).write_text("data", encoding="utf-8")
        slug = next(
            (s for s in ("rules", "python-1", "python-2", "python-3") if any(s in c for c in cmd)),
            "",
        )
        return self.codes.get(slug, 0), int(self.peaks.get(slug, 300) * 1024)


@pytest.fixture
def fake_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tool, "test_counts", lambda: dict(COUNTS))


def run(argv: list[str], runner: FakeRunner | None = None, **kw: object) -> int:
    return int(tool.main(argv, runner=runner or FakeRunner(), **kw))


# ── the plan ─────────────────────────────────────────────────────────────────


def test_the_number_of_blocks_follows_the_number_of_tests() -> None:
    assert len(tool.plan_blocks(COUNTS, max_tests=2000)) == 2  # 3100 tests
    assert len(tool.plan_blocks(COUNTS, max_tests=1000)) == 4
    assert len(tool.plan_blocks(COUNTS, max_tests=100000)) == 1
    doubled = {f"{p}.b": n for p, n in COUNTS.items()} | COUNTS
    assert len(tool.plan_blocks(doubled, max_tests=2000)) == 4  # twice the tests, twice the blocks


def test_every_file_is_in_exactly_one_block_and_the_blocks_are_about_even() -> None:
    blocks = tool.plan_blocks(COUNTS, max_tests=1000)
    assert sorted(f for b in blocks for f in b) == sorted(COUNTS)
    sizes = [sum(COUNTS[f] for f in b) for b in blocks]
    assert max(sizes) <= 1000 and min(sizes) >= 600


def test_a_forced_number_of_blocks_never_makes_an_empty_block() -> None:
    blocks = tool.plan_blocks(COUNTS, max_tests=2000, blocks=50)
    assert len(blocks) == len(COUNTS) and all(blocks)


def test_a_block_size_below_one_is_refused() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        tool.plan_blocks(COUNTS, max_tests=0)


def test_the_real_plan_holds_every_python_test_file_once_and_no_block_is_far_over_the_size() -> (
    None
):
    blocks = tool.make_blocks(tool.DEFAULT_MAX_TESTS, None, with_rules=True)
    assert blocks[0].name == "rules"
    files = [f for b in blocks for f in b.files]
    assert len(files) == len(set(files))
    expected = tool.shards.group_files(tool.shards.load(), tool.shards.discover())
    assert sorted(files) == sorted(expected["rules"] + expected["python"])
    # the largest file is a few hundred tests: "about 2000", not exactly
    assert all(b.tests <= tool.DEFAULT_MAX_TESTS * 1.25 for b in blocks[1:])


# ── the commands and the dry run ─────────────────────────────────────────────


def test_a_dry_run_prints_the_plan_and_the_commands_and_starts_nothing(
    fake_plan: None, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    runner = FakeRunner()
    out = tmp_path / "out"
    code = run(["--dry-run", "--no-rules", "--max-tests", "1000", "--out", str(out)], runner)
    text = capsys.readouterr().out
    assert code == 0
    assert runner.commands == []
    assert not out.exists()  # nothing is written either
    assert "3100 Python tests in 4 block(s)" in text
    assert text.count("-m pytest") == 4
    assert "coverage combine" in text and "coverage report" in text


def test_the_command_of_a_block_has_the_cap_the_cores_the_coverage_file_and_the_files() -> None:
    block = tool.Block("python 2/4", "python-2", ["tests/test_a.py", "tests/test_b.py"], 3)
    cmd = tool.block_command(block, Path("/o"), coverage=True, cores="2,3", cap_mb=1024)
    assert cmd[:8] == [
        "systemd-run",
        "--user",
        "--scope",
        "-q",
        "-p",
        "MemoryMax=1024M",
        "-p",
        "MemorySwapMax=0",
    ]
    assert cmd[8:11] == ["taskset", "-c", "2,3"]
    assert "--data-file=/o/.coverage.python-2" in cmd
    assert cmd[-2:] == ["tests/test_a.py", "tests/test_b.py"]
    plain = tool.block_command(block, Path("/o"), coverage=False, cores=None, cap_mb=None)
    assert plain[0] == sys.executable and "coverage" not in plain and "systemd-run" not in plain


def test_the_cap_is_skipped_with_a_message_where_systemd_run_is_missing_or_unusable(
    fake_plan: None, tmp_path: Path
) -> None:
    out = tmp_path / "a"
    runner = FakeRunner()
    assert (
        run(["--no-rules", "--cap-mb", "900", "--out", str(out)], runner, which=lambda _: None) == 0
    )
    assert all("systemd-run" not in c for cmd in runner.commands for c in cmd)
    assert "memory cap skipped: systemd-run is not installed" in (out / "blocks.md").read_text()

    out = tmp_path / "b"
    runner = FakeRunner()
    code = run(
        ["--no-rules", "--cap-mb", "900", "--out", str(out)],
        runner,
        which=lambda n: f"/bin/{n}",
        probe=lambda _: False,
    )
    assert code == 0
    assert all("systemd-run" not in c for cmd in runner.commands for c in cmd)
    assert "no user session" in (out / "blocks.md").read_text()

    out = tmp_path / "c"
    runner = FakeRunner()
    run(
        ["--no-rules", "--cap-mb", "900", "--out", str(out)],
        runner,
        which=lambda n: f"/bin/{n}",
        probe=lambda _: True,
    )
    assert runner.commands[0][0] == "systemd-run" and "MemoryMax=900M" in runner.commands[0]


# ── memory figure and budget ─────────────────────────────────────────────────


def test_the_peak_of_each_block_is_in_the_summary_and_the_run_is_green_inside_the_budget(
    fake_plan: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = FakeRunner(peaks_mb={"python-1": 800, "python-2": 1200})
    assert run(["--no-rules", "--max-tests", "1600", "--out", str(tmp_path)], runner) == 0
    text = (tmp_path / "blocks.md").read_text()
    assert "| python 1/2 |" in text and "| 800 MB |" in text and "| 1200 MB |" in text
    assert "Highest peak memory: 1200 MB in block python 2/2 (budget per block 1536 MB)" in text
    assert text in capsys.readouterr().out


def test_a_block_over_the_budget_fails_the_run_and_is_named(
    fake_plan: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = FakeRunner(peaks_mb={"python-1": 400, "python-2": 1700})
    code = run(["--no-rules", "--max-tests", "1600", "--out", str(tmp_path)], runner)
    err = capsys.readouterr().err
    assert code == 1
    assert "block python 2/2 used 1700 MB, over the budget of 1536 MB per block" in err
    assert "python 1/2" not in err


def test_the_budget_is_adjustable_by_option_and_by_environment(
    fake_plan: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    peaks = {"python-1": 700, "python-2": 700}
    assert (
        run(
            [
                "--no-rules",
                "--max-tests",
                "1600",
                "--budget-mb",
                "600",
                "--out",
                str(tmp_path / "a"),
            ],
            FakeRunner(peaks),
        )
        == 1
    )
    monkeypatch.setenv("OA_BLOCK_BUDGET_MB", "600")
    assert (
        run(["--no-rules", "--max-tests", "1600", "--out", str(tmp_path / "b")], FakeRunner(peaks))
        == 1
    )
    monkeypatch.setenv("OA_BLOCK_BUDGET_MB", "800")
    assert (
        run(["--no-rules", "--max-tests", "1600", "--out", str(tmp_path / "c")], FakeRunner(peaks))
        == 0
    )


def test_a_red_block_fails_the_run_but_the_other_blocks_still_run(
    fake_plan: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = FakeRunner(codes={"python-1": 1})
    code = run(["--no-rules", "--max-tests", "1600", "--out", str(tmp_path)], runner)
    assert code == 1
    assert "block python 1/2 is red (exit 1)" in capsys.readouterr().err
    assert sum("-m pytest" in " ".join(c) for c in runner.commands) == 2


def test_the_summary_goes_to_the_job_summary_of_a_github_run(
    fake_plan: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "step.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(target))
    run(["--no-rules", "--out", str(tmp_path / "o")])
    assert "Highest peak memory" in target.read_text()


# ── coverage ─────────────────────────────────────────────────────────────────


def test_the_coverage_of_all_blocks_is_put_together_and_the_bar_stays_for_a_whole_run(
    fake_plan: None, tmp_path: Path
) -> None:
    runner = FakeRunner()
    assert run(["--no-rules", "--max-tests", "1600", "--out", str(tmp_path)], runner) == 0
    combine, report = runner.commands[-2:]
    assert combine[3] == "combine"
    assert [Path(c).name for c in combine if ".coverage." in c and "--data-file" not in c] == [
        ".coverage.python-1",
        ".coverage.python-2",
    ]
    assert report[3] == "report" and "--fail-under=0" not in report


def test_a_run_of_one_block_reports_coverage_without_the_bar(
    fake_plan: None, tmp_path: Path
) -> None:
    runner = FakeRunner()
    assert (
        run(["--no-rules", "--max-tests", "1600", "--only", "2", "--out", str(tmp_path)], runner)
        == 0
    )
    assert sum("-m pytest" in " ".join(c) for c in runner.commands) == 1
    assert "--fail-under=0" in runner.commands[-1]
    assert any("python-2" in c for c in runner.commands[0])


def test_no_coverage_runs_plain_pytest_and_does_not_combine(
    fake_plan: None, tmp_path: Path
) -> None:
    runner = FakeRunner()
    assert run(["--no-rules", "--no-coverage", "--out", str(tmp_path)], runner) == 0
    assert all(c != "coverage" for cmd in runner.commands for c in cmd)


def test_a_block_that_does_not_exist_is_refused(
    fake_plan: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(["--no-rules", "--only", "9", "--out", str(tmp_path)]) == 2
    assert "block 9 does not exist" in capsys.readouterr().err


# ── blocks at the same time ──────────────────────────────────────────────────


class MeetingRunner(FakeRunner):
    """Every block of pytest waits until another one is inside the runner too: it only gets through when two run at once."""

    def __init__(self, parties: int) -> None:
        super().__init__()
        self.meeting = threading.Barrier(parties, timeout=20)

    def __call__(self, cmd: list[str], log: Path) -> tuple[int, int]:
        if "pytest" in cmd:
            self.meeting.wait()
        return super().__call__(cmd, log)


def test_the_cores_are_shared_out_between_the_blocks_that_run_at_the_same_time() -> None:
    assert tool.split_cores("0,1,2,3", 2) == (["0,1", "2,3"], True)
    assert tool.split_cores("2-5,8", 2) == (["2,3,4", "5,8"], True)
    assert tool.split_cores(None, 3) == ([None, None, None], True)
    assert tool.split_cores("0,1", 1) == (["0,1"], True)
    assert tool.split_cores("2,3", 3) == (["2,3", "2,3", "2,3"], False)  # not enough: all share
    with pytest.raises(ValueError, match="not a list of cores"):
        tool.split_cores("2,x", 2)
    with pytest.raises(ValueError, match="not a list of cores"):
        tool.split_cores("5-2", 2)


def test_blocks_run_at_the_same_time_each_on_cores_of_its_own(
    fake_plan: None, tmp_path: Path
) -> None:
    runner = MeetingRunner(parties=2)  # sequential blocks would time out at the barrier
    code = run(
        [
            "--no-rules",
            "--max-tests",
            "1600",
            "--parallel",
            "2",
            "--cores",
            "0,1,2,3",
            "--no-coverage",
            "--out",
            str(tmp_path),
        ],
        runner,
        which=lambda n: f"/bin/{n}",
        available_mb=lambda: 64000,
    )
    assert code == 0
    pinned = sorted(c[c.index("-c") + 1] for c in runner.commands if "taskset" in c)
    assert pinned == ["0,1", "2,3"]
    text = (tmp_path / "blocks.md").read_text()
    assert (
        "| python 1/2 |" in text and "| python 2/2 |" in text
    )  # the table keeps the order of the plan


def test_one_block_at_a_time_is_the_default_and_checks_no_memory(
    fake_plan: None, tmp_path: Path
) -> None:
    runner = FakeRunner()
    assert (
        run(
            ["--no-rules", "--max-tests", "1600", "--out", str(tmp_path)],
            runner,
            available_mb=lambda: 0,
        )
        == 0
    )
    assert sum("-m pytest" in " ".join(c) for c in runner.commands) == 2


def test_blocks_at_the_same_time_are_refused_when_their_budgets_do_not_fit_the_memory(
    fake_plan: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = FakeRunner()
    code = run(
        ["--no-rules", "--max-tests", "1600", "--parallel", "2", "--out", str(tmp_path)],
        runner,
        available_mb=lambda: 5000,
    )
    err = capsys.readouterr().err
    assert code == 2
    assert runner.commands == []
    # 2 x 1536 MB = 3072 MB against 5000 MB available minus the floor of 4096 MB = 904 MB
    assert "need up to 3072 MB (2 x 1536 MB)" in err and "only 904 MB can be used" in err


def test_the_cap_and_the_floor_set_what_the_start_check_compares(
    fake_plan: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = ["--no-rules", "--max-tests", "1600", "--parallel", "2", "--no-coverage"]
    # the cap of 2048 MB counts instead of the budget: 4096 MB do not fit into 8000 - 4096
    refused = run(
        [*base, "--cap-mb", "2048", "--out", str(tmp_path / "a")],
        FakeRunner(),
        which=lambda n: f"/bin/{n}",
        probe=lambda _: True,
        available_mb=lambda: 8000,
    )
    assert refused == 2 and "need up to 4096 MB (2 x 2048 MB)" in capsys.readouterr().err
    # a lower floor lets the same run start
    started = run(
        [*base, "--cap-mb", "2048", "--floor-mb", "3000", "--out", str(tmp_path / "b")],
        MeetingRunner(parties=2),
        which=lambda n: f"/bin/{n}",
        probe=lambda _: True,
        available_mb=lambda: 8000,
    )
    assert started == 0


def test_the_summary_adds_the_peaks_of_the_blocks_that_ran_together(
    fake_plan: None, tmp_path: Path
) -> None:
    runner = MeetingRunner(parties=2)
    runner.peaks = {"python-1": 800, "python-2": 1200}
    code = run(
        [
            "--no-rules",
            "--max-tests",
            "1600",
            "--parallel",
            "2",
            "--no-coverage",
            "--out",
            str(tmp_path),
        ],
        runner,
        available_mb=lambda: 64000,
    )
    text = (tmp_path / "blocks.md").read_text()
    assert code == 0
    assert "Sum of the peaks of all blocks: 2000 MB" in text
    assert "so at most 2000 MB (the 2 largest) were in use together" in text
    assert "2 blocks at the same time need up to 3072 MB" in text
    sequential = tmp_path / "s"
    run(["--no-rules", "--max-tests", "1600", "--out", str(sequential)])
    assert "Sum of the peaks" not in (sequential / "blocks.md").read_text()


def test_a_dry_run_shows_the_cores_of_every_block(
    fake_plan: None, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    code = run(
        [
            "--dry-run",
            "--no-rules",
            "--max-tests",
            "1600",
            "--parallel",
            "2",
            "--no-coverage",
            "--cores",
            "0,1,2,3",
            "--out",
            str(tmp_path),
        ],
        which=lambda n: f"/bin/{n}",
        available_mb=lambda: 1,  # a dry run starts nothing, so it never refuses
    )
    text = capsys.readouterr().out
    assert code == 0
    assert "taskset -c 0,1 " in text and "taskset -c 2,3 " in text


# ── the real runner ──────────────────────────────────────────────────────────


#: The runner runs in a small process of its own here: the peak of a child starts at the high-water mark of the process that started
#: it (a fork shares or copies its memory map up to the exec), so run from the pytest process, which has held a whole block of
#: tests, the figure would be that process's and could not show a child of 120 MB.
_MEASURING_PROCESS = (
    "import importlib.util, json, sys; from pathlib import Path\n"
    "spec = importlib.util.spec_from_file_location('test_blocks_tool', sys.argv[1])\n"
    "tool = importlib.util.module_from_spec(spec); sys.modules[spec.name] = tool; spec.loader.exec_module(tool)\n"
    "print(json.dumps(tool.run_measured([sys.executable, '-c', sys.argv[2]], Path(sys.argv[3]))))\n"
)


def test_the_real_runner_returns_the_peak_memory_of_the_process_it_ran(tmp_path: Path) -> None:
    """A child that holds about 120 MB: the figure must show it (this is what the budget compares)."""
    code = "b = bytearray(120 * 1024 * 1024); b[::4096] = bytes(len(b[::4096]))"
    log = tmp_path / "child.log"
    done = subprocess.run(
        [sys.executable, "-c", _MEASURING_PROCESS, str(_PATH), code, str(log)],
        capture_output=True,
        text=True,
        check=True,
    )
    rc, peak_kb = json.loads(done.stdout)
    assert rc == 0
    assert (
        120 * 1024 <= peak_kb < 120 * 1024 + 150 * 1024
    )  # the buffer plus the interpreter, not a figure of another process
    rc, _ = tool.run_measured([sys.executable, "-c", "raise SystemExit(3)"], log)
    assert rc == 3
