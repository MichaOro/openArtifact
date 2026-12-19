#!/usr/bin/env python3
"""The quick run (card #440): choose the tests that belong to the changed files, say why, run only those.

    tools/test_changed.py [--base REF]            choose, explain, run (Python, JavaScript, browser tests, static checks)
    tools/test_changed.py --explain [--base REF]  only the choice and the reasons, nothing runs
    tools/test_changed.py --full                  the full run: all tests, no choice
    tools/test_changed.py --no-types              without mypy        --cores 2,3   pin the runs to cores (taskset)
    tools/test_changed.py --select python|e2e|js  the chosen test files, one per line (what tools/test_audit.sh --changed runs)
    tools/test_changed.py --evaluate REV...       hit rate of the choice on past commits (see below)

What "changed" means: the difference between the working tree and the base (default: the merge base of HEAD and
``origin/main``, else ``main``), so committed, staged and unstaged changes and new files count.

How a file chooses tests (the reasons are printed, the order is the order of trust):

1. A changed test file always runs itself; a changed support module of the tests (``tests/*_support.py``,
   ``tests/e2e/helpers.py``) runs the test files that import it (the import graph of the tests, followed through support modules).
2. A changed Python source file: the **functions** that the diff touches (by their lines, in the new text) are looked up in the
   coverage map ``tests/coverage_map.json`` (``tools/test_map.py``): the test files whose run executed that function's body. A
   change outside every function (an import, a constant, a class body) is told by the names it binds: the test files that ran a
   function of the file, or of a file that imports it, which mentions one of the names. A statement that runs at import (a call, an
   ``if``) or a function the map does not know takes the test files that ran anything in that file. A function that is new in the diff has no test yet, but the test files that name it
   (as a word) and the ``test_<module>*.py`` files of the same name run too.
3. Browser tests: a template or a JavaScript or CSS file selects the page tests by (a) the words of the changed lines (class
   names, ids, strings) that a browser test file contains, (b) the pages that load the file (the routes of the pages, found in
   ``web/routes.py`` and the ``extends``/``include`` of the templates) when a test file names the route, and (c) when neither finds
   a test, a small set of broad browser tests (``BROWSER_SMOKE``), and the run says that this is all it did.
4. JavaScript unit tests always run completely (20 s).
5. The goldens that hash what the application serves (``GOLDENS``): a locale file, a template, or a static file that
   ``tests/test_assets_golden.py`` samples (its ``SAMPLE``) chooses the goldens that hash it. A hash carries no word of the change, so
   neither the map nor the words would find them.

The safety net, never left out:

* A source file **without a connection** (the map does not know it, no test imports or names it, no test file carries its name)
  does not select nothing: it selects the files of its package, and when that finds none either, every Python test.
* A **central file** (``CENTRAL``: ``tests/conftest.py``, ``tests/helpers.py``, ``pyproject.toml``, ``uv.lock``, ``database.py``,
  ``app.py``, ``engine/context.py``, the migrations, the node manifests) selects **all** tests; the workflow files and the
  Docker files select the rule tests (group ``rules`` of ``tests/ci_shards.json``) and the tests that name them.
* A file the tool does not know how to read (an unknown kind of file under ``openartifact/``) selects every Python test.
* The map is checked against the tree: a test file whose text is newer than the map is chosen always (the map says nothing
  about it) and the start says how old the map is.

``--evaluate REV...`` takes, for each commit, its changes against its parent, chooses with the source files only and
reports how many of the **test files that the commit itself touched** (the tests its author wrote or changed for that
change) were in the choice, and how much of the suite the choice is. It is a measure of the choice, not of the code.
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import fnmatch
import hashlib
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

import shard_tests  # noqa: E402  (the seconds of the files, tools/shard_tests.py)

PACKAGE = "openartifact"
MAP_FILE = Path(os.environ.get("OA_COVERAGE_MAP") or ROOT / "tests" / "coverage_map.json")

#: Change of one of these selects every test (python, browser). The reason is printed.
CENTRAL = {
    "tests/conftest.py": "the fixtures of every test",
    "tests/helpers.py": "the builders of every test",
    "pyproject.toml": "the configuration of pytest, coverage, ruff, mypy and the dependencies",
    "uv.lock": "the locked dependencies",
    "build-requirements.txt": "the dependencies of the build",
    "build-requirements.in": "the dependencies of the build",
    "alembic.ini": "the configuration of the migrations",
    "openartifact/database.py": "the database of every test",
    "openartifact/app.py": "the application every test builds",
    "openartifact/engine/context.py": "the context every run reads",
    "openartifact/config.py": "the settings of every test",
    "alembic/env.py": "the migration environment",
}
CENTRAL_PATTERNS = {
    "alembic/versions/*": "a migration: every test starts on the migrated database",
    "openartifact/graph/nodes/*": "a node manifest: it defines what every node is",
}
#: Change of one of these selects the rule tests and the tests that name the file, no more (nothing of it runs in a test).
WIDE_PATTERNS = {
    ".github/*": "CI workflow; only the CI checks it, the rule tests and the tests that read it run here",
    "Dockerfile": "the image; only the docker job checks it",
    "deploy/*": "the deployment files; only the docker job checks them",
    ".dockerignore": "the image; only the docker job checks it",
    "scripts/*": "scripts of the repository",
    "release-please-config.json": "release configuration",
    ".release-please-manifest.json": "release configuration",
}
#: The goldens that hash what the application serves, each with the files whose change can change its hash (pattern: what it hashes of
#: them). A golden holds a hash, no word of the change, so neither the map nor the words find it. Every template counts: a page draws its
#: regions by names given in Python, not by an ``include``. The personal page is hashed in English and without its dictionary, so only
#: the English texts reach it. A static file counts only when ``tests/test_assets_golden.py`` samples it (``STATIC_SAMPLE``): the pages
#: name a static file under the build of all of them, which the goldens take out with the module hints (``tests/golden_support.py``).
GOLDENS = {
    "tests/test_assets_golden.py": {
        "openartifact/i18n/locales/*": "the dictionary of every language, which every page carries",
        "openartifact/templates/*": "the page of every page route",
    },
    "tests/test_acting_person_golden.py": {
        "openartifact/i18n/locales/en.json": "the English texts of the personal settings page",
        "openartifact/templates/*": "the personal settings page, whose regions Python names, so every template counts",
    },
    "tests/test_shell_golden.py": {
        "openartifact/i18n/locales/en.json": "the English texts of the shell of every page",
        "openartifact/templates/*": "the shell of every page (sidebar, panels, stylesheet links), so every template counts",
    },
}
#: The golden whose ``SAMPLE`` (paths below ``openartifact/static``) names the static files it hashes; read from its text.
STATIC_SAMPLE = "tests/test_assets_golden.py"
#: What the quick run does for a browser-visible change when no browser test names a word or a route of it.
BROWSER_SMOKE = (
    "tests/e2e/test_board.py",
    "tests/e2e/test_dialog.py",
    "tests/e2e/test_layout.py",
)
#: A name that a diff touches must be this long to count as a word to find in the test texts ("get", "run" would hit all).
MIN_WORD = 8
#: With --narrow: a source file whose changed code was run by this share of all test files is chosen by names only.
UBIQUITY = 0.5
#: A word that this many browser test files carry does not tell which of them belong to a change.
GENERIC_WORD = 12
#: Parts of a path that name no area (a file ``static/js/components/combobox.js`` is about the combobox).
PLAIN_PARTS = {
    "openartifact", "static", "templates", "components", "model", "models", "view", "views", "page", "pages", "main",
    "index", "base", "css", "js", "html", "tasks", "test", "tests", "common", "style", "styles", "layout", "list",
}  # fmt: skip
#: How many files make a reason too broad to list in full.
LIST_LIMIT = 6

WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
KEBAB = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[-_]+[A-Za-z0-9]+)+")
DOTTED_KEY = re.compile(r"\b[a-z0-9_]+(?:\.[a-z0-9_]+){2,}\b")
JS_IMPORT = re.compile(
    r"""(?:import|export)\s[^;]*?from\s*["']([^"']+)["']|import\s*["']([^"']+)["']|import\(\s*["']([^"']+)["']\s*\)""",
    re.S,
)

# ── git ──────────────────────────────────────────────────────────────────────


def git(*args: str, check: bool = True) -> str:
    done = subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True, check=False, encoding="utf-8"
    )
    if check and done.returncode != 0:
        raise SystemExit(f"git {' '.join(args)}: {done.stderr.strip()}")
    return done.stdout


def default_base() -> str:
    for ref in ("origin/main", "main"):
        if (
            subprocess.run(
                ["git", "rev-parse", "--verify", "-q", ref],
                cwd=ROOT,
                capture_output=True,
                check=False,
            ).returncode
            == 0
        ):
            return git("merge-base", "HEAD", ref).strip()
    return git("rev-parse", "HEAD").strip()


@dataclass
class Change:
    path: str
    status: str  # A, M, D, R (the new path of a rename)
    old_path: str | None = None
    lines: set[int] = field(
        default_factory=set
    )  # lines of the new text that the diff added or touched
    whole: bool = False  # a new file or no usable hunks: every line counts
    added: list[str] = field(default_factory=list)  # text of the added lines
    removed: list[str] = field(default_factory=list)  # text of the removed lines


HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def parse_diff(text: str) -> list[Change]:
    """The files of ``git diff -U0 -M`` with the new-side lines of each hunk. A pure deletion marks the two lines around it."""
    changes: list[Change] = []
    current: Change | None = None
    new_line = 0
    for raw in text.splitlines():
        if raw.startswith("diff --git "):
            current = Change(path="", status="M")
            changes.append(current)
        elif current is None:
            continue
        elif raw.startswith("rename from "):
            current.old_path, current.status = raw[12:], "R"
        elif raw.startswith("rename to "):
            current.path = raw[10:]
        elif raw.startswith("new file"):
            current.status, current.whole = "A", True
        elif raw.startswith("deleted file"):
            current.status = "D"
        elif raw.startswith("+++ "):
            if raw[4:] != "/dev/null":
                current.path = raw[6:] if raw.startswith("+++ b/") else raw[4:]
        elif raw.startswith("--- "):
            if current.status == "D" and raw.startswith("--- a/"):
                current.path = raw[6:]
        elif raw.startswith("Binary files"):
            current.whole = True
            if not current.path:
                m = re.search(r" and b/(.+) differ", raw)
                current.path = m.group(1) if m else current.path
        elif raw.startswith("@@"):
            m = HUNK.match(raw)
            if m:
                start = int(m.group(3))
                count = int(m.group(4)) if m.group(4) is not None else 1
                new_line = start
                if count == 0:
                    current.lines.update({start, start + 1})
                else:
                    current.lines.update(range(start, start + count))
        elif raw.startswith("+") and not raw.startswith("+++"):
            current.added.append(raw[1:])
        elif raw.startswith("-") and not raw.startswith("---"):
            current.removed.append(raw[1:])
    del new_line
    return [c for c in changes if c.path]


def changes_since(base: str, rev: str | None = None) -> list[Change]:
    """The changes from ``base`` to the working tree (committed, staged, unstaged, new files) or to ``rev``."""
    args = ["diff", "-U0", "-M", "--no-color", "--no-ext-diff", base]
    if rev:
        args.append(rev)
    changes = parse_diff(git(*args))
    if rev is None:
        for path in git("ls-files", "--others", "--exclude-standard").splitlines():
            full = ROOT / path
            if full.is_file():
                try:
                    text = full.read_text(encoding="utf-8")
                except (UnicodeDecodeError, OSError):
                    changes.append(Change(path, "A", whole=True))
                    continue
                changes.append(Change(path, "A", whole=True, added=text.splitlines(), lines=set()))
    return changes


# ── the tests of the repository ──────────────────────────────────────────────


def is_test_file(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return (
        path.startswith("tests/")
        and path.endswith(".py")
        and (name.startswith("test_") or name.endswith("_test.py"))
    )


class Tests:
    """What the repository has: test files, their text, their imports. Read from the working tree (or a revision)."""

    def __init__(self, reader: Reader) -> None:
        self.reader = reader
        files = reader.list("tests")
        self.python = sorted(p for p in files if is_test_file(p) and "/e2e/" not in p)
        self.e2e = sorted(p for p in files if is_test_file(p) and "/e2e/" in p)
        self.js = sorted(p for p in files if p.startswith("tests/js/") and p.endswith(".test.mjs"))
        self.all_py = sorted(p for p in files if p.endswith(".py"))
        self.text: dict[str, str] = {}
        for p in [*self.python, *self.e2e, *self.js]:
            self.text[p] = reader.read(p) or ""
        self.imports: dict[str, set[str]] = {}
        for p in self.all_py:
            self.imports[p] = self._imports_of(p)

    def _imports_of(self, path: str) -> set[str]:
        """The repository files this Python file imports: ``openartifact`` modules and the modules of ``tests``."""
        text = self.text.get(path) or self.reader.read(path) or ""
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return set()
        out: set[str] = set()
        here = path.rsplit("/", 1)[0]
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    parts = here.split("/")
                    parts = parts[: len(parts) - (node.level - 1)]
                    base = ".".join([*parts, base] if base else parts)
                names = [base] + [f"{base}.{a.name}" for a in node.names]
            for name in names:
                rel = name.replace(".", "/")
                for candidate in (f"{rel}.py", f"{rel}/__init__.py"):
                    if self.reader.exists(candidate):
                        out.add(candidate)
        return out

    def importers(self, modules: set[str]) -> set[str]:
        """Test files that import one of ``modules`` directly, or through a support module of the tests."""
        found: set[str] = set()
        support = {p for p in self.all_py if not is_test_file(p)}
        frontier = set(modules)
        seen: set[str] = set()
        while frontier:
            frontier -= seen
            if not frontier:
                break
            seen |= frontier
            nxt: set[str] = set()
            for path, imported in self.imports.items():
                if imported & frontier:
                    if is_test_file(path):
                        found.add(path)
                    elif path in support:
                        nxt.add(path)
            frontier = nxt
        return found

    def mentioning(self, needle: str, among: list[str], word: bool = False) -> set[str]:
        if word:
            pattern = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(needle)}(?![A-Za-z0-9_])")
            return {p for p in among if pattern.search(self.text.get(p, ""))}
        return {p for p in among if needle in self.text.get(p, "")}


class Reader:
    """Reads the repository files from the working tree, or from a revision (for the evaluation)."""

    def __init__(self, rev: str | None = None) -> None:
        self.rev = rev
        self._list: list[str] | None = None
        self._blobs: dict[str, str] | None = None

    def read(self, path: str) -> str | None:
        if self.rev is None:
            full = ROOT / path
            if not full.is_file():
                return None
            try:
                return full.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                return None
        if self._blobs is None:
            self._blobs = self._load_blobs()
        return self._blobs.get(path)

    def _load_blobs(self) -> dict[str, str]:
        """The text files of a revision that the choice reads, in one call of the object reader (one process per file made an
        evaluation of eighteen commits take minutes)."""
        names = [
            p
            for p in sorted(self._all())
            if p.endswith((".py", ".js", ".mjs", ".html", ".yaml", ".json", ".css", ".md"))
            and p.startswith(("tests/", f"{PACKAGE}/", "tools/", "docs/", "alembic/"))
        ]
        done = subprocess.run(
            ["git", "cat-file", "--batch"],
            cwd=ROOT,
            input="".join(f"{self.rev}:{n}\n" for n in names).encode(),
            capture_output=True,
            check=False,
        )
        out: dict[str, str] = {}
        data = done.stdout
        pos = 0
        for name in names:
            line_end = data.index(b"\n", pos)
            header = data[pos:line_end].split()
            if len(header) == 3 and header[1] == b"blob":
                size = int(header[2])
                body = data[line_end + 1 : line_end + 1 + size]
                pos = line_end + 1 + size + 1
                with contextlib.suppress(UnicodeDecodeError):
                    out[name] = body.decode("utf-8")
            else:
                pos = line_end + 1
        return out

    def exists(self, path: str) -> bool:
        if self.rev is None:
            return (ROOT / path).is_file()
        return path in self._all()

    def _all(self) -> set[str]:
        if self._list is None:
            if self.rev is None:
                names = git("ls-files", "--cached", "--others", "--exclude-standard").splitlines()
            else:
                names = git("ls-tree", "-r", "--name-only", self.rev).splitlines()
            self._list = names
        return set(self._list)

    def list(self, prefix: str) -> list[str]:
        return sorted(p for p in self._all() if p.startswith(prefix + "/") and self.exists(p))


# ── the map ──────────────────────────────────────────────────────────────────


class CoverageMap:
    def __init__(self, data: dict[str, Any] | None) -> None:
        self.data = data
        self.tests: list[str] = [t["path"] for t in data["tests"]] if data else []
        self.sha1 = {t["path"]: t["sha1"] for t in data["tests"]} if data else {}
        self.sets = data["sets"] if data else []
        self.functions: dict[str, dict[str, int]] = data["functions"] if data else {}

    @classmethod
    def load(cls) -> CoverageMap:
        if not MAP_FILE.exists():
            return cls(None)
        return cls(json.loads(MAP_FILE.read_text(encoding="utf-8")))

    def knows(self, source: str) -> bool:
        return source in self.functions

    def tests_of_function(self, source: str, name: str) -> set[str] | None:
        """The test files that ran a function; ``None`` when the map does not know the function."""
        number = self.functions.get(source, {}).get(name)
        if number is None:
            return None
        return {self.tests[i] for i in self.sets[number]}

    def tests_of_file(self, source: str) -> set[str]:
        out: set[int] = set()
        for number in set(self.functions.get(source, {}).values()):
            out.update(self.sets[number])
        return {self.tests[i] for i in out}

    def stale(self, tests: Tests) -> set[str]:
        """Test files whose text differs from the one the map ran (or that the map does not have)."""
        out: set[str] = set()
        for path in tests.python:
            text = tests.text.get(path, "")
            digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]
            if self.sha1.get(path) != digest:
                out.add(path)
        return out


# ── the choice ───────────────────────────────────────────────────────────────


@dataclass
class Choice:
    python: set[str] = field(default_factory=set)
    e2e: set[str] = field(default_factory=set)
    everything: bool = False  # a central file: all tests
    rules: bool = False
    reasons: list[tuple[str, str, int, int]] = field(
        default_factory=list
    )  # file, why, python, e2e files
    notes: list[str] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)

    def add(self, path: str, why: str, python: set[str], e2e: set[str]) -> None:
        self.python |= python
        self.e2e |= e2e
        self.reasons.append((path, why, len(python), len(e2e)))


def functions_touched(
    ranges: list[tuple[int, int, str]], lines: set[int]
) -> tuple[set[str], set[int]]:
    """The innermost function of each changed line, and the lines that lay outside every function (header lines included)."""
    ordered = sorted(ranges, key=lambda r: (r[1] - r[0], r[0]))
    names: set[str] = set()
    outside: set[int] = set()
    for line in lines:
        for first, last, name in ordered:
            if first <= line <= last:
                names.add(name)
                break
        else:
            outside.add(line)
    return names, outside


def module_bindings(text: str) -> tuple[dict[str, str], list[str]]:
    """What the top level of a module binds, each name with a fingerprint of how (an import, the value of an assignment, a class
    without its methods), and the statements that run something at import (a call, an ``if``, a ``with``), as fingerprints."""
    binds: dict[str, str] = {}
    opaque: list[str] = []
    for node in ast.parse(text).body:
        if isinstance(node, ast.Import | ast.ImportFrom):
            for alias in node.names:
                key = (alias.asname or alias.name).split(".")[0]
                module = getattr(node, "module", None)
                level = getattr(node, "level", 0)
                binds[key] = f"import {level} {module} {alias.name} {alias.asname}"
        elif isinstance(node, ast.Assign) and all(isinstance(t, ast.Name) for t in node.targets):
            for target in node.targets:
                binds[target.id] = ast.dump(node.value)  # type: ignore[attr-defined]
        elif isinstance(node, ast.AnnAssign | ast.AugAssign) and isinstance(node.target, ast.Name):
            binds[node.target.id] = ast.dump(node)
        elif isinstance(node, ast.ClassDef):
            body = [
                b for b in node.body if not isinstance(b, ast.FunctionDef | ast.AsyncFunctionDef)
            ]
            binds[node.name] = ast.dump(ast.Module(body=[*body], type_ignores=[])) + ast.dump(
                ast.Tuple(elts=[*node.bases, *node.decorator_list], ctx=ast.Load())
            )
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue  # by its lines (the header and the decorators belong to the function)
        elif (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            continue  # a docstring
        else:
            opaque.append(ast.dump(node))
    return binds, opaque


def module_level_change(old: str | None, new: str) -> tuple[set[str], bool]:
    """The module-level names whose binding changed or went away (a name that is new cannot be used by code that is not
    changed), and whether a statement that runs at import changed. Without the old text: nothing is known, so opaque."""
    if old is None:
        return set(), True
    try:
        before, before_opaque = module_bindings(old)
        after, after_opaque = module_bindings(new)
    except SyntaxError:
        return set(), True
    changed = {n for n, how in before.items() if after.get(n) != how}
    return changed, sorted(before_opaque) != sorted(after_opaque)


def references_by_function(text: str) -> dict[str, set[str]]:
    """Qualified name of each function -> the names and attributes its body mentions."""
    refs: dict[str, set[str]] = {}

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                name = f"{prefix}{child.name}"
                used: set[str] = set()
                for sub in ast.walk(child):
                    if isinstance(sub, ast.Name):
                        used.add(sub.id)
                    elif isinstance(sub, ast.Attribute):
                        used.add(sub.attr)
                refs[name] = used
                visit(child, f"{name}.")
            elif isinstance(child, ast.ClassDef):
                visit(child, f"{prefix}{child.name}.")
            else:
                visit(child, prefix)

    try:
        visit(ast.parse(text), "")
    except SyntaxError:
        return {}
    return refs


def function_ranges_with_header(text: str) -> list[tuple[int, int, str]]:
    """Like ``test_map.function_ranges`` but a function starts at its first decorator: a change of the signature or of a route
    decorator belongs to the function."""
    out: list[tuple[int, int, str]] = []

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                name = f"{prefix}{child.name}"
                first = min([child.lineno, *[d.lineno for d in child.decorator_list]])
                out.append((first, child.end_lineno or child.lineno, name))
                visit(child, f"{name}.")
            elif isinstance(child, ast.ClassDef):
                visit(child, f"{prefix}{child.name}.")
            else:
                visit(child, prefix)

    visit(ast.parse(text), "")
    return out


def only_blank_or_comment(change: Change) -> bool:
    texts = [*change.added, *change.removed]
    return bool(texts) and all(not t.strip() or t.strip().startswith("#") for t in texts)


def dotted(path: str) -> str:
    return path[:-3].replace("/", ".") if path.endswith(".py") else path


def words_of(change: Change, source: str) -> set[str]:
    """Names and strings of the changed lines that a test could carry: kebab and snake case words, dotted keys."""
    out: set[str] = set()
    for text in [*change.added, *change.removed]:
        for m in KEBAB.finditer(text):
            if len(m.group()) >= 6:
                out.add(m.group())
        for m in DOTTED_KEY.finditer(text):
            if len(m.group()) >= 8:
                out.add(m.group())
        if source.endswith((".json", ".yaml", ".yml")):
            for m in re.finditer(r'"([^"\n]{6,})"\s*,?\s*$', text):
                out.add(m.group(1))
    return out


def sampled_static(text: str | None) -> set[str] | None:
    """The paths of the repository that the ``SAMPLE`` of a golden names (paths below ``openartifact/static``, a ``..`` resolved:
    ``js/../css/base.css`` is ``openartifact/static/css/base.css``). An empty set without the golden, ``None`` when it has no
    ``SAMPLE`` the tool can read (then every static file counts)."""
    if text is None:
        return set()
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "SAMPLE" for t in node.targets
        ):
            try:
                sample = ast.literal_eval(node.value)
            except (ValueError, TypeError, SyntaxError):
                return None
            if not isinstance(sample, tuple | list):
                return None
            return {
                posixpath.normpath(f"{PACKAGE}/static/{rel}")
                for rel in sample
                if isinstance(rel, str)
            }
    return None


@dataclass
class Pages:
    """The pages of the web interface: template -> routes and the function that renders it, template -> templates it holds."""

    routes: dict[str, list[tuple[str, str]]]  # template -> [(route path, function name)]
    holds: dict[str, set[str]]  # template -> templates it extends or includes
    entries: dict[str, set[str]]  # template -> script entries (module scripts it loads)

    @classmethod
    def read(cls, reader: Reader) -> Pages:
        routes: dict[str, list[tuple[str, str]]] = {}
        text = reader.read(f"{PACKAGE}/web/routes.py") or ""
        try:
            tree = ast.parse(text)
        except SyntaxError:
            tree = ast.parse("")
        defs = {
            n.name: n
            for n in ast.walk(tree)
            if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
        }

        def templates_of(node: ast.AST, depth: int = 2) -> set[str]:
            """The ``.html`` names in a function and in the module functions it calls (a helper renders the page)."""
            found: set[str] = set()
            for c in ast.walk(node):
                if (
                    isinstance(c, ast.Constant)
                    and isinstance(c.value, str)
                    and c.value.endswith(".html")
                ):
                    found.add(c.value)
                elif (
                    depth
                    and isinstance(c, ast.Call)
                    and isinstance(c.func, ast.Name)
                    and c.func.id in defs
                    and defs[c.func.id] is not node
                ):
                    found |= templates_of(defs[c.func.id], depth - 1)
            return found

        for node in defs.values():
            paths = []
            for dec in node.decorator_list:
                if isinstance(dec, ast.Call) and dec.args and isinstance(dec.args[0], ast.Constant):
                    value = dec.args[0].value
                    if isinstance(value, str) and value.startswith("/"):
                        paths.append(value)
            for template in templates_of(node):
                for path in paths:
                    routes.setdefault(template, []).append((path, node.name))
        holds: dict[str, set[str]] = {}
        entries: dict[str, set[str]] = {}
        for p in reader.list(f"{PACKAGE}/templates"):
            body = reader.read(p) or ""
            rel = p[len(f"{PACKAGE}/templates/") :]
            holds[rel] = set(
                re.findall(r"""\{%\s*(?:extends|include|import|from)\s+["']([^"']+)["']""", body)
            )
            entries[rel] = set(
                re.findall(r"""src="(?:/static/js/|\{\{\s*static_url\('js/)([^"']+\.js)""", body)
            )
        # a route function that builds its template by a helper (``_page(request, "x.html", ...)``) is found by the constant
        return cls(routes, holds, entries)

    def pages_using(self, template: str) -> set[str]:
        """The templates a route renders that hold ``template`` (through extends/include, any depth), or are it."""
        out: set[str] = set()
        for page in self.routes:
            seen: set[str] = set()
            todo = [page]
            while todo:
                t = todo.pop()
                if t in seen:
                    continue
                seen.add(t)
                todo.extend(self.holds.get(t, ()))
            if template in seen:
                out.add(page)
        return out

    def scripts_of(self, page: str) -> set[str]:
        """The script entries a page loads, with those of the templates it holds."""
        out: set[str] = set()
        seen: set[str] = set()
        todo = [page]
        while todo:
            t = todo.pop()
            if t in seen:
                continue
            seen.add(t)
            out |= self.entries.get(t, set())
            todo.extend(self.holds.get(t, ()))
        return out


