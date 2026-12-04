#!/usr/bin/env python3
"""The coverage map of the quick run (card #440): which test file runs which function of the source.

``tools/test_changed.py`` chooses the tests of a change with this map. The map is ``tests/coverage_map.json``; this tool
writes it anew (it takes hours: every Python test file runs once under coverage, so run it in the background, on cores
that nothing else needs, and again from time to time, for example with the nightly run).

    tools/test_map.py --build [--cores 2,3] [--work DIR]   run each test file under coverage, then write the map
    tools/test_map.py --assemble [--work DIR]              write the map from the results of an earlier --build in DIR
    tools/test_map.py --stats                              size, age and gaps of the map in the repository

What is recorded. Per test file, per source file of ``openartifact/``, the **functions whose body ran** (the qualified
name, ``Class.method``). The lines that run when a module is imported (``def`` lines, decorators, constants, class bodies)
are not counted: every test imports the application, so they say nothing about what a test depends on. Only a line
inside a function body counts, and an application test, which starts the real lifespan, runs the functions of the
startup: they are in the map of every such test, so a change there selects all of them, correctly.

What is not in it. Code that runs in a child process (``runtime/script_host.py``, ``process_lock`` as a command, the
server of the browser tests) is not measured; ``tools/test_changed.py`` covers those by other ways (imports and
mentions in the test texts) and says so. Browser tests are not in the map at all.

The map is a statement about the commit it was written at (``commit`` in the file). A function that does not exist
there, or a test file whose text changed since (``sha1``), is treated as unknown by the selection, never as unrelated.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
MAP = Path(os.environ.get("OA_COVERAGE_MAP") or ROOT / "tests" / "coverage_map.json")
PACKAGE = "openartifact"

RC = """[run]
source = {source}
branch = false
concurrency = greenlet,thread
omit =
    */tests/*
    */cli.py
