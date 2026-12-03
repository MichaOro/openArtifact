#!/usr/bin/env python3
"""Put the tests into tiers by importance (card #465): ``core`` runs in every pull request, ``extended`` only in the full run.

The ranking is one file, ``tests/ci_tiers.json``: areas (a list of file patterns each) with a tier, a list of security
patterns that are always ``core``, and exceptions per test. A test file that no area names is ``core`` (the default), so a
new test never drops out of the pull request by accident. The full run is ``core`` plus ``extended``.

Order of precedence for one test: the marker on the test (``@pytest.mark.core`` / ``@pytest.mark.extended``, on a function,
a class or as ``pytestmark``) > an exception of the file ``"file::test"`` > the first area that matches the file > the default.
A security pattern wins over everything and cannot be moved to ``extended`` (it is an error to try).
``tests/conftest.py`` sets the marker on every test from the same rules, so ``pytest -m core`` / ``-m extended`` select by it;
without ``-m`` everything runs as before.

    tools/tier_tests.py                          the distribution: files, tests and seconds per tier and per area
    tools/tier_tests.py --check [--strict]       every file has one tier; a file no area names is core (--strict: an error);
                                                 a pattern without a file is a warning; exceptions and markers are valid
    tools/tier_tests.py --tier core [--group G]  the test files of a tier, one per line (G: python, e2e or all)
    tools/tier_tests.py --tier core --marker G   the -m expression for pytest for that tier and group
    tools/tier_tests.py --plan [--tier T] [--blocks python=6]
                                                 the blocks of the tier: the files of each tier spread over the blocks of
                                                 tests/ci_shards.json by time, and the estimated seconds of each block
    tools/tier_tests.py --select T GROUP I/N     the files of block I of N of a tier (what a CI job would run); T = full is
                                                 core + extended in the blocks of tests/ci_shards.json
    tools/tier_tests.py --verify                 pytest --collect-only: core + extended are exactly all test IDs, none twice,
                                                 and the blocks of a tier together are exactly its IDs

Run a tier like this (a file with one exception is in both lists, the marker picks the tests):

    pytest $(tools/tier_tests.py --tier core --group python) -m "$(tools/tier_tests.py --tier core --marker python)"

``--check``, a listing and ``--select`` need only Python; the numbers come from ``tests/ci_shards.json`` (tests and seconds
of each file), the count of the exceptions is one test per entry (``--verify`` prints the exact numbers of a collection).
"""

from __future__ import annotations

import argparse
import ast
import fnmatch
import functools
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import shard_tests as shards

ROOT = shards.ROOT
TIERS_FILE = ROOT / "tests" / "ci_tiers.json"
TIERS = ("core", "extended")
GROUPS = ("python", "e2e")
MARKER_OF_GROUP = {"python": "not e2e", "e2e": "e2e"}


# ── the file ─────────────────────────────────────────────────────────────────


class TierError(ValueError):
    """The file ``tests/ci_tiers.json`` is not valid."""


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise TierError(f"{TIERS_FILE.name}: the key {key!r} appears twice")
        out[key] = value
    return out


def load(path: Path | None = None) -> dict[str, Any]:
    """The file, checked in form (not against the files on disk: that is ``--check``)."""
    data = json.loads(
        (path or TIERS_FILE).read_text(encoding="utf-8"), object_pairs_hook=_no_duplicates
    )
    if not isinstance(data, dict):
        raise TierError("the file is not an object")
    if data.get("default") not in TIERS:
        raise TierError(f"'default' must be one of {TIERS}")
    if not isinstance(data.get("security"), list) or not all(
        isinstance(p, str) for p in data["security"]
    ):
        raise TierError("'security' must be a list of patterns")
    names: set[str] = set()
    areas = data.get("areas")
    if not isinstance(areas, list):
        raise TierError("'areas' must be a list")
    for area in areas:
        name = area.get("name") if isinstance(area, dict) else None
        if not isinstance(name, str) or not name:
            raise TierError(f"an area has no name: {area!r}")
        if name in names:
            raise TierError(f"the area {name!r} appears twice")
        names.add(name)
        if area.get("tier") not in TIERS:
            raise TierError(f"area {name!r}: 'tier' must be one of {TIERS}")
        patterns = area.get("patterns")
        if (
            not isinstance(patterns, list)
            or not patterns
            or not all(isinstance(p, str) for p in patterns)
        ):
            raise TierError(f"area {name!r}: 'patterns' must be a non-empty list of strings")
        if not isinstance(area.get("reason"), str) or not area["reason"]:
            raise TierError(f"area {name!r}: every area says why ('reason')")
    exceptions = data.get("tests")
    if not isinstance(exceptions, dict):
        raise TierError("'tests' must be an object")
    for key, tier in exceptions.items():
        if "::" not in key:
            raise TierError(f"exception {key!r}: write it file::test")
        if tier not in TIERS:
            raise TierError(f"exception {key!r}: the tier must be one of {TIERS}")
    return data


