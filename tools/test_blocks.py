#!/usr/bin/env python3
"""Run the Python tests in blocks, one after the other, each block in a fresh process, and watch the memory of each.

The memory of one pytest process grows with the number of tests it ran (the application, the engines and the caches of the
libraries stay in the process). One process for 25,000 tests would not fit the machine, so this tool runs the tests in blocks
and starts every block anew:

    tools/test_blocks.py                      all blocks, one process each, coverage, merged at the end
    tools/test_blocks.py --dry-run            only print the plan and the commands (nothing runs, nothing is written)
    tools/test_blocks.py --max-tests 1000     at most about 1000 tests per block (default 2000, env OA_BLOCK_TESTS)
    tools/test_blocks.py --blocks 6           exactly 6 blocks instead of the number the test count gives
    tools/test_blocks.py --only 3             only block 3 of the plan (the coverage report then has no fail_under)
    tools/test_blocks.py --budget-mb 1536     the peak memory one block may use (default 1536, env OA_BLOCK_BUDGET_MB)
    tools/test_blocks.py --cap-mb 2048        a hard limit per block (systemd-run --user --scope -p MemoryMax=... -p
                                              MemorySwapMax=0): a block that runs away is killed, the host stays responsive;
                                              skipped with a message where systemd-run is not usable (env OA_BLOCK_CAP_MB)
    tools/test_blocks.py --cores 2,3          pin every block to these cores (taskset)
    tools/test_blocks.py --parallel 2         run up to 2 blocks at the same time (see below)
    tools/test_blocks.py --no-coverage        without coverage (the memory figure is then lower than in the CI)
    tools/test_blocks.py [--out DIR]          where the logs, the JUnit files, the coverage data and blocks.md go

How the blocks are made. The number of tests of every file is read from ``tests/ci_shards.json`` (the file the CI blocks
come from), not collected: collecting needs a pytest process that imports every test module, which is the memory this tool
exists to avoid, and ``tools/shard_tests.py --verify`` already proves that file against a collection. A test file that is not
in the file yet is counted by its source (``shard_tests.estimate``). The number of blocks is the test count divided by the
block size, rounded up, and the files are spread over them (the largest file first onto the lightest block, as
``shard_tests.distribute`` does it; here the weight is the number of tests, because the memory follows the tests and not the
seconds). A file is never split. The fast rule tests of the gate run first, as their own block ``rules`` (as in the CI).

The peak memory of a block is the resident-set high-water mark of its process (``ru_maxrss`` that the operating system hands
back when the process is waited for, the largest of the process and of the children it waited for). It is printed at the end,
written into ``blocks.md`` (and appended to the job summary of a GitHub run, ``GITHUB_STEP_SUMMARY``) and compared with the
budget: a block over the budget fails the run and is named. The exit code is 1 for a red block, a block over the budget or a
coverage report below ``fail_under``; the blocks do not stop each other.

Blocks at the same time. ``--parallel N`` runs up to N blocks at once. The budget (or the cap, when one is given) is the
memory of ONE block, so N blocks may need N times as much: before anything starts, N x (cap, else budget) must fit into the
memory the machine has available minus a floor of 4096 MB (``--floor-mb``); if it does not, the tool refuses to start and
prints the numbers. ``--cores`` is split between the blocks that run at once (``--parallel 2 --cores 0,1,2,3`` gives every
block two cores of its own); with fewer cores than blocks they share all of them, and the run says so. The summary adds the sum
of the peaks, which is what the blocks needed together at most.

The coverage data of every block is its own file; at the end they are put together (``coverage combine``) and reported, as the
job "pytest (Python 3.12)" of the CI does it. The browser tests are not part of this tool.
"""

from __future__ import annotations

import argparse
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import shard_tests as shards

ROOT = shards.ROOT
DEFAULT_MAX_TESTS = 2000
DEFAULT_BUDGET_MB = 1536
DEFAULT_FLOOR_MB = 4096  # the memory that must stay free for the rest of the machine

# runner(command, log file) -> (exit code, peak resident memory in kB of the process that ran)
Runner = Callable[[list[str], Path], tuple[int, int]]
Probe = Callable[[int], bool]
Available = Callable[[], float]  # the memory available now, in MB


@dataclass
class Block:
    name: str  # "rules" or "python 2/4"
    slug: str  # for file names: "rules", "python-2"
    files: list[str]
    tests: int


@dataclass
class Result:
    block: Block
    exit_code: int
    seconds: float
    peak_mb: float
    tests_run: int | None
    line: str


# ── the plan ─────────────────────────────────────────────────────────────────


