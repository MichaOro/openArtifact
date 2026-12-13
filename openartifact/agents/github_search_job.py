"""The code search of the local copy of a repository (ADR-166): the part of GitHub's query syntax the node understands, and the search.

This file uses the standard library only, so that a search with a regular expression can run in a child process of its own (a
pattern with nested repetition can run for hours and Python cannot interrupt it): ``python -I github_search_job.py`` reads one job as
JSON on its standard input and writes the result as JSON on its standard output. A search without a regular expression runs in a thread
of the application through the same :func:`search`.

Understood: words (all must occur in the file, case-insensitive, as part of the text), ``"phrases"``, ``/regular expressions/`` (per
line, case-insensitive, at most 300 characters) and the qualifiers ``repo:OWNER/NAME``, ``path:``, ``filename:``, ``extension:`` and
``language:`` (a short table). Anything else is :class:`Unsupported` and is left to GitHub: nothing is guessed.
"""

from __future__ import annotations

import fnmatch
import json
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from typing import Any

#: The longest regular expression that is run.
MAX_PATTERN = 300
#: A line is cut to this many characters before a regular expression looks at it (the work of a pattern grows with its input).
MAX_LINE = 2000
#: What the answer shows of a line.
SNIPPET = 200
LINES_PER_FILE = 3
MAX_ITEMS = 20
#: A file larger than this, or with a NUL in its first bytes, is not searched.
MAX_FILE_BYTES = 1024 * 1024
BINARY_PROBE = 8000

#: ``language:`` names and the extensions they stand for.
LANGUAGES: dict[str, tuple[str, ...]] = {
    "python": (".py", ".pyi"),
    "javascript": (".js", ".mjs", ".cjs", ".jsx"),
    "typescript": (".ts", ".tsx", ".mts", ".cts"),
    "css": (".css",),
    "scss": (".scss",),
    "html": (".html", ".htm"),
    "json": (".json",),
    "markdown": (".md", ".markdown"),
    "yaml": (".yml", ".yaml"),
    "shell": (".sh", ".bash"),
    "go": (".go",),
    "rust": (".rs",),
    "java": (".java",),
    "kotlin": (".kt",),
    "c": (".c", ".h"),
    "c++": (".cpp", ".cc", ".cxx", ".hpp", ".hh"),
    "c#": (".cs",),
    "ruby": (".rb",),
    "php": (".php",),
    "sql": (".sql",),
    "toml": (".toml",),
    "vue": (".vue",),
    "svelte": (".svelte",),
    "swift": (".swift",),
}
SUPPORTED = ("repo", "path", "filename", "extension", "language")
OPERATORS = ("NOT", "OR", "AND")
_QUALIFIER = re.compile(r"^([A-Za-z_]+):(.*)$", re.DOTALL)
_REPO = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")


@dataclass
class Query:
    """What a query asks for, in the parts the local search understands."""

    words: list[str] = field(default_factory=list)
    phrases: list[str] = field(default_factory=list)
    regexes: list[str] = field(default_factory=list)
    repo: str | None = None
    paths: list[str] = field(default_factory=list)
    filenames: list[str] = field(default_factory=list)
    extensions: list[str] = field(default_factory=list)
    languages: list[str] = field(default_factory=list)

    @property
    def terms(self) -> bool:
        return bool(self.words or self.phrases or self.regexes)


@dataclass(frozen=True)
class Unsupported:
    """A query the local search does not understand: ``reason`` says what, ``invalid`` is true for a regular expression that cannot be
    run (the agent is told, it is not left to GitHub)."""

    reason: str
    invalid: bool = False


