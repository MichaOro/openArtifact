"""The rules for the path of a file a node returns or opens (ADR-118, ADR-119): one place, so that the application, the runner and the
checks of an input file all say the same. Standard library only: the runner and the container's entry run without the application.

A path is relative, of plain segments (letters and digits of any language, ``.``, ``_``, ``-`` and space), at most :data:`MAX_PATH_CHARS`
characters and :data:`MAX_PATH_DEPTH` levels deep; never absolute, never ``..``, no backslash, no drive letter, no segment that starts with
a space or ends with a space or a dot, and no text that is not in normalised Unicode.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Any

MAX_PATH_CHARS = 200
MAX_SEGMENT_CHARS = 100
MAX_PATH_DEPTH = 8
#: What of a segment's characters is allowed besides letters and digits (of any language: Prüfbericht.md is a good name).
PATH_PUNCTUATION = frozenset("._- ")


#: The folder of the working directory a Code node's input files are placed in (ADR-119); a script opens ``in/NAME``.
INPUT_FOLDER = "in"
#: The most input files one Code node gets and the most bytes of their text together (the request to the runner is bounded to 4 MiB).
MAX_INPUT_FILES = 50
MAX_INPUT_BYTES = 2 * 1024 * 1024


class FilePathError(ValueError):
    """The path breaks a rule; the message says which and is for the person."""


#: What is added to the reason when a name looks like a whole item of a list (an object with a ``path``) instead of its path (card #249).
OBJECT_HINT = "Did you mean ${loop.item.path}?"


def check_path(path: Any) -> str:
    """The path of a file as it was given, or :class:`FilePathError`: relative, plain segments, no ``..``, limited in length. A name that looks like
    a JSON object with a ``"path"`` (``${loop.item}`` instead of ``${loop.item.path}``) gets the hint :data:`OBJECT_HINT` with the reason."""
    try:
        return _check_path(path)
    except FilePathError as error:
        if isinstance(path, str) and path.lstrip().startswith("{") and '"path"' in path:
            raise FilePathError(f"{error}. {OBJECT_HINT}") from None
        raise


def _check_path(path: Any) -> str:
    if not isinstance(path, str) or not path:
        raise FilePathError("A file needs a path that is text")
    if len(path) > MAX_PATH_CHARS:
        raise FilePathError(f"The path '{path[:40]}...' is longer than {MAX_PATH_CHARS} characters")
    shown = path[:80]
    if path.startswith("/") or path.startswith("\\") or (len(path) > 1 and path[1] == ":"):
        raise FilePathError(
            f"The path '{shown}' is absolute: a file's path is relative to the work folder"
        )
    if "\\" in path:
        raise FilePathError(f"The path '{shown}' holds a backslash: use / between folders")
    segments = path.split("/")
    if len(segments) > MAX_PATH_DEPTH:
        raise FilePathError(f"The path '{shown}' is nested deeper than {MAX_PATH_DEPTH} folders")
    for segment in segments:
        if segment in ("", ".", ".."):
            raise FilePathError(
                f"The path '{shown}' has an empty, '.' or '..' part: only plain names are allowed"
            )
        if len(segment) > MAX_SEGMENT_CHARS:
            raise FilePathError(
                f"A part of the path '{shown}' is longer than {MAX_SEGMENT_CHARS} characters"
            )
        if segment != segment.lstrip(" ").rstrip(" .") or segment != unicodedata.normalize(
            "NFC", segment
        ):
            raise FilePathError(
                f"A part of the path '{shown}' starts with a space or ends with a space or a dot, or is not in normalised form"
            )
        for char in segment:
            if not (char.isalnum() or char in PATH_PUNCTUATION):
                raise FilePathError(
                    f"The path '{shown}' holds a character that is not allowed (letters, digits, . _ - and space are)"
                )
    return path


def check_distinct(paths: list[str]) -> None:
    """:class:`FilePathError` when two paths differ only in case or one is both a file and a folder of another (they cannot lie side by side)."""
    seen: dict[str, str] = {}
    for path in paths:
        folded = path.casefold()
        if folded in seen:
            raise FilePathError(
                f"The path '{path[:80]}' is used twice (case does not tell paths apart)"
            )
        for other in seen:
            if other.startswith(folded + "/") or folded.startswith(other + "/"):
                raise FilePathError(f"The path '{path[:80]}' is both a file and a folder")
        seen[folded] = path


@dataclass(frozen=True)
class InputLine:
    """One line of the setting *Input files* (ADR-119): the reference to a file of another node and, when the line says so, the name the script
    finds it under (``name = ${...}``); without a name the file keeps the path it has in the node that made it."""

    name: str | None
    reference: str


def parse_input_lines(text: str) -> list[InputLine]:
    """The lines of the setting *Input files*: ``${node:ID.file:PATH}`` or ``NAME = ${node:ID.file:PATH}``, one file per line, blank lines
    ignored. :class:`FilePathError` when a line is neither, a name breaks the path rules or more than :data:`MAX_INPUT_FILES` are listed.
    That the reference names a file is for the caller to check (this module knows no references)."""
    found: list[InputLine] = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("${"):
            name, reference = None, line
        else:
            head, sign, tail = line.partition("=")
            name, reference = head.strip(), tail.strip()
            if not sign or not reference.startswith("${"):
                raise FilePathError(
                    f"Line {number}: write a file as ${{node:...file:PATH}} or as name = ${{node:...file:PATH}}"
                )
            try:
                name = check_path(name)
            except FilePathError as error:
                raise FilePathError(f"Line {number}: the name of the file: {error}") from None
        if not reference.endswith("}") or reference.count("${") != 1:
            raise FilePathError(f"Line {number}: one reference to one file per line, nothing else")
        found.append(InputLine(name, reference))
    if len(found) > MAX_INPUT_FILES:
        raise FilePathError(f"At most {MAX_INPUT_FILES} input files (this has {len(found)})")
    return found


@dataclass(frozen=True)
class OutputFile:
    """One line of the setting *Output files* (ADR-185): a file the script is to return in ``result["files"]``, required unless the line ends in ``?``."""

    path: str
    required: bool


def parse_output_lines(text: str) -> list[OutputFile]:
    """The lines of the setting *Output files*: a path a line (``report.md``, or ``notes/extra.txt?`` for one that may be left out), blank lines
    ignored. :class:`FilePathError` names the line when a path breaks the rules, a path is there twice or more than :data:`MAX_INPUT_FILES` are listed."""
    found: list[OutputFile] = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        optional = line.endswith("?")
        try:
            path = check_path(line[:-1].rstrip() if optional else line)
        except FilePathError as error:
            raise FilePathError(f"Line {number}: {error}") from None
        found.append(OutputFile(path, not optional))
    if len(found) > MAX_INPUT_FILES:
        raise FilePathError(f"At most {MAX_INPUT_FILES} output files (this has {len(found)})")
    check_distinct([item.path for item in found])
    return found