def test_counts() -> dict[str, int]:
    """Python test file -> number of tests, from tests/ci_shards.json (a file not in it: counted by its source)."""
    data = shards.load()
    entries = data["groups"]["python"]["files"]
    found = shards.group_files(data, shards.discover())["python"]
    return {p: int(entries[p]["tests"]) if p in entries else shards.estimate(p)[0] for p in found}


def plan_blocks(
    counts: dict[str, int], max_tests: int, blocks: int | None = None
) -> list[list[str]]:
    """The files spread over as many blocks as the test count needs (``blocks`` forces a number), the largest file first
    onto the block with the fewest tests; each block's files sorted, no empty block."""
    if max_tests < 1:
        raise ValueError("the block size must be at least 1 test")
    if not counts:
        return []
    wanted = blocks if blocks else max(1, math.ceil(sum(counts.values()) / max_tests))
    n = max(1, min(wanted, len(counts)))
    entries = {p: {"seconds": float(t)} for p, t in counts.items()}  # the weight is the test count
    shards.distribute(entries, n)
    out: list[list[str]] = [[] for _ in range(n)]
    for path, entry in entries.items():
        out[int(entry["block"]) - 1].append(path)
    return [sorted(b) for b in out if b]


def make_blocks(max_tests: int, blocks: int | None, with_rules: bool) -> list[Block]:
    data = shards.load()
    result: list[Block] = []
    if with_rules:
        rule_files = shards.select("rules", "1/1")
        rule_entries = data["groups"]["rules"]["files"]
        rule_tests = sum(
            int(rule_entries[p]["tests"]) if p in rule_entries else shards.estimate(p)[0]
            for p in rule_files
        )
        result.append(Block("rules", "rules", rule_files, rule_tests))
    counts = test_counts()
    groups = plan_blocks(counts, max_tests, blocks)
    for i, files in enumerate(groups, 1):
        result.append(
            Block(f"python {i}/{len(groups)}", f"python-{i}", files, sum(counts[p] for p in files))
        )
    return result


# ── the commands ─────────────────────────────────────────────────────────────


def block_command(
    block: Block,
    out: Path,
    *,
    coverage: bool,
    cores: str | None,
    cap_mb: int | None,
) -> list[str]:
    """The command of one block: [systemd-run cap] [taskset] python -m [coverage run] pytest <files>. The flags of pytest are
    those of the CI job (no cache, ``--maxfail=10``) plus a JUnit file from which the number of tests run is read."""
    cmd: list[str] = []
    if cap_mb:
        cmd += [
            "systemd-run",
            "--user",
            "--scope",
            "-q",
            "-p",
            f"MemoryMax={cap_mb}M",
            "-p",
            "MemorySwapMax=0",
        ]
    if cores:
        cmd += ["taskset", "-c", cores]
    cmd += [sys.executable, "-m"]
    if coverage:
        cmd += ["coverage", "run", f"--data-file={out / ('.coverage.' + block.slug)}", "-m"]
    cmd += [
        "pytest",
        "-p",
        "no:cacheprovider",
        "-q",
        "--maxfail=10",
        f"--junitxml={out / (block.slug + '.xml')}",
    ]
    return cmd + block.files


def parse_cores(spec: str) -> list[int]:
    """``"0,1,4-5"`` -> [0, 1, 4, 5]; anything else is refused."""
    found: list[int] = []
    for part in spec.split(","):
        match = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+)\s*)?", part)
        if not match or (match.group(2) and int(match.group(2)) < int(match.group(1))):
            raise ValueError(f"not a list of cores: {spec!r}")
        found += range(int(match.group(1)), int(match.group(2) or match.group(1)) + 1)
    return found


def split_cores(spec: str | None, slots: int) -> tuple[list[str | None], bool]:
    """The cores of every slot (a slot is one block running at a time) and whether every slot got cores of its own. With
    fewer cores than slots every slot gets all of them (False)."""
    if not spec:
        return [None] * slots, True
    cores = parse_cores(spec)
    if len(cores) < slots:
        return [spec] * slots, False
    size, extra = divmod(len(cores), slots)
    groups: list[str | None] = []
    start = 0
    for i in range(slots):
        end = start + size + (1 if i < extra else 0)
        groups.append(",".join(str(c) for c in cores[start:end]))
        start = end
    return groups, True


def memory_available_mb() -> float:
    """MemAvailable of /proc/meminfo in MB (infinite where there is no such file: the check then lets the run start)."""
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) / 1024
    except (OSError, ValueError, IndexError):
        pass
    return math.inf