"""


def sha1(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()[:12]


def function_ranges(text: str) -> list[tuple[int, int, str]]:
    """(first body line, last line, qualified name) of every function of a module, nested ones with a dotted name. A line
    belongs to the innermost range that holds it (see ``functions_of_lines``)."""
    out: list[tuple[int, int, str]] = []

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                name = f"{prefix}{child.name}"
                out.append((child.body[0].lineno, child.end_lineno or child.body[-1].lineno, name))
                visit(child, f"{name}.")
            elif isinstance(child, ast.ClassDef):
                visit(child, f"{prefix}{child.name}.")
            else:
                visit(child, prefix)

    visit(ast.parse(text), "")
    return out


def functions_of_lines(ranges: list[tuple[int, int, str]], lines: set[int]) -> set[str]:
    """The innermost function of each line (a line outside every function body, an import-time line, gives none)."""
    ordered = sorted(ranges, key=lambda r: (r[1] - r[0], r[0]))  # the narrowest range first
    found: set[str] = set()
    for line in lines:
        for first, last, name in ordered:
            if first <= line <= last:
                found.add(name)
                break
    return found


def test_files() -> list[str]:
    """The Python test files of the normal run (everything below ``tests/`` but the browser tests), sorted."""
    found: set[str] = set()
    for pattern in ("test_*.py", "*_test.py"):
        found.update(p.relative_to(ROOT).as_posix() for p in (ROOT / "tests").rglob(pattern))
    return sorted(p for p in found if not p.startswith("tests/e2e/"))


def run_one(path: str, work: Path, core: str | None) -> dict[str, Any]:
    """One test file under coverage; the data file stays in ``work``. Returns what is worth knowing of the run."""
    name = path.replace("/", "__")
    data = work / f"{name}.cov"
    result = work / f"{name}.json"
    rc = work / "rc.ini"
    if result.exists():
        cached: dict[str, Any] = json.loads(result.read_text())
        return cached
    prefix = ["taskset", "-c", core] if core and shutil.which("taskset") else []
    cmd = [
        *prefix,
        sys.executable,
        "-m",
        "coverage",
        "run",
        f"--rcfile={rc}",
        f"--data-file={data}",
        "-m",
        "pytest",
        "-p",
        "no:cacheprovider",
        "-q",
        "--tb=line",
        path,
    ]
    start = time.monotonic()
    env = {k: v for k, v in os.environ.items() if not k.startswith("OPENARTIFACT_")}
    done = subprocess.run(
        cmd, cwd=ROOT, env=env, capture_output=True, text=True, check=False, timeout=3 * 3600
    )
    tail = done.stdout.strip().splitlines()[-1:] or [""]
    info = {
        "path": path,
        "exit": done.returncode,
        "seconds": round(time.monotonic() - start, 1),
        "summary": tail[0][:200],
    }
    result.write_text(json.dumps(info))
    return info


def build(args: argparse.Namespace) -> int:
    work = Path(args.work) if args.work else Path(tempfile.mkdtemp(prefix="openartifact-map-"))
    work.mkdir(parents=True, exist_ok=True)
    (work / "rc.ini").write_text(RC.format(source=ROOT / PACKAGE))
    (work / "root.txt").write_text(
        str(ROOT)
    )  # where the data is measured, for --assemble in another checkout
    cores: list[str | None] = [c for c in (args.cores or "").split(",") if c] or [None]
    files = test_files()
    print(f"{len(files)} test files, work directory {work}, workers {cores}", flush=True)
    queue = list(files)
    lock_index = {"i": 0}

    def worker(core: str | None) -> None:
        while True:
            try:
                path = queue.pop(0)
            except IndexError:
                return
            info = run_one(path, work, core)
            lock_index["i"] += 1
            print(
                f"[{lock_index['i']}/{len(files)}] {path} exit {info['exit']} {info['seconds']} s",
                flush=True,
            )

    with ThreadPoolExecutor(max_workers=len(cores)) as pool:
        list(pool.map(worker, cores))
    return assemble(work)


def assemble(
    work: Path, partial: bool = False, run_root: Path | None = None, commit: str | None = None
) -> int:
    from coverage import CoverageData  # development dependency

    files = test_files()
    if run_root is None:
        marker = work / "root.txt"
        run_root = Path(marker.read_text().strip()) if marker.exists() else ROOT
    ranges: dict[str, list[tuple[int, int, str]]] = {}
    sources = {
        p.relative_to(ROOT).as_posix(): p for p in (ROOT / PACKAGE).rglob("*.py") if p.is_file()
    }
    for rel, p in sources.items():
        ranges[rel] = function_ranges(p.read_text(encoding="utf-8"))
    tests: dict[str, dict[str, Any]] = {}
    for path in files:
        name = path.replace("/", "__")
        info_file = work / f"{name}.json"
        if not info_file.exists() and partial:
            continue
        if not info_file.exists():
            print(f"no result for {path}: run --build again", file=sys.stderr)
            return 1
        info = json.loads(info_file.read_text())
        ran: dict[str, list[str]] = {}
        data_file = work / f"{name}.cov"
        if data_file.exists():
            data = CoverageData(basename=str(data_file))
            data.read()
            for measured in data.measured_files():
                try:
                    rel = Path(measured).resolve().relative_to(run_root).as_posix()
                except ValueError:
                    continue
                if rel not in ranges:
                    continue
                names = functions_of_lines(ranges[rel], set(data.lines(measured) or ()))
                if names:
                    ran[rel] = sorted(names)
        tests[path] = {
            "sha1": sha1(ROOT / path),
            "exit": info["exit"],
            "seconds": info["seconds"],
            "functions": ran,
        }
    write(tests, sources, commit)
    print(stats_text(json.loads(MAP.read_text())))
    return 0


def write(
    tests: dict[str, dict[str, Any]], sources: dict[str, Path], commit: str | None = None
) -> None:
    """The file as an inverted index: per source file, per function, the test files (as numbers) that ran it. Functions
    that the same test files ran share one entry in ``sets``, which keeps the file small."""
    names = sorted(tests)
    index = {n: i for i, n in enumerate(names)}
    sets: list[list[int]] = []
    set_ids: dict[tuple[int, ...], int] = {}
    per_file: dict[str, dict[str, set[int]]] = {}
    for test, entry in tests.items():
        for rel, funcs in entry["functions"].items():
            for fn in funcs:
                per_file.setdefault(rel, {}).setdefault(fn, set()).add(index[test])
    functions: dict[str, dict[str, int]] = {}
    for rel in sorted(per_file):
        functions[rel] = {}
        for fn in sorted(per_file[rel]):
            key = tuple(sorted(per_file[rel][fn]))
            if key not in set_ids:
                set_ids[key] = len(sets)
                sets.append(list(key))
            functions[rel][fn] = set_ids[key]
    if commit is None:
        commit = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
    data = {
        "comment": (
            "The coverage map of the quick run (card #440), written by tools/test_map.py: per source file and function the "
            "test files whose run executed its body (import-time lines do not count). tests[i] is a test file with its "
            "sha1 and the exit code of its map run; sets[n] lists test numbers; functions[file][name] is a set number. "
            "Write it anew with tools/test_map.py --build."
        ),
        "commit": commit,
        "built": time.strftime("%Y-%m-%d"),
        "tests": [
            {
                "path": n,
                "sha1": tests[n]["sha1"],
                "exit": tests[n]["exit"],
                "seconds": tests[n]["seconds"],
            }
            for n in names
        ],
        "sets": sets,
        "functions": functions,
    }
    # one line per source file and per test: a rebuild changes lines, not the whole file
    out = ["{"]
    out.append(f'  "comment": {json.dumps(data["comment"])},')
    out.append(f'  "commit": {json.dumps(data["commit"])},')
    out.append(f'  "built": {json.dumps(data["built"])},')
    out.append('  "tests": [')
    out.append(",\n".join("    " + json.dumps(t) for t in data["tests"]))
    out.append("  ],")
    out.append('  "sets": [')
    out.append(",\n".join("    " + json.dumps(s, separators=(",", ":")) for s in sets))
    out.append("  ],")
    out.append('  "functions": {')
    out.append(
        ",\n".join(
            f"    {json.dumps(rel)}: {json.dumps(fns, separators=(',', ':'))}"
            for rel, fns in functions.items()
        )
    )
    out.append("  }")
    out.append("}")
    MAP.write_text("\n".join(out) + "\n", encoding="utf-8")


def load() -> dict[str, Any]:
    return json.loads(MAP.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def stats_text(data: dict[str, Any]) -> str:
    n_funcs = sum(len(v) for v in data["functions"].values())
    red = [t["path"] for t in data["tests"] if t["exit"] not in (0, 5)]
    return (
        f"map of commit {data['commit']} ({data['built']}): {len(data['tests'])} test files, "
        f"{len(data['functions'])} source files, {n_funcs} functions, {len(data['sets'])} distinct test sets, "
        f"{MAP.stat().st_size // 1024} KiB; map runs with a red or erroring test: {len(red)}"
        + ("".join(f"\n  {p}" for p in red[:20]))
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--assemble", action="store_true")
    parser.add_argument("--stats", action="store_true")
    parser.add_argument("--cores", help="cores to pin the workers to, one worker per core: 2,3")
    parser.add_argument("--work", help="directory of the single results (resumable)")
    parser.add_argument(
        "--run-root",
        help="with --assemble: the checkout the data was measured in (default: root.txt of the work directory)",
    )
    parser.add_argument(
        "--partial", action="store_true", help="with --assemble: leave out the files not run yet"
    )
    parser.add_argument(
        "--commit", help="with --assemble: the commit the source was at (default: HEAD)"
    )
    args = parser.parse_args()
    if args.build:
        return build(args)
    if args.assemble:
        if not args.work:
            parser.error("--assemble needs --work")
        return assemble(
            Path(args.work),
            args.partial,
            Path(args.run_root) if args.run_root else None,
            args.commit,
        )
    if args.stats:
        print(stats_text(load()))
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