def js_graph(reader: Reader) -> dict[str, set[str]]:
    """File -> files it imports, for the JavaScript of the application (static/js, relative paths of the repository)."""
    graph: dict[str, set[str]] = {}
    base = f"{PACKAGE}/static/js"
    for p in reader.list(base):
        if not p.endswith(".js"):
            continue
        deps: set[str] = set()
        for m in JS_IMPORT.finditer(reader.read(p) or ""):
            spec = next((g for g in m.groups() if g), "")
            if spec.startswith("."):
                parts: list[str] = []
                for piece in [*p.split("/")[:-1], *spec.split("/")]:
                    if piece == "..":
                        if parts:
                            parts.pop()
                    elif piece != ".":
                        parts.append(piece)
                deps.add("/".join(parts))
        graph[p] = deps
    return graph


def reachable_from(graph: dict[str, set[str]], entry: str) -> set[str]:
    seen: set[str] = set()
    todo = [entry]
    while todo:
        x = todo.pop()
        if x in seen:
            continue
        seen.add(x)
        todo.extend(graph.get(x, ()))
    return seen


class Selector:
    def __init__(
        self,
        reader: Reader,
        cmap: CoverageMap,
        base_reader: Reader | None = None,
        narrow: bool = False,
    ) -> None:
        self.narrow = narrow
        self.reader = reader
        self.base_reader = base_reader
        self.map = cmap
        self.tests = Tests(reader)
        self.pages = Pages.read(reader)
        self.jsgraph = js_graph(reader)
        self.all_python = list(self.tests.python)
        self.all_e2e = list(self.tests.e2e)
        # test files whose text is not the one the map ran: the map says nothing of them, so a name or an import chooses them
        self.stale = self.map.stale(self.tests) if self.map.data else set(self.all_python)
        shards = _shards()
        self.rules = [p for p in shards.get("rules", []) if p in self.tests.python]
        self.sampled = sampled_static(self.tests.text.get(STATIC_SAMPLE))
        self._index: dict[str, dict[str, set[str]]] | None = None

    # -- one change ----------------------------------------------------------

    def choose(self, changes: list[Change]) -> Choice:
        choice = Choice()
        for change in changes:
            path = change.path
            if change.status == "D":
                self._deleted(change, choice)
                self._goldens(change, choice)
                continue
            reason_central = self._central(path)
            if reason_central:
                choice.everything = True
                choice.add(
                    path,
                    f"central file ({reason_central}): all tests",
                    set(self.all_python),
                    set(self.all_e2e),
                )
                continue
            wide = next(
                (why for pat, why in WIDE_PATTERNS.items() if fnmatch.fnmatch(path, pat)), None
            )
            if wide:
                self._wide(change, wide, choice)
            elif is_test_file(path):
                self._test_file(change, choice)
            elif path.startswith("tests/js/"):
                choice.add(path, "JavaScript test (all JavaScript tests run anyway)", set(), set())
            elif path.startswith("tests/") and path.endswith(".py"):
                self._support(change, choice)
            elif path.startswith("tests/"):
                self._data_file(change, choice)
            elif path.startswith(f"{PACKAGE}/") and path.endswith(".py"):
                self._python_source(change, choice)
            elif path.startswith(f"{PACKAGE}/static/") or path.startswith(f"{PACKAGE}/templates/"):
                self._web(change, choice)
            elif path.startswith(f"{PACKAGE}/i18n/"):
                self._i18n(change, choice)
            elif path.startswith(f"{PACKAGE}/ui/forms/"):
                self._forms(change, choice)
            elif path.startswith(f"{PACKAGE}/runtime/keys/"):
                self._data_file(change, choice)
            elif path.startswith(f"{PACKAGE}/"):
                self._unknown(change, choice)
            elif path.startswith("docs/") or path.endswith(".md") or path == "LICENSE":
                self._docs(change, choice)
            elif path.startswith("tools/"):
                self._tool(change, choice)
            elif path in {
                ".gitignore",
                ".editorconfig",
                ".python-version",
                "quarantine.json",
            } or path.startswith("alembic/"):
                self._data_file(change, choice)
            else:
                self._unknown(change, choice)
            self._goldens(change, choice)
        if choice.everything:
            choice.python = set(self.all_python)
            choice.e2e = set(self.all_e2e)
        # the map may name a test file that is gone or moved since it was written: only files that exist run
        choice.python &= set(self.all_python)
        choice.e2e &= set(self.all_e2e)
        return choice

    def _central(self, path: str) -> str | None:
        if path in CENTRAL:
            return CENTRAL[path]
        for pattern, why in CENTRAL_PATTERNS.items():
            if fnmatch.fnmatch(path, pattern):
                return why
        return None

    # -- kinds of files ------------------------------------------------------

    def _deleted(self, change: Change, choice: Choice) -> None:
        path = change.path
        if is_test_file(path) or path.startswith("tests/js/"):
            choice.ignored.append(
                f"{path}: deleted test file (its tests are gone; the files that imported it are chosen)"
            )
            return
        if path.startswith(f"{PACKAGE}/") and path.endswith(".py"):
            py = self.map.tests_of_file(path) | self._imports_and_mentions(path)
            choice.add(path, "deleted source file: everything that ran or named it", py, set())
            if not py:
                self._fallback_package(path, "deleted and not known", choice)
        elif path.startswith("tests/") and path.endswith(".py"):
            self._support(change, choice)
        else:
            choice.add(
                path, "deleted file: the tests that name it", self._mentions_of_path(path), set()
            )

    def _test_file(self, change: Change, choice: Choice) -> None:
        path = change.path
        if "/e2e/" in path:
            if path.endswith(("conftest.py",)):
                choice.add(
                    path,
                    "conftest of the browser tests: all browser tests",
                    set(),
                    set(self.all_e2e),
                )
            else:
                choice.add(path, "changed browser test file: runs itself", set(), {path})
        else:
            choice.add(path, "changed test file: runs itself", {path}, set())

    def _support(self, change: Change, choice: Choice) -> None:
        path = change.path
        if path.endswith("conftest.py") and "/e2e/" in path:
            choice.add(
                path, "conftest of the browser tests: all browser tests", set(), set(self.all_e2e)
            )
            return
        if path.endswith("conftest.py"):
            directory = path.rsplit("/", 1)[0] + "/"
            under = {p for p in self.all_python if p.startswith(directory)}
            choice.add(path, "conftest: every test file below it", under, set())
            return
        users = self.tests.importers({path})
        py = {p for p in users if "/e2e/" not in p}
        e2e = {p for p in users if "/e2e/" in p}
        choice.add(path, "support module of the tests: the test files that import it", py, e2e)
        if not users:
            self._fallback_everything_of_tests(path, choice)

    def _data_file(self, change: Change, choice: Choice) -> None:
        path = change.path
        found = self._mentions_of_path(path)
        py = {p for p in found if p in set(self.all_python)}
        e2e = {p for p in found if p in set(self.all_e2e)}
        if path.startswith("alembic/") and not (py or e2e):
            py = set(self.all_python)
            choice.add(
                path,
                "migration environment file without a test that names it: all Python tests",
                py,
                set(),
            )
            return
        choice.add(path, "data file: the tests that name it", py, e2e)
        if not found:
            choice.notes.append(
                f"{path}: no test names this file; checked only by the static checks"
            )

    def _docs(self, change: Change, choice: Choice) -> None:
        path = change.path
        found = self._mentions_of_path(path)
        py = {p for p in found if p in set(self.all_python)}
        if path.startswith("docs/handbook") or path.startswith(f"{PACKAGE}/handbook"):
            py |= set(self.rules)
            choice.add(
                path,
                "handbook text: the rule tests (handbook, help texts) and the tests that name it",
                py,
                set(),
            )
        else:
            choice.add(path, "document: the links check, and the tests that name it", py, set())

    def _tool(self, change: Change, choice: Choice) -> None:
        path = change.path
        stem = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        found = self._mentions_of_path(path) | {
            p for p in self.all_python if p.rsplit("/", 1)[-1].startswith(f"test_{stem}")
        }
        py = {p for p in found if p in set(self.all_python)}
        choice.add(path, "tool: the tests that name it", py, set())
        if not py:
            choice.notes.append(f"{path}: no test names this tool")

    def _wide(self, change: Change, why: str, choice: Choice) -> None:
        found = self._mentions_of_path(change.path)
        py = {p for p in found if p in set(self.all_python)} | set(self.rules)
        choice.rules = True
        choice.add(change.path, f"{why}", py, set())

    def _unknown(self, change: Change, choice: Choice) -> None:
        choice.everything = True
        choice.add(
            change.path,
            "a kind of file the quick run does not know: all tests (safety net)",
            set(self.all_python),
            set(self.all_e2e),
        )

    # -- Python source -------------------------------------------------------

    def _imports_and_mentions(self, path: str) -> set[str]:
        modules = {path}
        found = self.tests.importers(modules) & set(self.all_python)
        found |= self._mentions_of_path(path) & set(self.all_python)
        return found

    def _mentions_of_path(self, path: str) -> set[str]:
        """Test files that carry the path of a file (``openartifact/a/b.py``, ``a/b.py``, ``openartifact.a.b``) in their text."""
        forms = {path}
        parts = path.split("/")
        if len(parts) >= 2:
            forms.add("/".join(parts[-2:]))
        if path.endswith(".py"):
            forms.add(dotted(path))
        among = [*self.all_python, *self.all_e2e, *self.tests.js]
        found: set[str] = set()
        for form in forms:
            if len(form) >= 6:
                found |= self.tests.mentioning(form, among)
        return found

    def _python_source(self, change: Change, choice: Choice) -> None:
        path = change.path
        if only_blank_or_comment(change) and not change.whole:
            choice.ignored.append(f"{path}: only comments or blank lines changed")
            return
        text = self.reader.read(path) or ""
        try:
            ranges = function_ranges_with_header(text)
        except SyntaxError:
            choice.everything = True
            choice.add(
                path,
                "does not parse: all tests (safety net)",
                set(self.all_python),
                set(self.all_e2e),
            )
            return
        old_names: set[str] | None = None
        if self.base_reader is not None and change.status != "A":
            old_path = change.old_path or path
            old_text = self.base_reader.read(old_path)
            if old_text is not None:
                try:
                    old_names = {n for _, _, n in function_ranges_with_header(old_text)}
                except SyntaxError:
                    old_names = None
        source_lines = text.splitlines()
        lines = set(range(1, len(source_lines) + 1)) if change.whole else change.lines
        # a blank or comment line is no change of behaviour (it lies between functions when a function is added or removed)
        lines = {
            n
            for n in lines
            if 1 <= n <= len(source_lines)
            and source_lines[n - 1].strip()
            and not source_lines[n - 1].strip().startswith("#")
        }
        names, _ = functions_touched(ranges, lines)
        old_text_for_module = (
            self.base_reader.read(change.old_path or path)
            if self.base_reader is not None and change.status != "A"
            else None
        )
        module_names: set[str]
        if change.status == "A":
            module_names, opaque = set(), False  # a new file: no code that is not new can use it
        else:
            module_names, opaque = module_level_change(old_text_for_module, text)
        py: set[str] = set()
        why: list[str] = []
        known = self.map.knows(path)
        unknown_names: set[str] = set()
        for name in sorted(names):
            hit = self.map.tests_of_function(path, name)
            if hit is not None:
                py |= hit
            elif old_names is not None and name not in old_names:
                continue  # new in this change: nothing ran it before; callers are changed lines or new tests
            else:
                unknown_names.add(name)
        if old_names is not None:
            new_names = {n for _, _, n in ranges}
            for name in sorted(
                old_names - new_names
            ):  # removed or renamed: the tests that ran it before
                hit = self.map.tests_of_function(path, name)
                if hit is not None:
                    py |= hit
                    names.add(f"{name} (removed)")
                else:
                    unknown_names.add(f"{name} (removed)")
        if not names and not unknown_names and not module_names and not opaque:
            choice.ignored.append(
                f"{path}: no function and no existing module-level name changed (a new name cannot be used by code that is not changed)"
            )
            return
        if names:
            why.append(f"{len(names)} function(s) touched ({_short(sorted(names))})")
        if module_names:
            dependents = self._dependents(path, module_names)
            py |= dependents
            why.append(
                f"module level: {_short(sorted(module_names))} -> {len(dependents)} test file(s) that ran a function using it"
            )
        file_level = opaque or bool(unknown_names) or (change.whole and not names)
        if file_level and known:
            py |= self.map.tests_of_file(path)
            what = "a module-level statement that runs at import" if opaque else "not in the map"
            detail = f": {_short(sorted(unknown_names))}" if unknown_names else ""
            why.append(f"file level ({what}{detail})")
        narrowed = False
        if self.narrow and len(py) >= UBIQUITY * len(self.all_python):
            # --narrow: what half of all test files run is the startup path of every application test; the tests that name
            # it stand for them. Not safe, and said so.
            narrowed = True
            why.append(
                f"NARROWED (--narrow): {len(py)} test files ran it, only the tests that name it are chosen"
            )
            choice.notes.append(
                f"{path}: run by {len(py)} of {len(self.all_python)} test files; --narrow kept only the tests that name it, "
                "run the full set before a PR"
            )
            py = set(self.rules) | (self._mentions_of_path(path) & set(self.all_python))
        # the tests that name the module, import it or carry its file name; and that name a touched function
        named = self._imports_and_mentions(path)
        stem = path.rsplit("/", 1)[-1][:-3]
        convention = {
            p
            for p in self.all_python
            if re.fullmatch(rf"tests/test_{re.escape(stem)}(_[a-z0-9_]+)?\.py", p)
        }
        words: set[str] = set()
        for name in names:
            for piece in name.split("."):
                if len(piece) >= MIN_WORD and not piece.startswith("__"):
                    words.add(piece)
        by_word: set[str] = set()
        for word in words:
            by_word |= self.tests.mentioning(word, self.all_python, word=True)
        if known:
            py |= convention | by_word | (named & self.stale)
            if named - py and not py and not narrowed:
                py |= named
        else:
            py |= named | convention | by_word
        if not known and not py:
            self._fallback_package(path, "no test ran, imports or names this module", choice)
            return
        if not py and not names and not module_names and not opaque:
            choice.ignored.append(
                f"{path}: no function and no existing module-level name changed (a new name cannot be used by code that is not changed)"
            )
            return
        if not py and known:
            # the map knows the file but no test ran what changed: widen to the file, then to the package
            py |= self.map.tests_of_file(path)
            why.append("no test ran the changed function: the tests of the whole file")
            if not py:
                self._fallback_package(path, "no test ran any function of this module", choice)
                return
        # the pages a route function renders: the browser tests of that page
        e2e = self._pages_of_route_functions(path, names)
        choice.add(path, "; ".join(why) or "module changed", py, e2e)

    def _dependents(self, path: str, names: set[str]) -> set[str]:
        """The test files that ran a function that mentions one of the module-level ``names`` of ``path``: the functions of the
        file itself and those of the source files that import it."""
        found: set[str] = set()
        index = self._source_index()
        for other, refs in index.items():
            if other != path and path not in self.tests.imports.get(other, set()):
                continue
            for qualname, used in refs.items():
                if used & names:
                    hit = self.map.tests_of_function(other, qualname)
                    if hit:
                        found |= hit
        for word in names:
            if len(word) >= MIN_WORD:
                found |= self.tests.mentioning(word, self.all_python, word=True)
        return found

    def _source_index(self) -> dict[str, dict[str, set[str]]]:
        if self._index is None:
            self._index = {}
            for p in self.reader.list(PACKAGE):
                if p.endswith(".py"):
                    self._index[p] = references_by_function(self.reader.read(p) or "")
                    self.tests.imports.setdefault(p, self.tests._imports_of(p))
        return self._index

    def _pages_of_route_functions(self, path: str, names: set[str]) -> set[str]:
        if path != f"{PACKAGE}/web/routes.py":
            return set()
        e2e: set[str] = set()
        for routes in self.pages.routes.values():
            for route, func in routes:
                if func in names:
                    e2e |= self._tests_of_route(route)
        return e2e

    def _fallback_package(self, path: str, reason: str, choice: Choice) -> None:
        package = path.rsplit("/", 1)[0] + "/"
        py: set[str] = set()
        for source in self.map.functions:
            if source.rsplit("/", 1)[0] + "/" == package and source != path:
                py |= self.map.tests_of_file(source)
        if py:
            choice.add(
                path, f"{reason}: the tests of the files of its package ({package})", py, set()
            )
            choice.notes.append(f"{path}: {reason}; widened to its package")
        else:
            choice.everything = True
            choice.add(
                path,
                f"{reason}, and its package is not known either: all Python tests (safety net)",
                set(self.all_python),
                set(),
            )

    def _fallback_everything_of_tests(self, path: str, choice: Choice) -> None:
        directory = path.rsplit("/", 1)[0] + "/"
        py = {p for p in self.all_python if p.startswith(directory)}
        choice.add(
            path, "support module that no test imports: the test files of its directory", py, set()
        )

    # -- web files -----------------------------------------------------------

    def _tests_of_route(self, route: str) -> set[str]:
        """The browser tests that name a route (``/agents``, ``/artifacts/``): by its literal prefix before a parameter."""
        prefix = route.split("{", 1)[0].rstrip("/") or "/"
        if prefix == "/":
            return set()
        needle = prefix
        # not behind a letter or digit: "/api/agents" is not the page "/agents"
        pattern = re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(needle)}(?![A-Za-z0-9_-])")
        return {p for p in self.all_e2e if pattern.search(self.tests.text.get(p, ""))}

    def _web(self, change: Change, choice: Choice) -> None:
        path = change.path
        words = words_of(change, path)
        e2e: set[str] = set()
        py: set[str] = set()
        why: list[str] = []
        generic = 0
        for word in sorted(words):
            hits = self.tests.mentioning(word, self.all_e2e)
            if (
                len(hits) > GENERIC_WORD
            ):  # a word half the browser tests carry (a common class) says nothing
                generic += 1
                continue
            e2e |= hits
            if path.startswith(f"{PACKAGE}/templates/"):
                py |= self.tests.mentioning(word, self.all_python)
        if words:
            why.append(
                f"{len(words)} word(s) of the changed lines ({generic} too common to tell), "
                f"named by {len(e2e)} browser and {len(py)} Python test files"
            )
        named = self._by_name(path, self.all_e2e)
        if named:
            e2e |= named
            why.append(
                f"{len(named)} browser test file(s) of the same name ({_short(sorted(named), 2)})"
            )
        pages = self._pages_of(path)
        page_tests: set[str] = set()
        routes: list[str] = []
        board = False
        for page in pages:
            for route, func in self.pages.routes.get(page, []):
                routes.append(route)
                if route == "/":
                    board = True
                page_tests |= self._tests_of_route(route)
                hit = self.map.tests_of_function(f"{PACKAGE}/web/routes.py", func)
                if hit:
                    py |= hit
        if routes:
            why.append(
                f"page(s) {_short(sorted(set(routes)))}: {len(page_tests)} browser test files name the route"
                + ("" if not e2e else " (not used: the words found tests)")
            )
        if not e2e:
            e2e |= page_tests
        if path.startswith(f"{PACKAGE}/static/"):
            py |= self._mentions_of_path(path) & set(self.all_python)
        if not e2e or (board and not words):
            smoke = {p for p in BROWSER_SMOKE if p in set(self.all_e2e)}
            e2e |= smoke
            why.append(
                f"no browser test names it or the board page loads it: the smoke set ({len(smoke)} files)"
            )
            choice.notes.append(
                f"{path}: the browser tests that exercise it were not found; only the smoke set ran, run the browser tests of the page before a PR"
            )
        choice.add(path, "; ".join(why) or "web file", py, e2e)

    @staticmethod
    def _stems(text: str) -> set[str]:
        """The parts of a name in the singular (``comments-tab`` gives comment and tab): 4 letters or more."""
        parts = {p for p in re.split(r"[^a-z0-9]+", text.lower()) if p}
        return {
            p[:-1] if p.endswith("s") and len(p) > 4 else p for p in parts if len(p) >= 4
        } - PLAIN_PARTS

    def _by_name(self, path: str, among: list[str]) -> set[str]:
        """Test files whose name shares a part with the file's: ``comments.css`` and ``test_comments.py``."""
        mine = self._stems(path.rsplit(".", 1)[0])
        out: set[str] = set()
        for test in among:
            name = test.rsplit("/", 1)[-1][len("test_") : -len(".py")]
            if mine & self._stems(name):
                out.add(test)
        return out

    def _pages_of(self, path: str) -> set[str]:
        """The page templates that a template, script or style file belongs to."""
        base = f"{PACKAGE}/templates/"
        if path.startswith(base):
            return self.pages.pages_using(path[len(base) :])
        if path.startswith(f"{PACKAGE}/static/js/"):
            owners = {entry for page in self.pages.routes for entry in self.pages.scripts_of(page)}
            hits: set[str] = set()
            for entry in owners:
                if path in reachable_from(self.jsgraph, f"{PACKAGE}/static/js/{entry}"):
                    hits.add(entry)
            return {
                page
                for page in self.pages.routes
                if any(e in hits for e in self.pages.scripts_of(page))
            }
        return set(self.pages.routes)  # a style or an image: every page

    def _forms(self, change: Change, choice: Choice) -> None:
        """A form manifest: the tests of the forms, the rule tests, the tests that name the file or a word of the change."""
        path = change.path
        py = {p for p in self.all_python if "form" in p.rsplit("/", 1)[-1]} | set(self.rules)
        e2e: set[str] = set()
        for word in words_of(change, path):
            e2e |= self.tests.mentioning(word, self.all_e2e)
            py |= self.tests.mentioning(word, self.all_python)
        found = self._mentions_of_path(path)
        py |= found & set(self.all_python)
        e2e |= found & set(self.all_e2e)
        choice.add(
            path,
            "form manifest: the form tests, the rule tests and the tests that name it or its words",
            py,
            e2e,
        )

    def _i18n(self, change: Change, choice: Choice) -> None:
        path = change.path
        words = words_of(change, path)
        e2e: set[str] = set()
        py: set[str] = set(self.rules)
        for word in words:
            e2e |= self.tests.mentioning(word, self.all_e2e)
            py |= self.tests.mentioning(word, self.all_python)
        choice.add(
            path,
            f"translation file: the rule tests (translations) and the tests that name {len(words)} changed word(s)",
            py,
            e2e,
        )

    # -- goldens -------------------------------------------------------------

    def _goldens(self, change: Change, choice: Choice) -> None:
        """The goldens that hash what a changed, new, moved or deleted file serves (``GOLDENS``, the ``SAMPLE`` of ``STATIC_SAMPLE``)."""
        paths = {change.path, *([change.old_path] if change.old_path else [])}
        found: dict[str, str] = {}
        for golden, hashed in GOLDENS.items():
            for pattern, what in hashed.items():
                if any(fnmatch.fnmatch(p, pattern) for p in paths):
                    found[golden] = what
                    break
        if STATIC_SAMPLE not in found:
            if self.sampled is None and any(p.startswith(f"{PACKAGE}/static/") for p in paths):
                found[STATIC_SAMPLE] = (
                    "a static file: its SAMPLE cannot be read, so every static file counts (safety net)"
                )
            elif self.sampled and paths & self.sampled:
                found[STATIC_SAMPLE] = "the bytes of a static file of its SAMPLE"
        found = {golden: what for golden, what in found.items() if golden in self.all_python}
        if found:
            choice.add(
                change.path,
                "hashed by a golden: "
                + ", ".join(f"{golden} ({what})" for golden, what in found.items()),
                set(found),
                set(),
            )


