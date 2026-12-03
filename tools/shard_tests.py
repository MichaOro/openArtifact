#!/usr/bin/env python3
"""Distribute the test files over the blocks of the CI (card #441): by measured duration, not by number.

The distribution is one file, ``tests/ci_shards.json``. It has three groups of test files:

* ``rules``  the fast rule tests of the gate (node texts, manifests, i18n ...): one block, run before anything heavy;
* ``python`` every other Python test file (``-m 'not e2e'``), ``blocks`` of them (default 4);
* ``e2e``    the browser tests (everything below ``tests/e2e``), ``blocks`` of them (default 4).

Every file is in exactly one block of exactly one group, and a file is never split (its fixtures stay together).
Each entry holds the block, the number of tests, the seconds the file takes and the basis of that number:
``measured`` (a timed run, ``docs/guides/test-time-report.md`` or the JUnit files of a CI run) or ``estimate``
(tests times a rate by the kind of file, see ``RATES``).

    tools/shard_tests.py                        write the file anew (keeps measured seconds, estimates the rest)
    tools/shard_tests.py --blocks python=5      the same with another number of blocks
    tools/shard_tests.py --junit junit/*.xml    take the seconds from JUnit files of a run (basis measured)
    tools/shard_tests.py --check                every test file is in exactly one block; exit 1 when not
    tools/shard_tests.py --check --strict       the same, and a file that is not in the distribution is an error too
    tools/shard_tests.py --select python 2/4    the files of block 2 of 4, one per line (what a CI job or --shard runs)
    tools/shard_tests.py --matrix               the blocks as JSON lists for the matrix of the workflow (GITHUB_OUTPUT)
    tools/shard_tests.py --verify               pytest --collect-only per block: the blocks together are exactly all test IDs

A test file that is not in the distribution (a new one) is not lost: ``--select`` gives it to the lightest block (the
same one in every job), and ``--check`` names it so that the next run of this tool writes it down. The default run
needs the development dependencies (pytest) to count the tests; ``--check`` and ``--select`` need only Python.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DISTRIBUTION = ROOT / "tests" / "ci_shards.json"
GROUPS = ("rules", "python", "e2e")
DEFAULT_BLOCKS = {"rules": 1, "python": 4, "e2e": 4}

# Seconds per test of a file that was not timed (two cores, no coverage, one session; the sources are in
# docs/guides/test-time-report.md): the median file of the sample spends about 0.3 s per test, a test with the application
# (`client`, a migrated database) about 1.1 s, a step of a migration 2.7 s on top, a browser test 2.53 s (the sample of 15 files; the audit of
# 2026-12-02/03 had 3.85 s with traces on a busy machine, the same for every file). The sandbox tests are skipped where no Docker image is given.
RATES = {
    "logic": 0.30,
    "application": 1.10,
    "migration": 2.70,
    "sandbox": 0.05,
    "e2e": 2.53,
}
# A test function uses the application when it takes one of these fixtures or its body builds the application or migrates.
APP_ARGUMENTS = {
    "client",
    "api",
    "published",
    "migrated_settings",
    "unmigrated_settings",
    "at_revision",
    "db_path",
}
APP_CALLS = re.compile(
    r"TestClient|_create_app|create_app|command\.(upgrade|downgrade)|_serve\(|lifespan"
)

# The files the gate runs before anything heavy: rules about texts, manifests, translations and the layout of the code.
RULES_DEFAULT = [
    "tests/test_e2e_fixture_imports.py",
    "tests/test_edge_kinds.py",
    "tests/test_handbook.py",
    "tests/test_help_docs.py",
    "tests/test_i18n.py",
    "tests/test_icon_registry.py",
    "tests/test_import_structure.py",
    "tests/test_manifest_models.py",
    "tests/test_node_kind_completeness.py",
    "tests/test_node_manifests.py",
    "tests/test_node_texts.py",
    "tests/test_tool_node_modularity.py",
]


def discover() -> list[str]:
    """Every test file below tests/ (the names pytest collects: test_*.py and *_test.py), relative, sorted."""
    found: set[str] = set()
    for pattern in ("test_*.py", "*_test.py"):
        found.update(p.relative_to(ROOT).as_posix() for p in (ROOT / "tests").rglob(pattern))
    return sorted(found)


def kind_of(path: str) -> str:
    return "e2e" if path.startswith("tests/e2e/") else "python"


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def inspect_source(text: str) -> tuple[int, int, int]:
    """(test functions, of them the steps of a migration, of them using the application): read from the source, a
    parametrized test counts once. The share using the application sets the rate of a file that was not timed."""
    tests = migrations = app = 0
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith(
            "test_"
        ):
            tests += 1
            migrations += node.name.startswith("test_migration_")
            arguments = {a.arg for a in node.args.args + node.args.kwonlyargs}
            segment = ast.get_source_segment(text, node) or ""
            app += bool(arguments & APP_ARGUMENTS) or bool(APP_CALLS.search(segment))
    return tests, migrations, app


def estimate(path: str, tests: int | None = None) -> tuple[int, float]:
    """(tests, seconds) of a file by its kind. ``tests`` is the count pytest collected, else it is read from the source."""
    functions, migrations, app = inspect_source(read(path))
    n = tests if tests is not None else functions
    if path.startswith("tests/e2e/"):
        return n, round(n * RATES["e2e"], 1)
    if path.startswith("tests/sandbox/"):
        return n, round(n * RATES["sandbox"], 1)
    share = app / functions if functions else 0.0
    rate = RATES["logic"] + share * (RATES["application"] - RATES["logic"])
    migration_share = min(migrations / functions, 1.0) if functions else 0.0
    return n, round(n * (rate + migration_share * RATES["migration"]), 1)


# ── the file ─────────────────────────────────────────────────────────────────


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"{DISTRIBUTION.name}: the key {key!r} appears twice")
        out[key] = value
    return out


def load() -> dict[str, Any]:
    data = json.loads(DISTRIBUTION.read_text(encoding="utf-8"), object_pairs_hook=_no_duplicates)
    if not isinstance(data, dict) or not isinstance(data.get("groups"), dict):
        raise ValueError(f"{DISTRIBUTION.name}: no 'groups'")
    return data


def dump(data: dict[str, Any]) -> str:
    """One line per file, sorted by path: a new file is one added line, so parallel branches rarely conflict."""
    lines = ["{", f'  "comment": {json.dumps(data["comment"])},', '  "groups": {']
    groups = []
    for name in GROUPS:
        g = data["groups"][name]
        head = f'    {json.dumps(name)}: {{\n      "blocks": {g["blocks"]},\n      "files": {{\n'
        entries = [
            f"        {json.dumps(p)}: {json.dumps(e)}" for p, e in sorted(g["files"].items())
        ]
        groups.append(head + ",\n".join(entries) + "\n      }\n    }")
    lines.append(",\n".join(groups))
    lines += ["  }", "}", ""]
    return "\n".join(lines)


def plan(group: dict[str, Any], files: list[str]) -> dict[str, int]:
    """File -> block (1-based) for the files of one group: the listed ones where the file says, the others on the
    lightest block, one after the other in path order (deterministic: every job of a run computes the same)."""
    blocks = int(group["blocks"])
    load_s = [0.0] * blocks
    out: dict[str, int] = {}
    for path in files:
        entry = group["files"].get(path)
        if entry is not None:
            out[path] = int(entry["block"])
            load_s[out[path] - 1] += float(entry["seconds"])
    for path in files:
        if path not in out:
            index = min(range(blocks), key=lambda i: (load_s[i], i))
            out[path] = index + 1
            load_s[index] += estimate(path)[1]
    return out


def group_files(data: dict[str, Any], files: list[str]) -> dict[str, list[str]]:
    """The files of each group on disk. A file named in ``rules`` belongs there, any other non-browser file to python."""
    rules = set(data["groups"]["rules"]["files"])
    result: dict[str, list[str]] = {"rules": [], "python": [], "e2e": []}
    for path in files:
        if path in rules:
            result["rules"].append(path)
        else:
            result[kind_of(path)].append(path)
    return result


# ── writing ──────────────────────────────────────────────────────────────────


def collect_counts() -> dict[str, int]:
    """Tests per file as pytest collects them: the normal run and the browser tests."""
    counts: dict[str, int] = defaultdict(int)
    for marker in ("not e2e", "e2e"):
        cmd = [
            sys.executable,
            "-m",
            "pytest",
            "--collect-only",
            "-q",
            "-p",
            "no:cacheprovider",
            "-m",
            marker,
        ]
        done = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=False)
        for line in done.stdout.splitlines():
            if "::" in line:
                counts[line.split("::", 1)[0]] += 1
        if done.returncode not in (0, 5):
            sys.exit(f"pytest --collect-only failed:\n{done.stdout[-2000:]}\n{done.stderr[-2000:]}")
    return counts


def read_junit(paths: list[str]) -> dict[str, tuple[int, float]]:
    """File -> (tests, seconds) from JUnit XML files (setup, call and teardown of a test are in its ``time``)."""
    seconds: dict[str, float] = defaultdict(float)
    tests: dict[str, int] = defaultdict(int)
    for name in paths:
        for case in ET.parse(name).getroot().iter("testcase"):
            parts = (case.get("classname") or "").split(".")
            for k in range(len(parts), 0, -1):
                candidate = "/".join(parts[:k]) + ".py"
                if (ROOT / candidate).is_file():
                    seconds[candidate] += float(case.get("time") or 0)
                    tests[candidate] += 1
                    break
    return {p: (tests[p], round(seconds[p], 1)) for p in seconds}


def distribute(entries: dict[str, dict[str, Any]], blocks: int) -> None:
    """Longest file first onto the lightest block (greedy): sets ``block`` of every entry."""
    load_s = [0.0] * blocks
    for path in sorted(entries, key=lambda p: (-entries[p]["seconds"], p)):
        index = min(range(blocks), key=lambda i: (load_s[i], i))
        entries[path]["block"] = index + 1
        load_s[index] += entries[path]["seconds"]


def regenerate(args: argparse.Namespace) -> int:
    old = load() if DISTRIBUTION.exists() else None
    blocks = dict(DEFAULT_BLOCKS)
    if old:
        blocks.update({n: int(g["blocks"]) for n, g in old["groups"].items()})
    for item in args.blocks or []:
        name, _, value = item.partition("=")
        if name not in GROUPS or not value.isdigit() or int(value) < 1:
            sys.exit(f"--blocks wants group=number with a group of {GROUPS}, got {item!r}")
        blocks[name] = int(value)
    blocks["rules"] = 1
    previous: dict[str, dict[str, Any]] = {}
    rules = set(RULES_DEFAULT)
    if old:
        for g in old["groups"].values():
            previous.update(g["files"])
        rules = set(old["groups"]["rules"]["files"]) or rules
    files = discover()
    rules &= set(files)
    counts = collect_counts()
    timed = read_junit(args.junit) if args.junit else {}
    entries: dict[str, dict[str, Any]] = {}
    for path in files:
        n_collected = counts.get(path)
        tests = n_collected if n_collected is not None else estimate(path)[0]
        if path in timed:
            entry = {"tests": timed[path][0], "seconds": timed[path][1], "basis": "measured"}
        elif path in previous and previous[path]["basis"] == "measured":
            was = previous[path]
            scale = tests / was["tests"] if was["tests"] else 1.0
            entry = {
                "tests": tests,
                "seconds": round(was["seconds"] * scale, 1),
                "basis": "measured",
            }
        else:
            entry = {"tests": tests, "seconds": estimate(path, tests)[1], "basis": "estimate"}
        entries[path] = entry
    group_entries: dict[str, dict[str, dict[str, Any]]] = {n: {} for n in GROUPS}
    for path, entry in entries.items():
        group = "rules" if path in rules else kind_of(path)
        group_entries[group][path] = entry
    for name in GROUPS:
        distribute(group_entries[name], blocks[name])
    data = {
        "comment": (
            "The distribution of the test files over the blocks of the CI (card #441), written by tools/shard_tests.py: "
            "every file is in exactly one block, longest first onto the lightest block. 'seconds' is measured "
            "(docs/guides/test-time-report.md, JUnit files of a CI run) or estimated (see RATES in the tool); "
            "'blocks' is the number of parallel jobs of a group. Write it anew with tools/shard_tests.py."
        ),
        "groups": {n: {"blocks": blocks[n], "files": group_entries[n]} for n in GROUPS},
    }
    DISTRIBUTION.write_text(dump(data), encoding="utf-8")
    print(summary(data))
    return 0


def summary(data: dict[str, Any]) -> str:
    out = []
    for name in GROUPS:
        g = data["groups"][name]
        per = [[0, 0.0, 0] for _ in range(int(g["blocks"]))]
        for e in g["files"].values():
            b = per[e["block"] - 1]
            b[0] += 1
            b[1] += e["seconds"]
            b[2] += e["tests"]
        for i, (files, seconds, tests) in enumerate(per, 1):
            out.append(
                f"{name:6} block {i}/{len(per)}: {files:3} files {tests:5} tests {seconds:8.0f} s"
            )
    return "\n".join(out)


# ── checking and selecting ───────────────────────────────────────────────────


def check(strict: bool) -> int:
    problems: list[str] = []
    notes: list[str] = []
    try:
        data = load()
    except (ValueError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    groups = data["groups"]
    for name in GROUPS:
        if name not in groups:
            problems.append(f"group {name!r} is missing")
    if problems:
        print("\n".join(f"error: {p}" for p in problems), file=sys.stderr)
        return 1
    files = discover()
    on_disk = set(files)
    seen: dict[str, str] = {}
    for name in GROUPS:
        g = groups[name]
        blocks = g["blocks"]
        if not isinstance(blocks, int) or blocks < 1:
            problems.append(f"{name}: 'blocks' must be a whole number of 1 or more")
            continue
        for path, entry in g["files"].items():
            if path in seen:
                problems.append(f"{path} is in two groups ({seen[path]} and {name})")
            seen[path] = name
            if entry.get("block") not in range(1, blocks + 1):
                problems.append(f"{path}: block {entry.get('block')!r} is not 1..{blocks}")
            if entry.get("basis") not in ("measured", "estimate"):
                problems.append(f"{path}: basis must be 'measured' or 'estimate'")
            if not isinstance(entry.get("seconds"), int | float) or entry["seconds"] < 0:
                problems.append(f"{path}: seconds must be a number of 0 or more")
            if (name == "e2e") != path.startswith("tests/e2e/") and name != "rules":
                problems.append(f"{path}: a browser test must be in the group e2e and only those")
    if problems:
        print("\n".join(f"error: {p}" for p in problems), file=sys.stderr)
        return 1
    # the selection of every block together is every file once: the same function the jobs use
    by_group = group_files(data, files)
    chosen: dict[str, list[str]] = defaultdict(list)
    for name in GROUPS:
        assignment = plan(groups[name], by_group[name])
        for path, block in assignment.items():
            chosen[path].append(f"{name} {block}")
    for path in files:
        if len(chosen[path]) != 1:
            problems.append(f"{path} would run {len(chosen[path])} times: {chosen[path]}")
    stale = sorted(set(seen) - on_disk)
    new = sorted(on_disk - set(seen))
    if stale:
        notes.append(
            f"{len(stale)} file(s) in the distribution no longer exist (run tools/shard_tests.py): {stale[:5]}"
        )
    if new:
        where = {p: chosen[p][0] for p in new}
        notes.append(
            f"{len(new)} test file(s) not in the distribution run in the lightest block "
            f"(run tools/shard_tests.py to write them down): {where}"
        )
    for note in notes:
        prefix = "::warning::" if os.environ.get("GITHUB_ACTIONS") == "true" else "warning: "
        print(f"{prefix}{note}", file=sys.stderr)
    if strict and notes:
        problems.append("the distribution is not current (--strict)")
    if problems:
        print("\n".join(f"error: {p}" for p in problems), file=sys.stderr)
        return 1
    print(f"ok: {len(files)} test files, each in exactly one block")
    print(summary(data))
    return 0


def select(group: str, spec: str) -> list[str]:
    match = re.fullmatch(r"(\d+)/(\d+)", spec)
    if not match:
        sys.exit(f"the block is written i/N (for example 2/4), got {spec!r}")
    i, n = int(match.group(1)), int(match.group(2))
    data = load()
    blocks = int(data["groups"][group]["blocks"])
    if n != blocks:
        sys.exit(
            f"the distribution has {blocks} block(s) of {group}, not {n}: write it anew (tools/shard_tests.py --blocks)"
        )
    if not 1 <= i <= n:
        sys.exit(f"block {i} of {n} does not exist")
    by_group = group_files(data, discover())
    assignment = plan(data["groups"][group], by_group[group])
    return [p for p in by_group[group] if assignment[p] == i]


def matrix() -> int:
    data = load()
    lines = [
        f"{name}={json.dumps(list(range(1, int(data['groups'][name]['blocks']) + 1)))}"
        for name in ("python", "e2e")
    ]
    lines += [f"{name}_count={data['groups'][name]['blocks']}" for name in ("python", "e2e")]
    print("\n".join(lines))
    return 0


def verify() -> int:
    """pytest --collect-only for every block and for the whole: the blocks together are exactly all test IDs, none twice."""
    data = load()
    failures = 0
    for marker, names in (("not e2e", ("rules", "python")), ("e2e", ("e2e",))):
        whole = collect_ids(["-m", marker])
        parts: list[tuple[str, list[str]]] = []
        for name in names:
            for i in range(1, int(data["groups"][name]["blocks"]) + 1):
                files = select(name, f"{i}/{data['groups'][name]['blocks']}")
                parts.append((f"{name} {i}", collect_ids(["-m", marker, *files]) if files else []))
        union: set[str] = set()
        total = 0
        for label, ids in parts:
            print(f"  {label}: {len(ids)} tests")
            total += len(ids)
            union.update(ids)
        missing, extra = set(whole) - union, union - set(whole)
        unstable = 0
        # an ID whose parameter changes from one collection to the next (one built from the time, say) is the same test:
        # the IDs that differ must match one for one up to the bracket
        if missing or extra:

            def base(test_id: str) -> str:
                return test_id.split("[", 1)[0]

            if Counter(map(base, missing)) == Counter(map(base, extra)):
                unstable = len(missing)
                missing, extra = set(), set()
        ok = (
            total == len(whole) == len(union)
            and not missing
            and not extra
            and len(whole) == len(set(whole))
        )
        print(
            f"{marker}: all {len(whole)} IDs, blocks together {total} ({len(union)} different): {'ok' if ok else 'MISMATCH'}"
            + (f"; {unstable} ID(s) differ only in an unstable parameter" if unstable else "")
        )
        if not ok:
            failures += 1
            print(f"  missing: {sorted(missing)[:5]}  extra: {sorted(extra)[:5]}", file=sys.stderr)
    return 1 if failures else 0


def collect_ids(extra: list[str]) -> list[str]:
    cmd = [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", *extra]
    done = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        sys.exit(f"pytest --collect-only failed:\n{done.stdout[-2000:]}\n{done.stderr[-2000:]}")
    return [line for line in done.stdout.splitlines() if "::" in line]


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--check", action="store_true", help="every test file is in exactly one block"
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="with --check: a file missing from or left over in the distribution is an error",
    )
    parser.add_argument(
        "--select",
        nargs=2,
        metavar=("GROUP", "I/N"),
        help="print the files of block I of N of a group",
    )
    parser.add_argument(
        "--matrix", action="store_true", help="print the blocks as JSON lists for GITHUB_OUTPUT"
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="compare the test IDs of the blocks with all test IDs (pytest --collect-only)",
    )
    parser.add_argument(
        "--blocks",
        nargs="+",
        metavar="GROUP=N",
        help="the number of blocks of a group when writing",
    )
    parser.add_argument(
        "--junit",
        nargs="+",
        metavar="FILE",
        help="JUnit XML files whose times replace the estimates when writing",
    )
    args = parser.parse_args()
    if args.check:
        return check(args.strict)
    if args.select:
        if args.select[0] not in GROUPS:
            sys.exit(f"the group is one of {GROUPS}")
        print("\n".join(select(*args.select)))
        return 0
    if args.matrix:
        return matrix()
    if args.verify:
        return verify()
    return regenerate(args)


if __name__ == "__main__":
    sys.exit(main())
