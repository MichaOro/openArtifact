"""No module that another module imports waits at its top level (ADR-056, ADR-190).

Safari 15 to 26 runs the importers of a module with a top-level ``await`` out of order when several scripts import it (WebKit bug
242740, https://bugs.webkit.org/show_bug.cgi?id=242740; Safari 27 follows the specification). Chromium does not show it, and the browser
tests run Chromium only, so the structure is what this test keeps: a module that is imported statically by another module has no
top-level ``await``. The entry modules of a page that end with ``await runSlot(...)`` or ``await loadListParts(...)`` are imported by
nobody, so nothing can run before them; they may wait.

How a top-level ``await`` is found: a small scanner reads the file as code (not inside a comment, a string or the text of a template
literal; the ``${...}`` of a template is code) and counts braces; an ``await`` token at brace depth 0 is a top-level one, unless an
arrow ``=>`` came before it in the same statement at depth 0 (``const f = async (x) => await g(x);``). A regular expression literal is told from a division by the character before the ``/`` (what it cannot tell: a ``/`` after ``)`` that
starts a regular expression, as in ``if (x) /a/.test(y)``; if the scanner loses its place the test fails on unbalanced braces or quotes
instead of passing). What it cannot see: an ``await`` after an arrow in the same statement that belongs to the statement itself
(``fn(() => 1, await x)``). Who imports a module is read from the module graph of the budget tests (``ModuleGraph``,
``openartifact/web/static.py``): a module is imported when it is in the static graph of another module."""

from __future__ import annotations

import re
from pathlib import Path

from openartifact.web.static import ModuleGraph, StaticUrls

STATIC = Path(__file__).resolve().parents[1] / "openartifact" / "static"
JS = STATIC / "js"
_WORD = re.compile(r"[A-Za-z0-9_$]")

#: The modules that wait at their top level, and whether another module imports them. Only a module nobody imports may be in it
#: with ``False``; the pages' entries end with a slot that is awaited (``runSlot``) or a list that is loaded (``loadListParts``).
ENTRIES_THAT_WAIT = {
    "js/agents/editor-page.js",
    "js/agents/list-page.js",
    "js/agents/providers-page.js",
    "js/editor/list.js",
    "js/execution/flow-page.js",
    "js/executions/page.js",
    "js/guards/library-page.js",
    "js/settings/personal-page.js",
}


#: A ``/`` after one of these starts a regular expression, not a division.
_BEFORE_REGEX = "(,=:[!&|?{};+-*%<>~^"


def _end_of_regex(text: str, i: int) -> int:
    """The index after the regular expression literal whose body starts at ``i`` (``]`` closes a class, where ``/`` does not end it)."""
    in_class = False
    while i < len(text) and text[i] != "\n":
        if text[i] == "\\":
            i += 1
        elif text[i] == "[":
            in_class = True
        elif text[i] == "]":
            in_class = False
        elif text[i] == "/" and not in_class:
            i += 1
            while i < len(text) and text[i].isalpha():
                i += 1  # the flags
            return i
        i += 1
    return i


