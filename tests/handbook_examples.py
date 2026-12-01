"""Tested examples of the handbook (epic #240): every example in a page of ``docs/handbook/`` is run and its stated output is the real one.

A page marks what a test is to run with the **info string** of a fenced block: the language, then ``key=value`` words (quote a value that holds
a space). The name ties the blocks of one example together; the blocks may stand anywhere in the page, in any order.

======================================================  ==========================================================================
Block                                                   Meaning
======================================================  ==========================================================================
```python example=NAME```                               The script of a Code node. Run through the real script host and the
                                                        application's own checks of a result. Add ``app`` (``example=NAME app``)
                                                        to keep it out of :func:`run_page`: a test builds it into a pipeline.
```json context=NAME```                                 Added to the run context the script sees (``vars``, ``card``, ``nodes``;
                                                        each key you give replaces the default).
```text input=NAME path=in.txt```                       An input file of the node: the script opens it as ``in/in.txt``.
```text expected=NAME```                                The output of the node (what ``${(Code).output}`` gives). Trailing
                                                        whitespace is ignored.
```json expected-data=NAME```                           The ``data`` of the node, the list of its files left out.
```text expected-file=NAME path=hello.txt```            A file the script returns, with its content. When one is given the
                                                        files returned must be exactly those given.
```text expected-error=NAME```                          The script must fail, and this is the reason the step shows.
```text expected=NAME step=Node```                     Also ``expected-data`` and ``expected-error``, and ``comments``, ``files``,
                                                        ``check`` or ``note`` (of the run) instead of ``step=``: the block is about a whole pipeline, not
                                                        about the script. It is kept in :attr:`Example.observed` for a test that
                                                        builds the pipeline, and :func:`check_example` ignores it.
```text setting=NAME.key```                             A setting of the node in a pipeline example (a test that builds the node
                                                        reads it with :meth:`Example.settings`). ``key`` may hold dots: the page
                                                        of a pipeline with several nodes writes ``setting=NAME.Node.key``.
```text example=NAME```                                 A pipeline example that has no script of its own (a block of any language
                                                        but python, often the drawing of the pipeline): the name that its
                                                        ``expected``, ``setting`` and other blocks tie to. It is always ``app``:
                                                        a test builds the pipeline, :func:`run_page` leaves it alone.
======================================================  ==========================================================================

On an ``expected``, ``expected-data`` or ``expected-error`` block, ``match=regex`` makes the body a regular expression that must match the
whole text (for a value that changes at every run, a timestamp); for ``expected-data`` the text is the data as JSON with sorted keys.

:func:`check_page` checks the front matter of a page against the contract of the handbook (epic #240) and is independent of the handbook loader.
:func:`run_page` runs every example of a page that is not marked ``app``; :func:`run_example` runs one and returns what the node would have
made, for a test that wants to look at more. Nothing here needs a running application or container: the host of the script is the real one
(``runtime/script_host.py``) in a child process, without the container's boundary.
"""

from __future__ import annotations

import asyncio
import json
import re
import shlex
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from openartifact.engine.results import NodeResult
from openartifact.engine.script_runner import execute_script
from openartifact.runtime.base import Job
from openartifact.runtime.policy import OperatorLimits, policy_for
from tests.script_support import HostRuntime

OUTPUT_LIMIT = 64 * 1024
REQUIRED_KEYS = ("id", "title", "summary", "order", "since")
OPTIONAL_KEYS = ("until", "tags", "handbook_version")
#: A block of ``expected``, ``expected-data`` or ``expected-error`` with one of these words in its info string is about a whole pipeline (the step of
#: a node, the comments of the card, the files of the Workbench, the findings of the check before publishing, the note of the run), not about the script: it is kept in
#: :attr:`Example.observed` for a test that builds the pipeline, and :func:`check_example` leaves it alone.
PIPELINE_ATTRS = ("step", "comments", "files", "check", "note")
_FENCE = re.compile(r"^(?P<indent> {0,3})(?P<fence>`{3,}|~{3,})(?P<info>.*)$")
_ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_VERSION = re.compile(r"^\d+(\.\d+){1,3}([-+.][0-9A-Za-z.]+)?$")


