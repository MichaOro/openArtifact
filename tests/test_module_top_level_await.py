"""No module that another module imports waits at its top level (ADR-056, ADR-190).

Safari 15 to 26 runs the importers of a module with a top-level ``await`` out of order when several scripts import it (WebKit bug
242740, https://bugs.webkit.org/show_bug.cgi?id=242740; Safari 27 follows the specification). Chromium does not show it, and the browser
tests run Chromium only, so the structure is what this test keeps: a module that is imported statically by another module has no
top-level ``await``. The entry modules of a page that end with ``await runSlot(...)`` or ``await loadListParts(...)`` are imported by
nobody, so nothing can run before them; they may wait.

How a top-level ``await`` is found: a small scanner reads the file as code (not inside a comment, a string or the text of a template
literal; the ``${...}`` of a template is code) and keeps a stack of the open braces. A ``{`` opens a function when the character before it
is a ``)`` that does not close an ``if``/``for``/``while``/``switch``/``catch``/``with`` header, or an ``=>``, or a ``class`` header is open
(a method, a function, an arrow, a class body); every other ``{`` (a block of ``if``/``else``/``try``/``catch``/``for``, a bare block, an
object literal) is no function, so an ``await`` in it is a top-level one. An ``await`` outside every function is a top-level one, unless an
arrow ``=>`` without a body in braces came before it in the same statement (``const f = async (x) => await g(x);``); a statement ends at a
``;``, at the end of a function at the top, or at an ``await`` that starts a line (``const f = () => 1`` and then ``await g();`` with no
``;``). A regular expression literal is told from a division by the character before the ``/`` (what it cannot tell: a ``/`` after ``)``
that starts a regular expression, as in ``if (x) /a/.test(y)``; if the scanner loses its place the test fails on unbalanced braces or
quotes instead of passing). What it cannot see: an ``await`` after an arrow in the same statement that belongs to the statement itself
(``fn(() => 1, await x)``); an ``await`` in an arrow's parameter default; a function whose ``{`` follows a word that is no ``class`` (none
exists in JavaScript, but the scanner does not check the grammar). It does not parse: a parser would be exact, and none is a dependency
of the repository. Who imports a module is read from the module graph of the budget tests (``ModuleGraph``,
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

#: A parenthesis after one of these words belongs to a statement whose ``{`` is a block, not a function.
_CONTROL = frozenset({"if", "for", "while", "switch", "catch", "with"})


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
    stack: list[
        str
    ] = []  # one entry per open brace: "fn" (a function or class body), "open" (a block or an object) or "tpl" (a ``${``)
    functions = 0  # the "fn" entries of the stack: an await is a top-level one when there is none
    parens: list[
        bool
    ] = []  # one entry per open parenthesis: it follows if/for/while/switch/catch/with
    closed_control = False  # the parenthesis that closed last was one of those
    arrow = False  # an arrow without a body in braces was seen in this statement outside a function
    in_class = False  # a ``class`` header is open: its ``{`` starts a body
    last = ""  # the last character of code that is no space: what a ``/`` or a ``{`` after it means
    words: list[str] = []  # the last two words of code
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
                stack.append("tpl")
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
        elif _WORD.match(char):
            j = i
            while j < end and _WORD.match(text[j]):
                j += 1
            word = text[i:j]
            if word == "await" and (i == 0 or text[i - 1] != "."):
                if (
                    arrow
                    and not text[text.rfind("\n", 0, i) + 1 : i].strip()
                    and last not in _BEFORE_REGEX
                ):
                    arrow = False  # the first token of a line that cannot go on an expression: the statement before it has ended
                if not functions and not arrow:
                    found += 1
            if word == "class":
                in_class = True
            words = [*words[-1:], word]
            last = text[j - 1]
            i = j
            continue
        elif char == "(":
            parens.append(
                bool(words)
                and (
                    words[-1] in _CONTROL
                    or (words[-1] == "await" and len(words) > 1 and words[-2] == "for")
                )
                and last.isalnum()
            )
        elif char == ")":
            closed_control = parens.pop() if parens else False
        elif char == "{":
            is_function = (
                (last == ")" and not closed_control)
                or (last == ">" and text[:i].rstrip().endswith("=>"))
                or in_class
            )
            in_class = False
            stack.append("fn" if is_function else "open")
            functions += is_function
        elif char == "}":
            assert stack, "unbalanced braces: the scanner lost its place"
            popped = stack.pop()
            if popped == "tpl":
                quote = "`"
            elif popped == "fn":
                functions -= 1
                if not functions:
                    arrow = False  # a function at the top ends the statement
        elif char == ";":
            in_class = False
            if not functions:
                arrow = False
        elif text.startswith("=>", i) and not functions:
            arrow = True
        if not char.isspace():
            last = char
        i += 1
    assert not stack and not quote, "unbalanced braces or quotes: the scanner lost its place"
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
    assert top_level_awaits("if (ok) {\n  await load();\n}\n") == 1  # a block is not a function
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


def test_the_scanner_finds_a_top_level_await_in_a_block_and_after_an_arrow_without_a_semicolon() -> (
    None
):
    """The shapes the old i18n.js had (an await in ``if``/``else if``/``try``), and the ones that follow from them."""
    assert top_level_awaits("try {\n  await x();\n} catch {}\n") == 1
    assert (
        top_level_awaits(
            "try {\n  y();\n} catch (e) {\n  await z();\n} finally {\n  await w();\n}\n"
        )
        == 2
    )
    assert (
        top_level_awaits(
            "if (a) {\n  b();\n} else if (c) {\n  await import('x');\n} else {\n  d();\n}\n"
        )
        == 1
    )
    assert top_level_awaits("for (const a of b) {\n  await a();\n}\n") == 1
    assert (
        top_level_awaits(
            "while (x) {\n  if (y) {\n    try {\n      await z();\n    } catch {}\n  }\n}\n"
        )
        == 1
    )
    assert top_level_awaits("{\n  await bare();\n}\n") == 1
    assert top_level_awaits("switch (a) {\n  case 1:\n    await b();\n}\n") == 1
    assert (
        top_level_awaits("export const f = () => 1\nawait g();\n") == 1
    )  # no semicolon: the line ends the statement
    assert (
        top_level_awaits("const f = async () =>\n  await g();\n") == 0
    )  # the body of the arrow, on the next line
    # inside a function that sits in a block: not top level
    assert top_level_awaits("if (a) {\n  const f = async () => {\n    await g();\n  };\n}\n") == 0
    assert top_level_awaits("if (a) {\n  async function f() {\n    await g();\n  }\n}\n") == 0
    assert top_level_awaits("class A {\n  async m() {\n    await g();\n  }\n}\n") == 0
    assert top_level_awaits("const o = {\n  async m() {\n    await g();\n  },\n};\n") == 0
    assert top_level_awaits("try {\n  f(async () => { await g(); });\n} catch {}\n") == 0


OLD_I18N_SHAPE = """\
async function fetchMessages(src) {
  for (let attempt = 0; attempt < 2; attempt++) {
    const response = await fetch(src);
    if (response.ok) return await response.json();
  }
  return {};
}

if (typeof document !== "undefined" && document.getElementById) {
  const block = document.getElementById("i18n");
  if (block) {
    try {
      const meta = JSON.parse(block.textContent);
      loadI18n({ ...meta, messages: meta.src ? await fetchMessages(meta.src) : (meta.messages ?? {}) });
    } catch {
      /* a broken block leaves the keys as they are */
    }
  }
} else if (typeof process !== "undefined" && process.versions?.node) {
  const { readFileSync } = await import("node:fs");
  loadI18n({ lang: "en", messages: JSON.parse(readFileSync(url, "utf8")) });
}
"""


def test_the_scanner_finds_the_two_awaits_the_old_i18n_js_had_in_blocks() -> None:
    """The i18n.js of the commit before the fix: both awaits sat in blocks, none at depth 0."""
    assert top_level_awaits(OLD_I18N_SHAPE) == 2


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
