"""The rules for the path of a file a node returns or opens (ADR-118, ADR-119): one place, so that the application, the runner and the
checks of an input file all say the same. Standard library only: the runner and the container's entry run without the application.

A path is relative, of plain segments (letters and digits of any language, ``.``, ``_``, ``-`` and space), at most :data:`MAX_PATH_CHARS`
characters and :data:`MAX_PATH_DEPTH` levels deep; never absolute, never ``..``, no backslash, no drive letter, no segment that starts with
a space or ends with a space or a dot, and no text that is not in normalised Unicode.
"""

from __future__ import annotations

import unicodedata
from typing import Any

MAX_PATH_CHARS = 200
MAX_SEGMENT_CHARS = 100
MAX_PATH_DEPTH = 8
#: What of a segment's characters is allowed besides letters and digits (of any language: Prüfbericht.md is a good name).
PATH_PUNCTUATION = frozenset("._- ")


class FilePathError(ValueError):
    """The path breaks a rule; the message says which and is for the person."""


def check_path(path: Any) -> str:
    """The path of a file as it was given, or :class:`FilePathError`: relative, plain segments, no ``..``, limited in length."""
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