def _scan(text: str) -> list[tuple[str, str, str]] | Unsupported:
    """The tokens of ``text`` as (kind, key, value): ``word``, ``phrase``, ``regex``, ``qualifier``."""
    tokens: list[tuple[str, str, str]] = []
    n, i = len(text), 0
    while i < n:
        if text[i].isspace():
            i += 1
        elif text[i] == '"':
            end = text.find('"', i + 1)
            if end < 0:
                return Unsupported("a phrase with no closing quote")
            tokens.append(("phrase", "", text[i + 1 : end]))
            i = end + 1
        elif text[i] == "/":
            j = i + 1
            while j < n and text[j] != "/":
                j += 2 if text[j] == "\\" else 1
            if j >= n:
                return Unsupported("a regular expression with no closing slash")
            tokens.append(("regex", "", text[i + 1 : j]))
            i = j + 1
        else:
            j = i
            while j < n and not text[j].isspace():
                j += 1
            word = text[i:j]
            found = _QUALIFIER.match(word)
            if found and found[1].lower() in SUPPORTED and found[2].startswith('"'):
                end = text.find('"', i + len(found[1]) + 2)
                if end < 0:
                    return Unsupported("a phrase with no closing quote")
                tokens.append(("qualifier", found[1].lower(), text[i + len(found[1]) + 2 : end]))
                j = end + 1
            elif found and found[2]:
                tokens.append(("qualifier", found[1].lower(), found[2]))
            else:
                tokens.append(("word", "", word))
            i = j
    return tokens


def parse_query(text: str) -> Query | Unsupported:
    """The query the local search runs, or why it is left to GitHub."""
    scanned = _scan(text or "")
    if isinstance(scanned, Unsupported):
        return scanned
    query = Query()
    for kind, key, value in scanned:
        if kind == "phrase":
            if not value.strip():
                return Unsupported("an empty phrase")
            query.phrases.append(value.lower())
        elif kind == "regex":
            if not value:
                return Unsupported("an empty regular expression")
            if len(value) > MAX_PATTERN:
                return Unsupported(
                    f"a regular expression longer than {MAX_PATTERN} characters", invalid=True
                )
            try:
                re.compile(value, re.IGNORECASE)
            except re.error as error:
                return Unsupported(
                    f"a regular expression that is not valid ({error})", invalid=True
                )
            query.regexes.append(value)
        elif kind == "qualifier":
            problem = _qualifier(query, key, value)
            if problem is not None:
                return problem
        else:
            if value in OPERATORS:
                return Unsupported(f"the operator {value}")
            if value.startswith("-") and len(value) > 1:
                return Unsupported("an exclusion (a word or qualifier with a minus sign)")
            if value == "-":
                continue
            query.words.append(value.lower())
    if not query.terms:
        return Unsupported("a query with nothing to look for in the files (an empty query)")
    return query


def _qualifier(query: Query, key: str, value: str) -> Unsupported | None:
    if key not in SUPPORTED:
        if key.startswith("-"):
            return Unsupported("an exclusion (a word or qualifier with a minus sign)")
        return Unsupported(f"the qualifier {key}:")
    if key == "repo":
        if query.repo is not None or not _REPO.match(value):
            return Unsupported("a repo: that is not one repository written as OWNER/NAME")
        query.repo = value
    elif key == "path":
        query.paths.append(value)
    elif key == "filename":
        query.filenames.append(value.lower())
    elif key == "extension":
        query.extensions.append(value.lower().lstrip("."))
    else:
        name = value.lower()
        if name not in LANGUAGES:
            return Unsupported(f"the language {value} is not known to the local search")
        query.languages.append(name)
    return None


# ── which files ───────────────────────────────────────────────────────────────────────────────────────────────────


def _has_path(path: str, wanted: str) -> bool:
    """``path:`` — a leading slash anchors at the root, a pattern with ``*`` or ``?`` is a glob, anything else is a directory (or a
    file name) anywhere in the path."""
    wanted = wanted.lower()
    lowered = path.lower()
    if any(c in wanted for c in "*?["):
        return fnmatch.fnmatchcase(lowered, wanted.lstrip("/")) or fnmatch.fnmatchcase(
            lowered.rsplit("/", 1)[-1], wanted.lstrip("/")
        )
    anchored = wanted.startswith("/")
    wanted = wanted.strip("/")
    if not wanted:
        return True
    if anchored:
        return lowered == wanted or lowered.startswith(wanted + "/")
    wrapped = "/" + lowered + "/"
    return "/" + wanted + "/" in wrapped