class HandbookError(AssertionError):
    """A page or an example breaks the rules; the message names the page, the example and the difference."""


@dataclass(frozen=True)
class Block:
    """One fenced block: its language, the ``key=value`` words of the info string (a bare word has the value ``""``), its text and its line."""

    language: str
    attrs: dict[str, str]
    text: str
    line: int


@dataclass
class Example:
    """The blocks of one name. ``code`` is the script; the rest is what a run is given and what it is expected to make."""

    name: str
    path: Path
    code: str
    line: int
    app: bool = False
    context: dict[str, Any] = field(default_factory=dict)
    inputs: list[tuple[str, str]] = field(default_factory=list)
    output: Block | None = None
    data: Block | None = None
    files: list[tuple[str, str]] = field(default_factory=list)
    error: Block | None = None
    _settings: dict[str, str] = field(default_factory=dict)
    #: The blocks that look at a whole pipeline (see :data:`PIPELINE_ATTRS`): ``(kind, block)``, in the order of the page. A test of the pipeline reads them.
    observed: list[tuple[str, Block]] = field(default_factory=list)

    def settings(self) -> dict[str, str]:
        """The ``setting=NAME.key`` blocks of the example, by key."""
        return dict(self._settings)


# ── reading a page ───────────────────────────────────────────────────


def split_front_matter(text: str) -> tuple[dict[str, Any], str]:
    """The front matter (YAML between two ``---`` lines at the start) and the rest. :class:`HandbookError` when there is none or it is no mapping."""
    lines = text.split("\n")
    if lines[0].strip() != "---":
        raise HandbookError("the page does not start with a front matter (---)")
    for end in range(1, len(lines)):
        if lines[end].strip() == "---":
            try:
                meta = yaml.safe_load("\n".join(lines[1:end]))
            except yaml.YAMLError as error:
                raise HandbookError(f"the front matter is not valid YAML: {error}") from None
            if not isinstance(meta, dict):
                raise HandbookError("the front matter is not a mapping")
            return meta, "\n".join(lines[end + 1 :])
    raise HandbookError("the front matter is not closed (---)")


def check_page(path: Path) -> dict[str, Any]:
    """Check the front matter of the page at ``path`` against the contract of the handbook; returns it. Required: ``id`` (kebab-case, the file's
    name without ``.md``), ``title``, ``summary`` (one non-empty line), ``order`` (an integer), ``since`` (a version). Optional: ``until``
    (a version), ``tags`` (a list of text); ``handbook_version`` is for ``index.md`` only. Anything else is refused. :class:`HandbookError`
    names the first thing wrong."""
    name = path.name
    try:
        meta, body = split_front_matter(path.read_text(encoding="utf-8"))
    except HandbookError as error:
        raise HandbookError(f"{name}: {error}") from None
    for key in REQUIRED_KEYS:
        if key not in meta:
            raise HandbookError(f"{name}: the front matter has no '{key}'")
    unknown = sorted(set(meta) - set(REQUIRED_KEYS) - set(OPTIONAL_KEYS))
    if unknown:
        raise HandbookError(f"{name}: the front matter has the unknown key '{unknown[0]}'")
    if "handbook_version" in meta and name != "index.md":
        raise HandbookError(f"{name}: only index.md has handbook_version")
    page_id = meta["id"]
    if not isinstance(page_id, str) or not _ID.match(page_id):
        raise HandbookError(f"{name}: id {page_id!r} is not kebab-case text")
    if page_id != path.stem:
        raise HandbookError(f"{name}: id '{page_id}' is not the file name without .md")
    for key in ("title", "summary"):
        if not isinstance(meta[key], str) or not meta[key].strip():
            raise HandbookError(f"{name}: {key} is empty or not text")
    if "\n" in meta["summary"].strip():
        raise HandbookError(f"{name}: the summary is one sentence on one line")
    if isinstance(meta["order"], bool) or not isinstance(meta["order"], int):
        raise HandbookError(f"{name}: order {meta['order']!r} is not an integer")
    for key in ("since", "until"):
        if key in meta and not (isinstance(meta[key], str) and _VERSION.match(meta[key])):
            raise HandbookError(f"{name}: {key} {meta[key]!r} is not a version of the application")
    tags = meta.get("tags", [])
    if not isinstance(tags, list) or not all(isinstance(tag, str) and tag for tag in tags):
        raise HandbookError(f"{name}: tags is not a list of text")
    if not body.strip():
        raise HandbookError(f"{name}: the page has no text after the front matter")
    return meta