def top_level_awaits(text: str) -> int:
    """The number of ``await`` tokens of ``text`` (a module) that are not inside a function; see the module's text for what it misses."""
    found = 0
    depth = 0  # braces of blocks, objects and functions
    templates: list[
        int
    ] = []  # one entry per open ``${``: the depth of its braces, counted on from the template's
    arrow = False  # an arrow was seen in this statement at depth 0
    last = ""  # the last character of code that is no space: what a ``/`` after it means
    quote = ""
    i, end = 0, len(text)
    while i < end:
        char = text[i]
        if quote:
            if char == "\\":
                i += 2
                continue
            if char == quote or (quote != "`" and char == "\n"):
                quote = ""
            elif quote == "`" and text.startswith("${", i):
                templates.append(0)
                quote = ""
                i += 1
            i += 1
            continue
        if char in "\"'`":
            quote = char
        elif (
            char == "/"
            and not text.startswith(("//", "/*"), i)
            and (not last or last in _BEFORE_REGEX or text[:i].rstrip().endswith("return"))
        ):
            i = _end_of_regex(
                text, i + 1
            )  # a regular expression literal may hold a quote, a backtick or a brace
            last = ")"
            continue
        elif text.startswith("//", i):
            newline = text.find("\n", i)
            i = end if newline < 0 else newline
            continue
        elif text.startswith("/*", i):
            close = text.find("*/", i + 2)
            i = end if close < 0 else close + 2
            continue
        elif char == "{":
            if templates:
                templates[-1] += 1
            else:
                depth += 1
        elif char == "}":
            if templates and templates[-1] == 0:
                templates.pop()
                quote = "`"
            elif templates:
                templates[-1] -= 1
            else:
                depth -= 1
                assert depth >= 0, "unbalanced braces: the scanner lost its place"
                if depth == 0:
                    arrow = False  # a block at depth 0 ends the statement
        elif char == ";" and depth == 0:
            arrow = False
        elif text.startswith("=>", i) and depth == 0:
            arrow = True
        elif char == "a" and text.startswith("await", i):
            before = text[i - 1] if i else " "
            after = text[i + 5] if i + 5 < end else " "
            if (
                depth == 0
                and not (templates and templates[-1])
                and not arrow
                and not _WORD.match(before)
                and before != "."
                and not _WORD.match(after)
            ):
                found += 1
            i += 5
            last = "a"
            continue
        if not char.isspace():
            last = char
        i += 1
    assert depth == 0 and not templates and not quote, (
        "unbalanced braces or quotes: the scanner lost its place"
    )
    return found


def graph() -> ModuleGraph:
    return ModuleGraph([STATIC], StaticUrls("v000000000000"))


def modules() -> list[str]:
    return sorted(path.relative_to(STATIC).as_posix() for path in JS.rglob("*.js"))


def waiting_modules() -> dict[str, bool]:
    """Every module with a top-level ``await`` of ``openartifact/static/js`` and whether another module imports it."""
    found = {
        path: top_level_awaits((STATIC / path).read_text(encoding="utf-8")) for path in modules()
    }
    waiting = [path for path, count in found.items() if count]
    known = graph()
    importers = {
        path: [other for other in modules() if other != path and path in known.paths(other)]
        for path in waiting
    }
    return {path: bool(by) for path, by in importers.items()}


def test_the_scanner_tells_a_top_level_await_from_one_inside_a_function() -> None:
    assert top_level_awaits("const a = await load();\n") == 1
    assert top_level_awaits("await runSlot(X, {});\n") == 1
    assert top_level_awaits("for await (const x of xs) { y(x); }\n") == 1
    assert (
        top_level_awaits("if (ok) {\n  await load();\n}\n") == 0
    )  # in a block: a function or not, the scan is by braces
    assert top_level_awaits("export async function f() { return await g(); }\n") == 0
    assert (
        top_level_awaits("const f = async (x) => await g(x);\nconst h = () => { await i(); };\n")
        == 0
    )
    assert (
        top_level_awaits("const f = async (x) => await g(x);\nawait done();\n") == 1
    )  # the next statement is a new one
    assert (
        top_level_awaits("const a = `x ${await y()} z`;\n") == 1
    )  # the ${...} of a template is code
    assert (
        top_level_awaits(
            'const a = "await x"; // await y\n/* await z */\nobj.await = 1;\nconst awaiting = 1;\n'
        )
        == 0
    )


def test_a_module_with_a_top_level_await_is_one_nobody_imports() -> None:
    """The names are the proof: each module that waits at its top level, and whether another module imports it."""
    waiting = waiting_modules()
    assert {path: imported for path, imported in waiting.items() if imported} == {}, (
        "imported by another module, so it must not wait at its top level (Safari up to 26 runs its importers out of order): "
        f"{sorted(path for path, imported in waiting.items() if imported)}"
    )
    assert set(waiting) == ENTRIES_THAT_WAIT, (
        "a page entry that ends with an awaited slot or list is the only kind of module that may wait; "
        f"found {sorted(waiting)}"
    )


def test_i18n_js_and_the_modules_that_import_it_do_not_wait() -> None:
    """The module the other ~200 import, named: it has no top-level await, and the graph says it is imported."""
    text = (JS / "i18n.js").read_text(encoding="utf-8")
    assert top_level_awaits(text) == 0
    known = graph()
    importers = [m for m in modules() if m != "js/i18n.js" and "js/i18n.js" in known.paths(m)]
    assert len(importers) > 100, "the module graph no longer shows the many importers of i18n.js"