def parallel_need_mb(slots: int, budget_mb: int, cap_mb: int | None) -> int:
    """What ``slots`` blocks at the same time may take: the cap when one is set (the kernel enforces it), else the budget."""
    return slots * (cap_mb or budget_mb)


def combine_commands(out: Path, slugs: list[str], partial: bool) -> list[list[str]]:
    """Put the data files together and report, as the CI job does; a partial run has no ``fail_under``."""
    py = [sys.executable, "-m", "coverage"]
    data = [str(out / f".coverage.{s}") for s in slugs]
    report = [*py, "report", "--skip-empty", "--sort=cover", f"--data-file={out / '.coverage'}"]
    return [
        [*py, "combine", f"--data-file={out / '.coverage'}", *data],
        report + (["--fail-under=0"] if partial else []),
    ]


def shell_line(cmd: list[str]) -> str:
    return " ".join(
        c if c and all(ch.isalnum() or ch in "-_./=:,+@%" for ch in c) else repr(c) for c in cmd
    )


# ── running and measuring ────────────────────────────────────────────────────


def run_measured(cmd: list[str], log: Path) -> tuple[int, int]:
    """Run a command with its output in ``log`` and return (exit code, peak resident memory in kB of that process). The peak is
    the ``ru_maxrss`` of ``wait4``: of this very process (``systemd-run --scope`` and ``taskset`` replace themselves by the
    command), and of the largest child it waited for."""
    with log.open("wb") as handle:
        proc = subprocess.Popen(cmd, cwd=ROOT, stdout=handle, stderr=subprocess.STDOUT)
        _, status, usage = os.wait4(proc.pid, 0)
    proc.returncode = os.waitstatus_to_exitcode(status)
    # Linux counts kilobytes, macOS bytes
    peak_kb = usage.ru_maxrss // 1024 if sys.platform == "darwin" else usage.ru_maxrss
    return proc.returncode, peak_kb