def parse_blocks(text: str) -> list[Block]:
    """Every fenced block of the markdown ``text`` (the fence is three or more backticks or tildes; it closes with the same kind, as long or longer)."""
    blocks: list[Block] = []
    lines = text.split("\n")
    index = 0
    while index < len(lines):
        opening = _FENCE.match(lines[index])
        if not opening:
            index += 1
            continue
        fence, info = opening["fence"], opening["info"].strip()
        start = index + 1
        index += 1
        body: list[str] = []
        while index < len(lines):
            closing = _FENCE.match(lines[index])
            if (
                closing
                and not closing["info"].strip()
                and closing["fence"][0] == fence[0]
                and len(closing["fence"]) >= len(fence)
            ):
                break
            body.append(lines[index])
            index += 1
        index += 1
        words = shlex.split(info) if info else []
        attrs: dict[str, str] = {}
        for word in words[1:]:
            key, _, value = word.partition("=")
            attrs[key] = value
        blocks.append(Block(words[0] if words else "", attrs, "\n".join(body), start))
    return blocks


def examples(path: Path) -> dict[str, Example]:
    """The examples of the page at ``path`` by name. A name used by a block that has no ``example=NAME`` block (a ``python`` block, or a block of another
    language for a pipeline example), or by two, is an error."""
    blocks = parse_blocks(split_front_matter(path.read_text(encoding="utf-8"))[1])
    found: dict[str, Example] = {}
    for block in blocks:
        if "example" in block.attrs:
            name = block.attrs["example"]
            if name in found:
                raise HandbookError(f"{path.name}: two blocks for the example '{name}'")
            found[name] = Example(
                name,
                path,
                block.text,
                block.line,
                app="app" in block.attrs or block.language != "python",
            )
    for block in blocks:
        for kind in (
            "context",
            "input",
            "expected",
            "expected-data",
            "expected-file",
            "expected-error",
        ):
            if kind not in block.attrs:
                continue
            name = block.attrs[kind]
            if name not in found:
                raise HandbookError(
                    f"{path.name} line {block.line}: '{kind}={name}' has no example={name} block"
                )
            if kind.startswith("expected") and any(word in block.attrs for word in PIPELINE_ATTRS):
                found[name].observed.append((kind, block))
            else:
                _attach(found[name], kind, block)
        if "setting" in block.attrs:
            name, _, key = block.attrs["setting"].partition(".")
            if name not in found or not key:
                raise HandbookError(
                    f"{path.name} line {block.line}: setting={block.attrs['setting']} is not NAME.key of an example"
                )
            found[name]._settings[key] = block.text
    return found


def _attach(example: Example, kind: str, block: Block) -> None:
    where = f"{example.path.name} line {block.line}"
    if kind == "context":
        try:
            value = json.loads(block.text)
        except ValueError as error:
            raise HandbookError(f"{where}: the context is not JSON ({error})") from None
        if not isinstance(value, dict):
            raise HandbookError(f"{where}: the context is not a JSON object")
        example.context.update(value)
    elif kind in ("input", "expected-file"):
        if "path" not in block.attrs:
            raise HandbookError(f"{where}: a {kind} block needs path=...")
        target = example.inputs if kind == "input" else example.files
        target.append((block.attrs["path"], block.text))
    else:
        attribute = {"expected": "output", "expected-data": "data", "expected-error": "error"}[kind]
        if getattr(example, attribute) is not None:
            raise HandbookError(f"{where}: a second {kind} block for '{example.name}'")
        setattr(example, attribute, block)


