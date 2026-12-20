"""Static file serving: cached for ever under a URL that carries the build, never stored under any other URL (ADR-194 5.2)."""

from __future__ import annotations

import hashlib
import os
import posixpath
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from markupsafe import Markup, escape
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from openartifact.cache.http_cache import (
    IMMUTABLE as IMMUTABLE,
)  # re-exported: the constant lives in the cache package
from openartifact.web.generated import GeneratedFiles

#: A path segment that names a build: ``v`` and twelve hex digits. Only a segment of this form is read as a build, so a directory of
#: the static files with another name is never taken for one.
BUILD_SEGMENT = re.compile(r"v[0-9a-f]{12}")
#: The value of every answer that is not a real file of the current build (ADR-194 5.2): the plain URL, a build other than the current
#: one, a file made at start (the dictionaries) under another build, and a miss.
NO_STORE = "no-store"


def fingerprint(directories: Sequence[str | os.PathLike[str]], *, fallback: str) -> str:
    """The build of the static files: a hash over the relative path and the content of every file of ``directories``, in order.

    A change in any served file, in development as well, changes the build and with it every URL ``static_url`` makes. When a
    directory or a file cannot be read the hash is made from ``fallback`` (the version of the application) instead: the build then
    changes with a release, not with a file, which is as stale-proof as a deployment is."""
    digest = hashlib.sha256()
    try:
        for directory in directories:
            root = Path(directory)
            if not root.is_dir():
                raise OSError(f"{root} is no directory")
            for path in sorted(p for p in root.rglob("*") if p.is_file()):
                digest.update(path.relative_to(root).as_posix().encode() + b"\0")
                digest.update(hashlib.sha256(path.read_bytes()).digest())
    except OSError:
        digest = hashlib.sha256(b"version\0" + fallback.encode())
    return "v" + digest.hexdigest()[:12]


class StaticUrls:
    """``static_url(path)``: the URL of a static file under the build, ``/static/<build>/<path>``.

    ``path`` is relative to the static directories (``js/main.js``) or the URL the slots of the shell name (``/static/js/main.js``);
    a URL that carries a build already is returned as it is. With no build the plain URL ``/static/<path>`` is made."""

    def __init__(self, build: str) -> None:
        self.build = build

    def __call__(self, path: str) -> str:
        relative = path.removeprefix("/static/").lstrip("/")
        if self.build and BUILD_SEGMENT.fullmatch(relative.split("/", 1)[0]):
            return f"/static/{relative}"
        return f"/static/{self.build}/{relative}" if self.build else f"/static/{relative}"


class RevalidatingStaticFiles(StaticFiles):
    """Serve assets with ``Cache-Control: immutable`` under the URL of the current build and ``no-store`` for every other answer.

    Pages name every file as ``/static/<build>/js/main.js`` (:class:`StaticUrls`), a URL that changes whenever a served file does
    (:func:`fingerprint`): a real file under it is answered ``immutable`` (200 or 304) and the browser asks for it once. Everything
    else is private to the browser (ADR-194 5.2) and is answered ``no-store``: the plain URL ``/static/js/main.js``, a build other
    than the current one (a page of the build before, still open, is served the current file), and a miss (404) under any build. The
    ETag / Last-Modified headers stay, so a conditional request still gets ``304``. With ``immutable`` off (development: the build
    is read once at the start, files are edited after it) the versioned URL is ``no-store`` as well.

    ``SecurityHeaders`` (``openartifact.api.hardening``) enforces the same rule on whatever leaves the app; this mount states it on its
    own so the two layers do not disagree.

    ``directories`` are several directories served under one prefix: a path is looked up in them in order and the first
    that has it wins (the static files of the distributions, ``assets.static``). A path outside of a directory is never
    served from it, as before.
    """

    def __init__(
        self,
        *,
        directory: str | os.PathLike[str] | None = None,
        directories: Sequence[str | os.PathLike[str]] = (),
        build: str = "",
        immutable: bool = True,
        generated: GeneratedFiles | None = None,
    ) -> None:
        super().__init__(directory=directory if directory is not None else directories[0])
        self.generated = dict(generated.items()) if generated is not None else {}
        if directories:
            self.all_directories = [os.fspath(d) for d in directories]
        self.build = build
        self.immutable = immutable

    async def get_response(self, path: str, scope: Scope) -> Response:
        first, _, rest = path.partition(os.sep)
        versioned = bool(BUILD_SEGMENT.fullmatch(first))
        # the build is stripped, the rest is looked up (and checked against leaving a directory) as any path
        target = (rest or ".") if versioned else path
        try:
            response = await super().get_response(target, scope)
        except HTTPException as error:
            # a file made at start (the dictionaries, ADR-190) exists in no directory: under a build of another release it is
            # served by the same rule as any file: the current bytes, never stored
            made = self.generated.get(target.replace(os.sep, "/"))
            if error.status_code != 404 or made is None:
                # an answer made of this exception names its policy too: no file of a build was found, nothing is stored
                headers = {**(error.headers or {}), "Cache-Control": NO_STORE}
                raise HTTPException(error.status_code, error.detail, headers=headers) from error
            response = Response(made[0], media_type=made[1], headers={"Cache-Control": NO_STORE})
        # immutable only for a real file (a hit or a 304) of the current build, never for a 404
        if (
            versioned
            and self.immutable
            and first == self.build
            and response.status_code in (200, 304)
        ):
            response.headers["Cache-Control"] = IMMUTABLE
        else:
            response.headers["Cache-Control"] = NO_STORE
        return response

    def file_response(self, *args: Any, **kwargs: Any) -> Any:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = (
            NO_STORE  # get_response raises it to immutable for a file of the current build
        )
        return response