def probe_cap(cap_mb: int) -> bool:
    """Can a scope with a memory limit be started here (a user session with systemd)?"""
    cmd = [
        "systemd-run",
        "--user",
        "--scope",
        "-q",
        "-p",
        f"MemoryMax={cap_mb}M",
        "-p",
        "MemorySwapMax=0",
        "true",
    ]
    try:
        return subprocess.run(cmd, capture_output=True, check=False, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def tests_in_junit(path: Path) -> int | None:
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return None
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    return sum(int(s.get("tests", "0")) for s in suites)


def result_line(log: Path) -> str:
    """The last line of the log that looks like the summary of pytest."""
    try:
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    for line in reversed(lines):
        if " passed" in line or " failed" in line or " error" in line or "no tests ran" in line:
            return line.strip(" =")
    return lines[-1].strip() if lines else ""


# ── the report ───────────────────────────────────────────────────────────────


def over_budget(results: list[Result], budget_mb: float) -> list[Result]:
    return [r for r in results if r.peak_mb > budget_mb]


def summary(results: list[Result], budget_mb: float, notes: list[str], parallel: int = 1) -> str:
    rows = [
        "| Block | Files | Tests planned | Tests run | Time | Exit | Peak memory | Budget | Result |",
        "|---|--:|--:|--:|--:|--:|--:|---|---|",
    ]
    for r in results:
        run = "?" if r.tests_run is None else str(r.tests_run)
        state = "OVER" if r.peak_mb > budget_mb else "ok"
        rows.append(
            f"| {r.block.name} | {len(r.block.files)} | {r.block.tests} | {run} | {r.seconds:.0f} s | {r.exit_code} "
            f"| {r.peak_mb:.0f} MB | {state} | {r.line[:80].replace('|', '/')} |"
        )
    peak = max(results, key=lambda r: r.peak_mb) if results else None
    lines = ["## Python tests in blocks", "", *rows, ""]
    if peak:
        lines.append(
            f"Highest peak memory: {peak.peak_mb:.0f} MB in block {peak.block.name} (budget per block {budget_mb:.0f} MB)."
        )
    if parallel > 1 and results:
        peaks = sorted((r.peak_mb for r in results), reverse=True)
        lines.append(
            f"Sum of the peaks of all blocks: {sum(peaks):.0f} MB. Up to {parallel} blocks ran at the same time, "
            f"so at most {sum(peaks[:parallel]):.0f} MB (the {min(parallel, len(peaks))} largest) were in use together."
        )
    lines += [f"- {n}" for n in notes]
    return "\n".join(lines)


def verdict(results: list[Result], budget_mb: float) -> int:
    """0 when every block is green and inside the budget; names what is not on stderr."""
    code = 0
    for r in results:
        if r.exit_code != 0:
            print(f"block {r.block.name} is red (exit {r.exit_code}), see its log", file=sys.stderr)
            code = 1
    for r in over_budget(results, budget_mb):
        print(
            f"block {r.block.name} used {r.peak_mb:.0f} MB, over the budget of {budget_mb:.0f} MB per block",
            file=sys.stderr,
        )
        code = 1
    return code


# ── the run ──────────────────────────────────────────────────────────────────


def env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError:
        sys.exit(f"{name} must be a whole number, got {raw!r}")


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--max-tests", type=int, default=env_int("OA_BLOCK_TESTS", DEFAULT_MAX_TESTS))
    ap.add_argument("--blocks", type=int, default=None, help="force the number of Python blocks")
    ap.add_argument(
        "--only",
        type=int,
        default=None,
        help="run only block I of the plan (1-based; 0 is the rule tests)",
    )
    ap.add_argument(
        "--budget-mb", type=int, default=env_int("OA_BLOCK_BUDGET_MB", DEFAULT_BUDGET_MB)
    )
    ap.add_argument("--cap-mb", type=int, default=env_int("OA_BLOCK_CAP_MB", 0) or None)
    ap.add_argument("--cores", default=None, help="pin every block to these cores, for example 2,3")
    ap.add_argument(
        "--parallel",
        type=int,
        default=1,
        help="run up to N blocks at the same time (N x the budget must fit into the available memory)",
    )
    ap.add_argument(
        "--floor-mb",
        type=int,
        default=DEFAULT_FLOOR_MB,
        help="the memory that must stay available for the rest of the machine when blocks run at the same time",
    )
    ap.add_argument("--no-coverage", action="store_true")
    ap.add_argument(
        "--no-rules", action="store_true", help="leave out the block of the fast rule tests"
    )
    ap.add_argument(
        "--dry-run", action="store_true", help="print the plan and the commands, run nothing"
    )
    ap.add_argument(
        "--out", default=None, help="directory for logs, JUnit files, coverage data and blocks.md"
    )
    return ap


def main(
    argv: list[str] | None = None,
    *,
    runner: Runner = run_measured,
    probe: Probe = probe_cap,
    which: Callable[[str], str | None] = shutil.which,
    available_mb: Available = memory_available_mb,
) -> int:
    args = parser().parse_args(argv)
    if args.max_tests < 1 or args.budget_mb < 1 or (args.blocks is not None and args.blocks < 1):
        print("--max-tests, --blocks and --budget-mb must be at least 1", file=sys.stderr)
        return 2
    if args.parallel < 1 or args.floor_mb < 0:
        print("--parallel must be at least 1 and --floor-mb not negative", file=sys.stderr)
        return 2
    blocks = make_blocks(args.max_tests, args.blocks, with_rules=not args.no_rules)
    if args.only is not None:
        offset = 0 if args.no_rules else 1
        index = args.only - 1 + offset
        if not 0 <= index < len(blocks):
            print(
                f"block {args.only} does not exist: the plan has {len(blocks) - offset} Python block(s)",
                file=sys.stderr,
            )
            return 2
        chosen = [blocks[index]]
    else:
        chosen = blocks
    partial = len(chosen) != len(blocks)

    notes: list[str] = []
    cap = args.cap_mb
    if cap and which("systemd-run") is None:
        notes.append("memory cap skipped: systemd-run is not installed")
        cap = None
    elif cap and not args.dry_run and not probe(cap):
        notes.append(
            "memory cap skipped: systemd-run --user --scope does not work here (no user session)"
        )
        cap = None
    cores = args.cores
    if cores and which("taskset") is None:
        notes.append("cores not pinned: taskset is not installed")
        cores = None
    slots = max(1, min(args.parallel, len(chosen)))
    try:
        slot_cores, own_cores = split_cores(cores, slots)
    except ValueError as error:
        print(f"--cores: {error}", file=sys.stderr)
        return 2
    if slots > 1 and cores and not own_cores:
        notes.append(
            f"fewer cores ({cores}) than blocks at the same time ({slots}): the blocks share them"
        )
    need_mb = parallel_need_mb(slots, args.budget_mb, cap)
    free_mb = available_mb()
    if slots > 1:
        notes.append(
            f"{slots} blocks at the same time need up to {need_mb} MB ({slots} x {cap or args.budget_mb} MB, "
            f"{'the cap' if cap else 'the budget'}); {free_mb:.0f} MB are available, {args.floor_mb} MB must stay free"
        )
        if need_mb > free_mb - args.floor_mb and not args.dry_run:
            print(
                f"refused: {slots} blocks at the same time need up to {need_mb} MB ({slots} x {cap or args.budget_mb} MB) "
                f"but only {free_mb - args.floor_mb:.0f} MB can be used ({free_mb:.0f} MB available minus the floor of "
                f"{args.floor_mb} MB). Lower --parallel, --budget-mb or --cap-mb, or free memory.",
                file=sys.stderr,
            )
            return 2

    out = (
        Path(args.out)
        if args.out
        else Path(tempfile.gettempdir()) / f"openartifact-blocks-{time.strftime('%Y%m%d-%H%M%S')}"
    )
    python_blocks = [b for b in blocks if b.name != "rules"]
    total = sum(b.tests for b in python_blocks)
    print(
        f"{total} Python tests in {len(python_blocks)} block(s) of at most about {args.max_tests} "
        f"(counts from tests/ci_shards.json)"
        + ("" if args.no_rules else f", and the rule tests first ({blocks[0].tests} tests)")
    )
    print(
        f"budget {args.budget_mb} MB per block, memory cap {f'{cap} MB' if cap else 'none'}, cores {cores or 'any'}, "
        f"{slots} block(s) at the same time, "
        f"coverage {'off' if args.no_coverage else 'on'}, output {out}"
    )
    for b in chosen:
        print(f"  {b.name}: {len(b.files)} files, {b.tests} tests")
    if args.dry_run:
        print("\nDry run, nothing is started. The commands:\n")
        if slots > 1:
            notes.append(
                "the cores shown for a block are those of the slot it would take first; a later block takes the slot that is free"
            )
        for b in chosen:
            print(
                shell_line(
                    block_command(
                        b,
                        out,
                        coverage=not args.no_coverage,
                        cores=slot_cores[chosen.index(b) % slots],
                        cap_mb=cap,
                    )
                )
                + "\n"
            )
        if not args.no_coverage:
            for cmd in combine_commands(out, [b.slug for b in chosen], partial):
                print(shell_line(cmd) + "\n")
        for n in notes:
            print(f"note: {n}")
        return 0

    out.mkdir(parents=True, exist_ok=True)
    free_slots: queue.Queue[str | None] = queue.Queue()
    for c in slot_cores:
        free_slots.put(c)
    notes_lock = threading.Lock()

    def run_block(i: int, b: Block) -> Result:
        slot = free_slots.get()  # the cores of a slot that is free now
        try:
            log = out / f"{b.slug}.log"
            print(f"[{i}/{len(chosen)}] {b.name} ...", flush=True)
            start = time.monotonic()
            code, peak_kb = runner(
                block_command(b, out, coverage=not args.no_coverage, cores=slot, cap_mb=cap), log
            )
            if code in (-9, 137) and cap:
                with notes_lock:
                    notes.append(
                        f"block {b.name} was killed (exit {code}): probably the memory cap of {cap} MB"
                    )
            return Result(
                b,
                code,
                time.monotonic() - start,
                peak_kb / 1024,
                tests_in_junit(out / f"{b.slug}.xml"),
                result_line(log),
            )
        finally:
            free_slots.put(slot)

    with ThreadPoolExecutor(max_workers=slots) as pool:
        futures = [pool.submit(run_block, i, b) for i, b in enumerate(chosen, 1)]
        results = [f.result() for f in futures]  # in the order of the plan
    code = verdict(results, args.budget_mb)
    if not args.no_coverage:
        data = [b.slug for b in chosen if (out / f".coverage.{b.slug}").exists()]
        if data:
            commands = combine_commands(out, data, partial)
            for step_no, cmd in enumerate(commands):
                rc, _ = runner(
                    cmd, out / ("coverage-combine.log" if step_no == 0 else "coverage-report.log")
                )
                if rc != 0:
                    print(f"coverage step failed (exit {rc}): {shell_line(cmd)}", file=sys.stderr)
                    code = 1
            report = out / "coverage-report.log"
            if report.exists():
                print(report.read_text(encoding="utf-8", errors="replace")[-3000:])
        else:
            notes.append("no coverage data to put together")
    text = summary(results, args.budget_mb, notes, slots)
    (out / "blocks.md").write_text(text + "\n", encoding="utf-8")
    print("\n" + text)
    step = os.environ.get("GITHUB_STEP_SUMMARY")
    if step:
        with open(step, "a", encoding="utf-8") as handle:
            handle.write(text + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