# ── running an example ───────────────────────────────────────────────

_DEFAULT_CONTEXT: dict[str, Any] = {
    "vars": {},
    "card": {
        "id": "00000000-0000-4000-8000-000000000000",
        "number": 1,
        "title": "Item",
        "body": "",
    },
    "nodes": {},
}


def run_example(example: Example) -> NodeResult:
    """Run the script of ``example`` the way a Code node does (the real host, the application's checks of the result and of the output limit)
    and return the node's result: ``outcome`` ``pass`` or ``fail``, ``output``, ``data``, ``files``, ``reason``."""
    context = {**_DEFAULT_CONTEXT, **example.context}
    policy = policy_for("script", {}, OperatorLimits())
    with tempfile.TemporaryDirectory(prefix="handbook-example-") as base:
        job = Job(
            policy,
            example.code,
            json.dumps(context),
            {},
            "handbook",
            input_files=tuple(example.inputs),
        )
        return asyncio.run(execute_script(job, HostRuntime(Path(base)), OUTPUT_LIMIT))


def _same(actual: str, expected: Block, what: str, example: Example) -> None:
    got = actual.rstrip()
    if "match" in expected.attrs:
        if not re.fullmatch(expected.text.strip(), got):
            raise HandbookError(
                f"{example.path.name} '{example.name}': the {what} is not matched by /{expected.text.strip()}/:\n{got}"
            )
    elif got != expected.text.rstrip():
        raise HandbookError(
            f"{example.path.name} '{example.name}': the {what} is not the one in the page.\n--- page\n{expected.text.rstrip()}\n--- real\n{got}"
        )


def check_example(example: Example, result: NodeResult | None = None) -> NodeResult:
    """Run ``example`` (or take its ``result``) and compare it with the expected blocks of the page; :class:`HandbookError` shows the difference.
    An example with no expected block at all is an error: it would prove nothing."""
    if not (example.output or example.data or example.files or example.error):
        raise HandbookError(f"{example.path.name} '{example.name}' states no expected output")
    result = result or run_example(example)
    if example.error is not None:
        if result.outcome != "fail":
            raise HandbookError(f"{example.path.name} '{example.name}' was to fail and passed")
        _same(result.reason or "", example.error, "reason", example)
        return result
    if result.outcome != "pass":
        raise HandbookError(
            f"{example.path.name} '{example.name}' failed: {result.reason}\n{result.output}"
        )
    if example.output is not None:
        _same(result.output, example.output, "output", example)
    if example.data is not None:
        data = {key: value for key, value in (result.data or {}).items() if key != "files"}
        if "match" in example.data.attrs:
            text = json.dumps(data, sort_keys=True, ensure_ascii=False)
        else:
            try:
                expected = json.loads(example.data.text)
            except ValueError as error:
                raise HandbookError(
                    f"{example.path.name} '{example.name}': expected-data is not JSON ({error})"
                ) from None
            if data != expected:
                raise HandbookError(
                    f"{example.path.name} '{example.name}': the data is {data!r}, the page says {expected!r}"
                )
            text = ""
        if text:
            _same(text, example.data, "data", example)
    if example.files:
        made = {item.path: item.content for item in result.files}
        wanted = dict(example.files)
        if set(made) != set(wanted):
            raise HandbookError(
                f"{example.path.name} '{example.name}': the files are {sorted(made)}, the page says {sorted(wanted)}"
            )
        for name, content in wanted.items():
            if made[name].rstrip() != content.rstrip():
                raise HandbookError(
                    f"{example.path.name} '{example.name}': the file '{name}' holds {made[name]!r}, the page says {content!r}"
                )
    return result


def run_page(path: Path) -> list[str]:
    """Check every example of the page that is not marked ``app``; returns their names. A page with no example at all is an error."""
    found = examples(path)
    if not found:
        raise HandbookError(f"{path.name} has no example")
    done = []
    for name, example in found.items():
        if not example.app:
            check_example(example)
            done.append(name)
    return done
