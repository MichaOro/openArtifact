"""List where the tests may be redundant (card #443). A list only: nothing is changed, deleted or merged.

Read from the source (AST), nothing is run:

1. the parametrized groups with the most cases (stacked ``parametrize`` decorators multiply; a list that is not
   a literal counts as one case and is marked ``?``),
2. suspected duplicates: test functions with the same body (the statements after the docstring, at least
   ``--min-statements`` of them); the same long assertion (an ``assert`` or a ``raises(..., match=...)`` with the same
   text) in test functions of two files; a ``parametrize`` list with a repeated entry,
3. tests without an assertion of their own (no ``assert``, ``pytest.raises``/``warns``/``fail``, and no call of a function
   named ``assert*``/``expect*``/``check*``/``verify*``): such a test may rely on a helper that asserts, so read it first.

The owner decides from the list. A suspect is no proof: two tests with one body may check two different fixtures.
The report goes to the standard output only.

    python tools/test_redundancy.py [--top N] [--min-statements N] [--tests DIR]
"""

from __future__ import annotations

import argparse
import ast
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECK_PREFIXES = ("assert", "expect", "check", "verify")
CHECK_NAMES = {"raises", "warns", "fail", "deprecated_call", "skip", "xfail"}
MIN_ASSERTION_LENGTH = 60  # a short assertion ("assert x") is too common to compare


@dataclass(frozen=True)
class Function:
    path: str
    name: str
    node: ast.FunctionDef | ast.AsyncFunctionDef
    env: dict[str, ast.expr]  # the module-level names that are given a value once

    @property
    def label(self) -> str:
        return f"{self.path}::{self.name}"