def matches(path: str, pattern: str) -> bool:
    """A glob over the path relative to the repository; ``*`` also crosses ``/``."""
    return fnmatch.fnmatchcase(path, pattern)


class Ranking:
    """The rules of the file applied to a file or a test."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.default: str = data["default"]
        self.security: list[str] = data["security"]
        self.areas: list[dict[str, Any]] = data["areas"]
        self.exceptions: dict[str, str] = data["tests"]

    def is_security(self, path: str) -> bool:
        return any(matches(path, p) for p in self.security)

    def area_of(self, path: str) -> dict[str, Any] | None:
        for area in self.areas:
            if any(matches(path, p) for p in area["patterns"]):
                return area
        return None

    def file_tier(self, path: str) -> tuple[str, str]:
        """(tier, area name) of a file; the default has the area name ``(default)``, security ``security``."""
        if self.is_security(path):
            return "core", "security"
        area = self.area_of(path)
        if area is None:
            return self.default, "(default)"
        return area["tier"], area["name"]

    def exception_for(self, node_id: str) -> str | None:
        """The tier an exception of the file gives a test (the longest matching entry), or None. A test of a class and a
        parametrized test are covered by the entry of the class or the function."""
        best: str | None = None
        length = -1
        for key, tier in self.exceptions.items():
            hit = node_id == key or node_id.startswith((key + "[", key + "::"))
            if hit and len(key) > length:
                best, length = tier, len(key)
        return best

    def test_tier(self, node_id: str, marked: str | None = None) -> str:
        """The tier of a test: security, then the marker on it, then the exception, then the file."""
        path = node_id.split("::", 1)[0]
        if self.is_security(path):
            return "core"
        if marked:
            return marked
        return self.exception_for(node_id) or self.file_tier(path)[0]


def ranking() -> Ranking:
    return Ranking(load())


# ── markers in the source ────────────────────────────────────────────────────


def _mark_names(node: ast.expr) -> set[str]:
    """The tier names of ``pytest.mark.core`` / ``pytest.mark.extended`` in an expression (a decorator or a list of them)."""
    found: set[str] = set()
    for sub in ast.walk(node):
        if (
            isinstance(sub, ast.Attribute)
            and sub.attr in TIERS
            and isinstance(sub.value, ast.Attribute)
            and sub.value.attr == "mark"
        ):
            found.add(sub.attr)
    return found


@functools.lru_cache(maxsize=1024)
def _parsed_markers(text: str) -> tuple[tuple[str, frozenset[str]], ...]:
    return tuple((name, frozenset(marks)) for name, marks in _source_markers(text))


def source_markers(text: str) -> list[tuple[str, set[str]]]:
    """The markers found in the source of a test file (see ``_source_markers``), parsed once per text."""
    return [(name, set(marks)) for name, marks in _parsed_markers(text)]


def _source_markers(text: str) -> list[tuple[str, set[str]]]:
    """(test name as ``Class::test`` or ``test``, tiers marked on it or on its class or module) for every test function
    that carries a tier marker. A class or module marker reaches each of its tests."""
    module_marks: set[str] = set()
    tree = ast.parse(text)
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "pytestmark" for t in node.targets
        ):
            module_marks |= _mark_names(node.value)
    out: list[tuple[str, set[str]]] = []

    def visit(body: list[ast.stmt], prefix: str, inherited: set[str]) -> None:
        for node in body:
            if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                marks = set(inherited)
                for deco in node.decorator_list:
                    marks |= _mark_names(deco)
                visit(node.body, f"{prefix}{node.name}::", marks)
            elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith(
                "test_"
            ):
                marks = set(inherited)
                for deco in node.decorator_list:
                    marks |= _mark_names(deco)
                if marks:
                    out.append((prefix + node.name, marks))

    visit(tree.body, "", module_marks)
    return out


def marked_files(path: str) -> dict[str, int]:
    """Tier -> number of tests of the file that a source marker puts there (a conflict is counted under both)."""
    counts: Counter[str] = Counter()
    for _, marks in source_markers(shards.read(path)):
        counts.update(marks)
    return dict(counts)


# ── numbers ──────────────────────────────────────────────────────────────────


def shard_entries() -> dict[str, dict[str, Any]]:
    """File -> {tests, seconds, basis, group} from ``tests/ci_shards.json``; a file not in it is estimated."""
    data = shards.load()
    entries: dict[str, dict[str, Any]] = {}
    for name in shards.GROUPS:
        for path, entry in data["groups"][name]["files"].items():
            entries[path] = {**entry, "shard_group": name}
    return entries


def group_of(path: str) -> str:
    return "e2e" if path.startswith("tests/e2e/") else "python"


class FileFacts:
    """One test file: the group, its tests and seconds, and how many tests fall into each tier."""

    def __init__(self, path: str, rank: Ranking, entry: dict[str, Any] | None) -> None:
        self.path = path
        self.group = group_of(path)
        if entry is None:
            tests, seconds = shards.estimate(path)
            self.basis = "estimate"
        else:
            tests, seconds, self.basis = (
                int(entry["tests"]),
                float(entry["seconds"]),
                entry["basis"],
            )
        self.tests = tests
        self.seconds = seconds
        base, self.area = rank.file_tier(path)
        self.base = base
        other = "extended" if base == "core" else "core"
        security = rank.is_security(path)
        moved = {
            key
            for key, tier in rank.exceptions.items()
            if key.startswith(path + "::") and tier == other and not security
        }
        for name, marks in source_markers(shards.read(path)):
            if not security and marks == {other}:
                moved.add(f"{path}::{name}")
        moved_n = min(len(moved), tests)
        self.counts = {base: tests - moved_n, other: moved_n}

    def share(self, tier: str) -> float:
        return self.counts[tier] / self.tests if self.tests else (1.0 if tier == self.base else 0.0)

    def seconds_in(self, tier: str) -> float:
        return self.seconds * self.share(tier)

    def in_tier(self, tier: str) -> bool:
        return self.counts[tier] > 0 or (self.tests == 0 and tier == self.base)


def facts() -> list[FileFacts]:
    rank = ranking()
    entries = shard_entries()
    return [FileFacts(p, rank, entries.get(p)) for p in shards.discover()]


def files_of(tier: str, group: str = "all") -> list[str]:
    return [f.path for f in facts() if f.in_tier(tier) and group in ("all", f.group)]


# ── check ────────────────────────────────────────────────────────────────────


def check(strict: bool) -> int:
    problems: list[str] = []
    notes: list[str] = []
    try:
        data = load()
    except (TierError, OSError, json.JSONDecodeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    rank = Ranking(data)
    files = shards.discover()
    on_disk = set(files)
    hits: Counter[str] = Counter()
    unranked: list[str] = []
    for path in files:
        if rank.is_security(path):
            hits["security"] += 1
        area = rank.area_of(path)
        if area is None:
            if not rank.is_security(path):
                unranked.append(path)
        else:
            hits[area["name"]] += 1
            if rank.is_security(path) and area["tier"] == "extended":
                problems.append(
                    f"{path} is a security file and the area {area['name']!r} says extended"
                )
    for pattern in rank.security:
        if not any(matches(p, pattern) for p in files):
            notes.append(f"the security pattern {pattern!r} matches no test file")
    for area in rank.areas:
        for pattern in area["patterns"]:
            if not any(matches(p, pattern) for p in files):
                notes.append(f"area {area['name']!r}: the pattern {pattern!r} matches no test file")
        if hits[area["name"]] == 0:
            notes.append(
                f"area {area['name']!r} is empty: every file of it is taken by an earlier area"
            )
    for key, tier in rank.exceptions.items():
        path, _, test = key.partition("::")
        if path not in on_disk:
            notes.append(f"the exception {key!r} names a file that does not exist")
            continue
        if rank.is_security(path) and tier == "extended":
            problems.append(f"the exception {key!r} makes a security test extended")
        elif tier == rank.file_tier(path)[0]:
            notes.append(
                f"the exception {key!r} says the tier its file has anyway (it changes nothing)"
            )
        name = re.split(r"\[", test.split("::")[-1])[0]
        if not re.search(rf"def {re.escape(name)}\b|class {re.escape(name)}\b", shards.read(path)):
            notes.append(f"the exception {key!r}: no test of that name in the file")
    for path in files:
        try:
            for name, marks in source_markers(shards.read(path)):
                if len(marks) > 1:
                    problems.append(f"{path}::{name} carries both markers core and extended")
                elif rank.is_security(path) and marks == {"extended"}:
                    problems.append(f"{path}::{name} is a security test marked extended")
        except SyntaxError as error:
            problems.append(f"{path}: {error}")
    if unranked:
        shown = unranked[:5]
        notes.append(
            f"{len(unranked)} test file(s) no area names run as {rank.default} (the default): add them to an area: {shown}"
        )
    for note in notes:
        prefix = "::warning::" if os.environ.get("GITHUB_ACTIONS") == "true" else "warning: "
        print(f"{prefix}{note}", file=sys.stderr)
    if strict and unranked:
        problems.append("a test file is in no area (--strict)")
    if problems:
        print("\n".join(f"error: {p}" for p in problems), file=sys.stderr)
        return 1
    tiers = Counter(rank.file_tier(p)[0] for p in files)
    print(
        f"ok: {len(files)} test files, each in one tier ({tiers['core']} core, {tiers['extended']} extended)"
    )
    return 0


# ── the distribution and the blocks ──────────────────────────────────────────


def distribution() -> str:
    rows = facts()
    lines: list[str] = []
    for tier in TIERS:
        lines.append(f"{tier}")
        for group in GROUPS:
            sel = [f for f in rows if f.group == group and f.in_tier(tier)]
            lines.append(
                f"  {group:6} {len(sel):4} files {sum(f.counts[tier] for f in sel):6} tests {sum(f.seconds_in(tier) for f in sel):8.0f} s"
            )
    total_t = sum(f.tests for f in rows)
    total_s = sum(f.seconds for f in rows)
    core_t = sum(f.counts["core"] for f in rows)
    core_s = sum(f.seconds_in("core") for f in rows)
    lines.append(
        f"all     {len(rows):4} files {total_t:6} tests {total_s:8.0f} s;"
        f" core is {100 * core_t / total_t:.0f} % of the tests and {100 * core_s / total_s:.0f} % of the time"
    )
    lines.append("")
    lines.append(f"{'area':34} {'tier':8} {'files':>5} {'tests':>6} {'seconds':>8}")
    per: dict[str, list[Any]] = defaultdict(lambda: [0, 0, 0.0])
    order = ["security"] + [a["name"] for a in ranking().areas] + ["(default)"]
    tier_of_area = {a["name"]: a["tier"] for a in ranking().areas}
    tier_of_area["security"] = "core"
    tier_of_area["(default)"] = ranking().default
    for f in rows:
        row = per[f.area]
        row[0] += 1
        row[1] += f.tests
        row[2] += f.seconds
    for name in order:
        if name in per:
            files, tests, seconds = per[name]
            lines.append(f"{name:34} {tier_of_area[name]:8} {files:5} {tests:6} {seconds:8.0f}")
    return "\n".join(lines)


def blocks_of(tier: str, group: str, count: int) -> list[list[str]]:
    """The files of a tier of a group spread over ``count`` blocks, the longest first onto the lightest block. The seconds
    of a file are those of its tests in the tier. Deterministic: every job of a run computes the same."""
    sel = [f for f in facts() if f.group == group and f.in_tier(tier)]
    # the rule tests run in the gate, not in a block (as in tests/ci_shards.json)
    rules = set(shards.load()["groups"]["rules"]["files"]) if group == "python" else set()
    sel = [f for f in sel if f.path not in rules]
    load_s = [0.0] * count
    out: list[list[str]] = [[] for _ in range(count)]
    for f in sorted(sel, key=lambda f: (-f.seconds_in(tier), f.path)):
        i = min(range(count), key=lambda k: (load_s[k], k))
        out[i].append(f.path)
        load_s[i] += f.seconds_in(tier)
    return [sorted(b) for b in out]


def block_seconds(tier: str, files: list[str]) -> float:
    by_path = {f.path: f for f in facts()}
    return sum(by_path[p].seconds_in(tier) for p in files)


def plan(tiers: list[str], blocks_override: dict[str, int] | None = None) -> str:
    data = shards.load()
    lines = [
        "Blocks per tier: the files of the tier spread anew over the blocks by time (seconds as in tests/ci_shards.json,"
        " without coverage, two cores; an estimate, not a measurement)."
    ]
    rows = facts()
    rules = set(data["groups"]["rules"]["files"])
    for tier in tiers:
        gate = sum(f.seconds_in(tier) for f in rows if f.path in rules)
        lines.append(f"{tier}: rule tests in the gate {gate:.0f} s")
        for group in GROUPS:
            n = (blocks_override or {}).get(group) or int(data["groups"][group]["blocks"])
            blocks = blocks_of(tier, group, n)
            secs = [block_seconds(tier, b) for b in blocks]
            by_path = {f.path: f for f in rows}
            for i, (b, s) in enumerate(zip(blocks, secs, strict=True), 1):
                tests = sum(by_path[p].counts[tier] for p in b)
                lines.append(
                    f"  {group:6} block {i}/{n}: {len(b):3} files {tests:5} tests {s:6.0f} s ({s / 60:4.1f} min)"
                )
            before = data["groups"][group]["files"]
            old: defaultdict[int, float] = defaultdict(float)
            for entry in before.values():
                old[entry["block"]] += entry["seconds"]
            lines.append(
                f"  {group:6} longest block {max(secs):.0f} s now; the blocks of tests/ci_shards.json today: longest {max(old.values()):.0f} s"
            )
    return "\n".join(lines)


def select(tier: str, group: str, spec: str) -> list[str]:
    match = re.fullmatch(r"(\d+)/(\d+)", spec)
    if not match:
        sys.exit(f"the block is written i/N (for example 2/4), got {spec!r}")
    i, n = int(match.group(1)), int(match.group(2))
    if not 1 <= i <= n:
        sys.exit(f"block {i} of {n} does not exist")
    return blocks_of(tier, group, n)[i - 1]


def marker_expression(tier: str, group: str) -> str:
    return f"{MARKER_OF_GROUP[group]} and {tier}"


# ── verify ───────────────────────────────────────────────────────────────────


def _same_ids(a: list[str], b: list[str]) -> bool:
    """Equal as multisets, an ID whose parameter changes from one collection to the next counts as the same."""
    if sorted(a) == sorted(b):
        return True
    missing, extra = Counter(a) - Counter(b), Counter(b) - Counter(a)
    base = lambda t: t.split("[", 1)[0]  # noqa: E731
    return Counter(map(base, missing.elements())) == Counter(map(base, extra.elements()))


def verify() -> int:
    """pytest --collect-only: per group core + extended = all IDs (none lost, none twice), every ID of a tier is in a file the
    tier lists, and the blocks of a tier together are exactly the IDs of the tier."""
    data = shards.load()
    failed = 0
    for group in GROUPS:
        marker = MARKER_OF_GROUP[group]
        whole = shards.collect_ids(["-m", marker])
        by_tier = {t: shards.collect_ids(["-m", marker_expression(t, group)]) for t in TIERS}
        both = set(by_tier["core"]) & set(by_tier["extended"])
        union = by_tier["core"] + by_tier["extended"]
        ok = _same_ids(union, whole) and not both and len(set(whole)) == len(whole)
        print(
            f"{group}: all {len(whole)}, core {len(by_tier['core'])} + extended {len(by_tier['extended'])}"
            f" = {len(union)}; in both tiers: {len(both)}: {'ok' if ok else 'MISMATCH'}"
        )
        failed += not ok
        for tier in TIERS:
            listed = set(files_of(tier, group))
            outside = sorted({i.split("::", 1)[0] for i in by_tier[tier]} - listed)
            if outside:
                failed += 1
                print(
                    f"  {tier}: tests in files the listing does not name: {outside[:5]}",
                    file=sys.stderr,
                )
            n = int(data["groups"][group]["blocks"])
            ids: list[str] = []
            for i in range(1, n + 1):
                files = select(tier, group, f"{i}/{n}")
                ids += (
                    shards.collect_ids(["-m", marker_expression(tier, group), *files])
                    if files
                    else []
                )
            # the rule tests run in the gate: they are not in a block (python only)
            rules = set(data["groups"]["rules"]["files"]) if group == "python" else set()
            expected = [i for i in by_tier[tier] if i.split("::", 1)[0] not in rules]
            same = _same_ids(ids, expected)
            print(
                f"  {tier}: {n} blocks together {len(ids)} of {len(expected)} IDs: {'ok' if same else 'MISMATCH'}"
            )
            failed += not same
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--check", action="store_true", help="every file has one tier; the file is valid"
    )
    parser.add_argument(
        "--strict", action="store_true", help="with --check: a file in no area is an error"
    )
    parser.add_argument(
        "--tier", choices=(*TIERS, "full"), help="list the test files of a tier (full: all)"
    )
    parser.add_argument(
        "--group", choices=("all", *GROUPS), default="all", help="with --tier: python, e2e or all"
    )
    parser.add_argument(
        "--marker",
        choices=GROUPS,
        help="with --tier: print the -m expression for pytest for that group",
    )
    parser.add_argument(
        "--plan", action="store_true", help="the blocks of a tier (all tiers without --tier)"
    )
    parser.add_argument(
        "--blocks",
        nargs="+",
        metavar="GROUP=N",
        help="with --plan: another number of blocks for a group (python=6), to see what it would give",
    )
    parser.add_argument(
        "--select", nargs=3, metavar=("TIER", "GROUP", "I/N"), help="the files of block I of N"
    )
    parser.add_argument(
        "--verify", action="store_true", help="compare the test IDs of the tiers with all (pytest)"
    )
    args = parser.parse_args()
    try:
        if args.check:
            return check(args.strict)
        if args.verify:
            return verify()
        if args.select:
            tier, group, spec = args.select
            if tier == "full" and group in (*GROUPS, "rules"):
                # the full run is core plus extended in the blocks of tests/ci_shards.json (the same as
                # tools/shard_tests.py --select), so its verification stays that of the whole suite
                print("\n".join(shards.select(group, spec)))
                return 0
            if tier not in TIERS or group not in GROUPS:
                sys.exit(
                    f"TIER is one of {(*TIERS, 'full')}, GROUP one of {GROUPS} (full also: rules)"
                )
            print("\n".join(select(tier, group, spec)))
            return 0
        if args.plan:
            override: dict[str, int] = {}
            for item in args.blocks or []:
                name, _, value = item.partition("=")
                if name not in GROUPS or not value.isdigit() or int(value) < 1:
                    sys.exit(f"--blocks wants group=number with a group of {GROUPS}, got {item!r}")
                override[name] = int(value)
            print(plan([args.tier] if args.tier in TIERS else list(TIERS), override))
            return 0
        if args.tier and args.marker:
            if args.tier == "full":
                print(MARKER_OF_GROUP[args.marker])
            else:
                print(marker_expression(args.tier, args.marker))
            return 0
        if args.tier:
            if args.tier == "full":
                print("\n".join(f.path for f in facts() if args.group in ("all", f.group)))
            else:
                print("\n".join(files_of(args.tier, args.group)))
            return 0
        print(distribution())
        return 0
    except (TierError, OSError, json.JSONDecodeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