def matching_paths(query: Query, paths: list[str]) -> list[str]:
    """The paths the qualifiers of ``query`` let through, in order."""
    extensions = {f".{e}" for e in query.extensions}
    for name in query.languages:
        extensions.update(LANGUAGES[name])
    kept = []
    for path in paths:
        base = path.rsplit("/", 1)[-1].lower()
        if extensions and not any(base.endswith(e) for e in extensions):
            continue
        if query.filenames and not any(
            fnmatch.fnmatchcase(base, name) if "*" in name or "?" in name else base == name
            for name in query.filenames
        ):
            continue
        if query.paths and not all(_has_path(path, wanted) for wanted in query.paths):
            continue
        kept.append(path)
    return kept


# ── the search ────────────────────────────────────────────────────────────────────────────────────────────────────


def search(
    root: str, paths: list[str], query: Query, *, seconds: float, max_items: int = MAX_ITEMS
) -> dict[str, Any]:
    """The files of ``paths`` (below ``root``) in which every term of ``query`` occurs: ``total`` (all of them), ``items`` (the best
    ``max_items``, each with the first lines that match), ``incomplete`` when the time ran out."""
    deadline = time.monotonic() + seconds
    patterns = [re.compile(r, re.IGNORECASE) for r in query.regexes]
    needles = [*query.words, *query.phrases]
    hits: list[tuple[int, str, list[list[Any]]]] = []
    incomplete = False
    for path in paths:
        if time.monotonic() >= deadline:
            incomplete = True
            break
        text = _text_of(root, path)
        if text is None:
            continue
        lowered = text.lower()
        if any(needle not in lowered for needle in needles):
            continue
        shown: list[list[Any]] = []
        count = 0
        regex_seen = [False] * len(patterns)
        for number, line in enumerate(text.split("\n"), 1):
            cut = line[:MAX_LINE]
            low = cut.lower()
            matched = any(needle in low for needle in needles)
            for index, pattern in enumerate(patterns):
                if pattern.search(cut):
                    regex_seen[index] = True
                    matched = True
            if matched:
                count += 1
                if len(shown) < LINES_PER_FILE:
                    shown.append([number, line.strip()[:SNIPPET]])
        if patterns and not all(regex_seen):
            continue
        hits.append((count, path, shown))
    hits.sort(key=lambda hit: (-hit[0], hit[1]))
    return {
        "total": len(hits),
        "incomplete": incomplete,
        "items": [{"path": path, "lines": shown} for _, path, shown in hits[:max_items]],
    }


def _text_of(root: str, path: str) -> str | None:
    try:
        with open(f"{root}/{path}", "rb") as handle:
            data = handle.read(MAX_FILE_BYTES + 1)
    except OSError:
        return None
    if len(data) > MAX_FILE_BYTES or b"\0" in data[:BINARY_PROBE]:
        return None
    return data.decode("utf-8", "replace")


def main() -> None:
    """The child process: one job on the standard input, the result on the standard output."""
    job = json.load(sys.stdin)
    query = Query(**job["query"])
    result = search(
        job["root"], job["paths"], query, seconds=job["seconds"], max_items=job["max_items"]
    )
    sys.stdout.write(json.dumps(result))


def job_of(root: str, paths: list[str], query: Query, seconds: float, max_items: int) -> str:
    return json.dumps(
        {
            "root": root,
            "paths": paths,
            "query": asdict(query),
            "seconds": seconds,
            "max_items": max_items,
        }
    )


if __name__ == "__main__":
    main()