def functions(base: Path, tests: Path) -> list[Function]:
    """Every ``test_*`` function (also in a ``Test*`` class) of the files ``test_*.py`` below ``tests``."""
    found: list[Function] = []
    for file in sorted(tests.rglob("test_*.py")):
        try:
            tree = ast.parse(file.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        rel = file.relative_to(base).as_posix()
        env = {
            n.targets[0].id: n.value
            for n in tree.body
            if isinstance(n, ast.Assign)
            and len(n.targets) == 1
            and isinstance(n.targets[0], ast.Name)
        }
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith(
                "test_"
            ):
                found.append(Function(rel, node.name, node, env))
    return found


def parametrize_lists(fn: Function) -> list[ast.expr | None]:
    """The list of cases of each ``parametrize`` decorator (None when it is not given as an argument)."""
    lists: list[ast.expr | None] = []
    for deco in fn.node.decorator_list:
        if (
            isinstance(deco, ast.Call)
            and isinstance(deco.func, ast.Attribute)
            and deco.func.attr == "parametrize"
        ):
            lists.append(deco.args[1] if len(deco.args) > 1 else None)
    return lists


def case_count(fn: Function) -> tuple[int, bool]:
    """(number of cases, exact): the product of the literal lists; a list that is not a literal counts one."""
    total, exact = 1, True
    for cases in parametrize_lists(fn):
        if isinstance(cases, ast.Name):
            cases = fn.env.get(cases.id, cases)  # a list named at the top of the file
        if isinstance(cases, ast.List | ast.Tuple | ast.Set):
            total *= max(len(cases.elts), 1)
        else:
            exact = False
    return total, exact


def biggest_groups(fns: list[Function], top: int) -> list[tuple[Function, int, bool]]:
    rows = [(fn, *case_count(fn)) for fn in fns if parametrize_lists(fn)]
    return sorted(rows, key=lambda r: (-r[1], r[0].label))[:top]


def _body(fn: Function) -> list[ast.stmt]:
    body = list(fn.node.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]  # the docstring
    return body


def identical_bodies(fns: list[Function], minimum: int) -> list[list[Function]]:
    groups: dict[str, list[Function]] = defaultdict(list)
    for fn in fns:
        body = _body(fn)
        if len(body) >= minimum:
            key = "\n".join(ast.dump(s, annotate_fields=False) for s in body)
            groups[key + "|" + ast.dump(fn.node.args, annotate_fields=False)].append(fn)
    return [g for g in groups.values() if len(g) > 1]


def _assertion_texts(fn: Function) -> set[str]:
    texts: set[str] = set()
    for node in ast.walk(fn.node):
        if isinstance(node, ast.Assert):
            texts.add("assert " + ast.unparse(node.test))
        elif isinstance(node, ast.Call) and ast.unparse(node.func).endswith(".raises"):
            first = ast.unparse(node.args[0]) if node.args else ""
            for kw in node.keywords:
                if kw.arg == "match":
                    texts.add(f"raises({first}, match={ast.unparse(kw.value)})")
    return {t for t in texts if len(t) >= MIN_ASSERTION_LENGTH}


def same_assertion_in_two_files(fns: list[Function]) -> list[tuple[str, list[Function]]]:
    seen: dict[str, dict[str, Function]] = defaultdict(dict)
    for fn in fns:
        for text in _assertion_texts(fn):
            seen[text].setdefault(fn.path, fn)
    return sorted(
        ((text, list(by_file.values())) for text, by_file in seen.items() if len(by_file) > 1),
        key=lambda row: row[0],
    )


def repeated_entries(fns: list[Function]) -> list[tuple[Function, str]]:
    found: list[tuple[Function, str]] = []
    for fn in fns:
        for cases in parametrize_lists(fn):
            if isinstance(cases, ast.List | ast.Tuple):
                dumps = [ast.dump(e) for e in cases.elts]
                again = [e for e, d in zip(cases.elts, dumps, strict=True) if dumps.count(d) > 1]
                if again:
                    found.append((fn, ast.unparse(again[0])))
    return found


def has_assertion(fn: Function) -> bool:
    for node in ast.walk(fn.node):
        if isinstance(node, ast.Assert):
            return True
        if isinstance(node, ast.Call):
            last = ast.unparse(node.func).rsplit(".", 1)[-1].lower()
            if last in CHECK_NAMES or last.startswith(CHECK_PREFIXES):
                return True
    return False


def report(base: Path, tests: Path, top: int, minimum: int) -> str:
    fns = functions(base, tests)
    out = [f"{len(fns)} test functions in {len({f.path for f in fns})} files", ""]
    out.append(f"## Parametrized groups with the most cases (top {top})")
    for fn, count, exact in biggest_groups(fns, top):
        out.append(f"{count:6d}{'' if exact else '?'}  {fn.label}")
    unknown = [fn for fn in fns if not case_count(fn)[1] and parametrize_lists(fn)]
    out.append(
        f"(a ? marks a list that is not a literal: the number counts its literal lists only; {len(unknown)} functions have one)"
    )
    out += ["", f"## Suspected duplicates: the same body ({minimum} statements or more)"]
    same = identical_bodies(fns, minimum)
    for group in same:
        out += [f"  {f.label}" for f in group] + [""]
    if not same:
        out.append("none")
    out += ["", "## Suspected duplicates: the same assertion in test functions of two files"]
    asserted = same_assertion_in_two_files(fns)
    asserted.sort(key=lambda row: (-len(row[1]), row[0]))
    out.append(
        f"({len(asserted)} assertions, the {min(top, len(asserted))} found in most files; the rest is noise to read, not to act on)"
    )
    for text, group in asserted[:top]:
        out.append(f"  {text}")
        out += [f"      {f.label}" for f in group]
    out += ["", "## Suspected duplicates: a parametrize list with a repeated entry"]
    out += [f"  {fn.label}: {entry}" for fn, entry in repeated_entries(fns)] or ["none"]
    out += ["", "## Tests without an assertion of their own (read them before you judge)"]
    out += [f"  {fn.label}" for fn in fns if not has_assertion(fn)] or ["none"]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="List where the tests may be redundant (a list only)."
    )
    parser.add_argument(
        "--top",
        type=int,
        default=25,
        help="how many parametrized groups and shared assertions to list (25)",
    )
    parser.add_argument(
        "--min-statements",
        type=int,
        default=3,
        help="the shortest body that counts as a duplicate (3)",
    )
    parser.add_argument(
        "--tests", type=Path, default=ROOT / "tests", help="the directory of the tests"
    )
    args = parser.parse_args(argv)
    tests = args.tests.resolve()
    base = ROOT if tests.is_relative_to(ROOT) else tests.parent
    sys.stdout.write(report(base, tests, args.top, args.min_statements) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