#: The files a module names in its static imports and re-exports (``import a from "./a.js"``, ``import {a} from "./a.js"``,
#: ``import "./a.js"``, ``export * from "./a.js"``); comments are cut out first.
_STATIC_IMPORT = re.compile(
    r"""\b(?:import|export)\b[^;'"()]*?\bfrom\s*["']([^"']+)["']|\bimport\s*["']([^"']+)["']"""
)
#: An ``import(`` call, not a method call (``lib.import(``) or a longer name (``my$import(``): group 2 is the specifier when it is a plain
#: string literal, empty when it is computed (a variable, a template, a concatenation).
_DYNAMIC_IMPORT = re.compile(r"""(?<![\w$.])import\s*\(\s*(?:(["'])([^"'\n]*)\1\s*[,)])?""")
_COMMENT = re.compile(r"/\*.*?\*/|(?<![:\"'\\])//[^\n]*", re.S)


def _code_matches(text: str, pattern: re.Pattern[str]) -> list[re.Match[str]]:
    """The matches of ``pattern`` that start in code: not inside a comment, a string or the text of a template literal (the
    ``${...}`` of a template is code again). A small scanner, so ``"a/*"`` does not open a comment and ``"import("`` is no call."""
    matches: list[re.Match[str]] = []
    templates: list[int] = []  # one entry per open ``${``: the depth of its braces
    quote = ""  # the quote of the string or template literal being read, "" in code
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
        elif text.startswith("//", i):
            newline = text.find("\n", i)
            i = end if newline < 0 else newline
            continue
        elif text.startswith("/*", i):
            close = text.find("*/", i + 2)
            i = end if close < 0 else close + 2
            continue
        elif char == "{" and templates:
            templates[-1] += 1
        elif char == "}" and templates:
            if templates[-1] == 0:
                templates.pop()
                quote = "`"
            else:
                templates[-1] -= 1
        elif char == "i":
            match = pattern.match(text, i)
            if match:
                matches.append(match)
                i = match.end()
                continue
        i += 1
    return matches


@dataclass(frozen=True)
class GraphStats:
    """The size of the module graph of a page: ``modules`` (each once), their ``bytes`` together and the ``depth`` (the number of
    levels of imports a browser walks, one round trip each when nothing is told in advance; the entries are level 1)."""

    modules: int
    bytes: int
    depth: int


@dataclass(frozen=True)
class LazyEdge:
    """One ``import(...)`` call: the module it is in (``source``, a path of the static directories), the ``specifier`` as written
    (``None`` when it is not a plain string literal) and the ``target``, the path of the file a relative specifier names (``None`` when
    the specifier is not literal, not relative, or names no file)."""

    source: str
    specifier: str | None
    target: str | None