def _short(items: list[str], limit: int = 4) -> str:
    return ", ".join(items[:limit]) + (f" +{len(items) - limit}" if len(items) > limit else "")


def _shards() -> dict[str, list[str]]:
    try:
        data = json.loads((ROOT / "tests" / "ci_shards.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {name: list(group["files"]) for name, group in data["groups"].items()}


# ── the cost ─────────────────────────────────────────────────────────────────


def cost(files: set[str]) -> tuple[int, float]:
    """(tests, seconds) of test files by tests/ci_shards.json, or the estimate of tools/shard_tests.py for a new file."""
    try:
        data = json.loads((ROOT / "tests" / "ci_shards.json").read_text(encoding="utf-8"))
        known = {p: e for g in data["groups"].values() for p, e in g["files"].items()}
    except (OSError, ValueError):
        known = {}
    tests = 0
    seconds = 0.0
    for path in files:
        if path in known:
            tests += int(known[path]["tests"])
            seconds += float(known[path]["seconds"])
        elif (ROOT / path).is_file():
            n, s = shard_tests.estimate(path)
            tests += n
            seconds += s
    return tests, seconds


def minutes(seconds: float) -> str:
    return f"{seconds:.0f} s" if seconds < 90 else f"{seconds / 60:.0f} min"


# ── the report ───────────────────────────────────────────────────────────────


def explain(
    choice: Choice, sel: Selector, base: str, changes: list[Change], with_types: bool
) -> str:
    py_tests, py_s = cost(choice.python)
    e2e_tests, e2e_s = cost(choice.e2e)
    all_py = cost(set(sel.all_python))
    all_e2e = cost(set(sel.all_e2e))
    out = [f"Quick run against {base[:10]}: {len(changes)} changed file(s)"]
    if sel.map.data:
        out.append(f"Coverage map of commit {sel.map.data['commit']} ({sel.map.data['built']}).")
    else:
        out.append(
            "No coverage map (tests/coverage_map.json): the choice rests on imports and names only."
        )
    out.append(
        f"Selected: {len(choice.python)} of {len(sel.all_python)} Python test files "
        f"({py_tests} of {all_py[0]} tests, about {minutes(py_s)}), "
        f"{len(choice.e2e)} of {len(sel.all_e2e)} browser test files ({e2e_tests} of {all_e2e[0]} tests, about {minutes(e2e_s)}), "
        f"all {len(sel.tests.js)} JavaScript test files (about 20 s), "
        f"ruff, {'mypy, ' if with_types else ''}translations, links, quarantine."
    )
    if choice.everything:
        out.append(
            "A central file changed or a file has no connection: the quick run cannot narrow this change, "
            "it is the full run. Use --full for the same without this explanation."
        )
    out.append("Why:")
    for path, why, py, e2e in choice.reasons:
        out.append(f"  {path}: {why} -> {py} Python, {e2e} browser test files")
    for line in choice.ignored:
        out.append(f"  {line}")
    for line in choice.notes:
        out.append(f"  note: {line}")
    return "\n".join(out)


def footer(choice: Choice, sel: Selector, with_types: bool) -> str:
    skipped_py = len(sel.all_python) - len(choice.python)
    skipped_e2e = len(sel.all_e2e) - len(choice.e2e)
    lines = [
        "Quick run: it does not replace the full run.",
        f"Not checked: {skipped_py} Python test files and {skipped_e2e} browser test files that the choice left out;",
        "  the coverage figure (the 95 % bar); the code that runs in child processes (script host, the server of the browser tests);",
        "  the browser tests for a change on the server side (only pages and web files choose browser tests);",
        "  tests that are skipped here (sandbox images, Postgres) and the jobs of the CI (docker, smoke).",
    ]
    if not with_types:
        lines.append("  mypy (--no-types).")
    lines.append(
        "Before a pull request, and after a change of a central file: tools/test_audit.sh --ci --shard I/N or the CI."
    )
    return "\n".join(lines)


# ── running ──────────────────────────────────────────────────────────────────


def prefix(cores: str | None) -> list[str]:
    return ["taskset", "-c", cores] if cores and shutil.which("taskset") else []


def run(cmd: list[str], title: str) -> int:
    """One step. A step that passes shows its last line, one that fails shows the end of its output (the red tests)."""
    print(f"\n== {title}\n$ {' '.join(cmd)}", flush=True)
    start = time.monotonic()
    done = subprocess.run(
        cmd, cwd=ROOT, check=False, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    lines = done.stdout.rstrip().splitlines()
    took = time.monotonic() - start
    if done.returncode == 0:
        print("   " + (lines[-1] if lines else "(no output)") + f"   [ok, {took:.0f} s]")
    else:
        print("\n".join(lines[-120:]))
        print(f"   [FAILED with exit code {done.returncode}, {took:.0f} s]")
    return done.returncode


def execute(choice: Choice, args: argparse.Namespace, full: bool) -> int:
    pre = prefix(args.cores)
    failed: list[str] = []

    def step(cmd: list[str], title: str) -> None:
        if run(cmd, title) != 0:
            failed.append(title)

    step(["ruff", "check", "."], "ruff check")
    step(["ruff", "format", "--check", "."], "ruff format")
    if not args.no_types:
        step(["mypy", "."], "mypy")
    step([sys.executable, "tools/check_links.py"], "check links")
    step([sys.executable, "tools/check_i18n.py"], "check i18n")
    step([sys.executable, "tools/check_quarantine.py"], "check quarantine")
    step([*pre, "node", "--test", "tests/js/*.test.mjs"], "JavaScript tests")
    jobs = ["-n", str(args.jobs)] if args.jobs and args.jobs > 1 else []
    if full:
        step(
            [*pre, sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", *jobs],
            "Python tests (all)",
        )
        step(
            [
                *pre,
                sys.executable,
                "-m",
                "pytest",
                "-m",
                "e2e",
                "-p",
                "no:cacheprovider",
                "-q",
                *jobs,
            ],
            "browser tests (all)",
        )
    else:
        if choice.python:
            step(
                [
                    *pre,
                    sys.executable,
                    "-m",
                    "pytest",
                    "-p",
                    "no:cacheprovider",
                    "-q",
                    *jobs,
                    *sorted(choice.python),
                ],
                f"Python tests ({len(choice.python)} files)",
            )
        if choice.e2e and args.no_browser:
            print(f"\n== browser tests: {len(choice.e2e)} files chosen, not run (--no-browser)")
        elif choice.e2e:
            step(
                [
                    *pre,
                    sys.executable,
                    "-m",
                    "pytest",
                    "-m",
                    "e2e",
                    "-p",
                    "no:cacheprovider",
                    "-q",
                    *jobs,
                    *sorted(choice.e2e),
                ],
                f"browser tests ({len(choice.e2e)} files)",
            )
    return 1 if failed else 0


# ── evaluation ───────────────────────────────────────────────────────────────


def evaluate(revs: list[str], narrow: bool = False) -> int:
    """For each commit: choose from its source files alone (no test file of the commit), and see whether the test files that
    the commit touched (they exist before it) are in the choice. Prints a row per commit and the sums."""
    cmap = CoverageMap.load()
    sums = {"hit": 0, "want": 0, "hit_e2e": 0, "want_e2e": 0}
    share_py: list[float] = []
    share_time: list[float] = []
    central = 0
    rows = []
    for rev in revs:
        parent = f"{rev}^"
        changes = changes_since(parent, rev)
        touched = {c.path for c in changes if is_test_file(c.path) and c.status in ("M", "R")}
        source_only = [c for c in changes if not c.path.startswith("tests/")]
        if not source_only:
            continue
        sel = Selector(Reader(rev), cmap, base_reader=Reader(parent), narrow=narrow)
        choice = sel.choose(source_only)
        want = touched & set(sel.all_python)
        want_e2e = touched & set(sel.all_e2e)
        hit, hit_e2e = want & choice.python, want_e2e & choice.e2e
        sums["hit"] += len(hit)
        sums["want"] += len(want)
        sums["hit_e2e"] += len(hit_e2e)
        sums["want_e2e"] += len(want_e2e)
        n_py = max(1, len(sel.all_python))
        share_py.append(len(choice.python) / n_py)
        tests_all, seconds_all = cost(set(sel.all_python))
        tests_sel, seconds_sel = cost(choice.python)
        share_time.append(seconds_sel / max(1.0, seconds_all))
        central += choice.everything
        subject = git("log", "-1", "--format=%s", rev).strip()[:52]
        rows.append(
            f"{rev[:8]} src {len(source_only):2} | python {len(choice.python):3}/{len(sel.all_python)} files "
            f"({tests_sel}/{tests_all} tests, {minutes(seconds_sel)}) | touched {len(hit)}/{len(want)} | "
            f"browser {len(choice.e2e):3} touched {len(hit_e2e)}/{len(want_e2e)}"
            f"{' | CENTRAL' if choice.everything else ''} | {subject}"
        )
    print("\n".join(rows))
    ordered = sorted(share_time)
    median = ordered[len(ordered) // 2] if ordered else 0.0
    mean = sum(share_time) / max(1, len(share_time))
    under = sum(1 for x in share_time if x <= 0.25)
    print(
        f"{len(share_time)} commits. Touched Python test files in the choice: {sums['hit']} of {sums['want']}; "
        f"touched browser test files: {sums['hit_e2e']} of {sums['want_e2e']}.\n"
        f"Share of the Python test time chosen (the time of the full suite is 100 %): median {median:.0%}, mean {mean:.0%}; "
        f"{under} commits at 25 % or less; {central} commits with a central file or a file without connection (all tests)."
    )
    return 0


# ── main ─────────────────────────────────────────────────────────────────────


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument(
        "--base", help="the revision to compare with (default: merge base with origin/main)"
    )
    parser.add_argument("--explain", action="store_true", help="only show the choice")
    parser.add_argument("--full", action="store_true", help="the full run: all tests")
    parser.add_argument("--no-types", action="store_true", help="skip mypy")
    parser.add_argument(
        "--narrow",
        action="store_true",
        help="not safe: what half of all test files run (the startup path) chooses only the tests that name it",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="do not run the chosen browser tests (they are named, not run)",
    )
    parser.add_argument("--cores", help="pin the runs to these cores (taskset), for example 2,3")
    parser.add_argument(
        "--jobs", type=int, default=1, help="pytest-xdist workers for the test runs"
    )
    parser.add_argument(
        "--select", choices=("python", "e2e", "js"), help="list the chosen test files"
    )
    parser.add_argument(
        "--footer", action="store_true", help="print what the quick run did not check"
    )
    parser.add_argument(
        "--evaluate", nargs="+", metavar="REV", help="hit rate of the choice on past commits"
    )
    args = parser.parse_args(argv)
    if args.evaluate:
        return evaluate(args.evaluate, args.narrow)
    base = args.base or default_base()
    changes = changes_since(base)
    sel = Selector(Reader(), CoverageMap.load(), base_reader=Reader(base), narrow=args.narrow)
    choice = sel.choose(changes)
    if args.full:
        choice.everything = True
        choice.python, choice.e2e = set(sel.all_python), set(sel.all_e2e)
        choice.reasons.append(
            ("--full", "the full run was asked for", len(choice.python), len(choice.e2e))
        )
    if args.select:
        items = {"python": choice.python, "e2e": choice.e2e, "js": set(sel.tests.js)}[args.select]
        if items:  # nothing at all for an empty choice: a blank line would become "run everything" in the shell
            print("\n".join(sorted(items)))
        return 0
    if args.footer:
        print(footer(choice, sel, not args.no_types))
        return 0
    print(explain(choice, sel, base, changes, not args.no_types))
    if args.explain:
        return 0
    started = time.monotonic()
    code = execute(choice, args, args.full)
    print(f"\n{footer(choice, sel, not args.no_types)}")
    print(
        f"Took {minutes(time.monotonic() - started)}; {'FAILED' if code else 'all sections passed'}."
    )
    return code


if __name__ == "__main__":
    sys.exit(main())