class ModuleGraph:
    """``module_preload(entry, ...)``: the URLs of the modules a page's entry modules import, for ``<link rel="modulepreload">``.

    A browser finds the imports of a module only when it has fetched and parsed it, so about 160 modules of the board come in levels, a
    round trip each. Told at once, it fetches them as one flat set. The list is read from the files themselves (the static imports of
    each module, relative ones; a file of the first directory that has it wins, as in :class:`RevalidatingStaticFiles`), entries first
    and then each level of the imports. An import that names no file of the directories is left out: a hint that does not exist must
    not cost a request. A module that is only imported when something happens (``import("./x.js")``) is no part of the first screen
    and is not listed.

    The list of an entry is made once per build (the files do not change under one); with ``cache=False`` (development) every call reads the files."""

    def __init__(
        self, directories: Sequence[str | os.PathLike[str]], urls: StaticUrls, *, cache: bool = True
    ) -> None:
        self.directories = [Path(d) for d in directories]
        self.urls = urls
        self.cache = cache
        self._known: dict[str, list[str]] = {}

    def __call__(self, *entries: str) -> list[str]:
        """The versioned URLs of ``entries`` (a path or a ``/static/...`` URL, like ``static_url``) and of what they import, each once."""
        return [self.urls(path) for path in self._modules(entries)]

    def stats(self, *entries: str) -> GraphStats:
        """The count, the bytes and the depth of the graph of ``entries`` (the modules :meth:`__call__` lists), for the budget of a page."""
        paths = self._modules(entries)
        depth = {
            e: 1
            for e in dict.fromkeys(self._relative(e) for e in entries)
            if self._read(e) is not None
        }
        queue = list(depth)
        for path in queue:  # grows while it is walked: breadth first, the level of a module is its shortest way from an entry
            for name in self._imports(path):
                if name not in depth and self._read(name) is not None:
                    depth[name] = depth[path] + 1
                    queue.append(name)
        sizes = (len((self._read(path) or "").encode("utf-8")) for path in paths)
        return GraphStats(len(paths), sum(sizes), max(depth.values(), default=0))

    def paths(self, *entries: str) -> list[str]:
        """The paths (of the static directories) of the modules :meth:`__call__` lists for ``entries``, without the build in a URL."""
        return self._modules(entries)

    def lazy_edges(self, *entries: str) -> list[LazyEdge]:
        """The ``import(...)`` calls of the modules of the static graph of ``entries`` (a path or a ``/static/...`` URL), in the order of
        the graph; the lazy edges of a chunk are not followed here (see :meth:`chunks_for`)."""
        return [edge for path in self._modules(entries) for edge in self._lazy(path)]

    def chunk(self, root: str) -> list[str]:
        """The versioned URLs of the chunk that starts at ``root``: the static closure of that module, ``root`` first. Empty for no file."""
        return self(root)

    def chunks_for(self, *entries: str) -> dict[str, list[str]]:
        """The chunks a page of ``entries`` can load, by the path of the root: every file a literal ``import("./x.js")`` names in its
        static graph, and, from there, in the graphs of those chunks. The root may be in the static graph as well; that is the mistake
        the budget tests look for, so it is listed here and not left out."""
        chunks: dict[str, list[str]] = {}
        queue = [e for e in dict.fromkeys(self._relative(e) for e in entries)]
        seen = set(queue)
        for entry in queue:
            for edge in self.lazy_edges(entry):
                if (
                    edge.target is not None
                    and edge.target not in chunks
                    and self._read(edge.target) is not None
                ):
                    chunks[edge.target] = self.chunk(edge.target)
                    if edge.target not in seen:
                        seen.add(edge.target)
                        queue.append(edge.target)
        return chunks

    def links(self, *entries: str) -> Markup:
        """The ``<link rel="modulepreload">`` lines for ``entries`` and what they import, for the head of a page (nothing for no file)."""
        return Markup(
            "".join(f'<link rel="modulepreload" href="{escape(url)}">\n' for url in self(*entries))
        )

    def _relative(self, entry: str) -> str:
        """``entry`` (a path or a ``/static/...`` URL, with the build or without) as a path of the static directories."""
        relative = entry.removeprefix("/static/").lstrip("/")
        first, _, rest = relative.partition("/")
        return rest if BUILD_SEGMENT.fullmatch(first) else relative

    def _modules(self, entries: Sequence[str]) -> list[str]:
        found: list[str] = []
        for entry in entries:
            for path in self._graph(self._relative(entry)):
                if path not in found:
                    found.append(path)
        return found

    def _graph(self, entry: str) -> list[str]:
        if self.cache and entry in self._known:
            return self._known[entry]
        order = [entry] if self._read(entry) is not None else []
        for path in order:  # grows while it is walked: the next level follows the one before
            for name in self._imports(path):
                if name not in order and self._read(name) is not None:
                    order.append(name)
        if self.cache:
            self._known[entry] = order
        return order

    def _read(self, path: str) -> str | None:
        for directory in self.directories:
            file = directory / path
            if file.is_file() and file.resolve().is_relative_to(directory.resolve()):
                try:
                    return file.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    return None
        return None

    def _imports(self, path: str) -> list[str]:
        text = _COMMENT.sub("", self._read(path) or "")
        named = [first or second for first, second in _STATIC_IMPORT.findall(text)]
        return [
            posixpath.normpath(posixpath.join(posixpath.dirname(path), name))
            for name in named
            if name.startswith("./") or name.startswith("../")
        ]

    def _lazy(self, path: str) -> list[LazyEdge]:
        edges: list[LazyEdge] = []
        for match in _code_matches(self._read(path) or "", _DYNAMIC_IMPORT):
            specifier = match.group(2) if match.group(1) else None
            relative = specifier is not None and specifier.startswith(("./", "../"))
            target = (
                posixpath.normpath(posixpath.join(posixpath.dirname(path), specifier))
                if relative and specifier
                else None
            )
            if target is not None and self._read(target) is None:
                target = None
            edges.append(LazyEdge(path, specifier, target))
        return edges
