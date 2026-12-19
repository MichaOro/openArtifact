"""Static file serving: cached for ever under a URL that carries the build, revalidated under the plain URL."""

from __future__ import annotations

import hashlib
import os
import posixpath
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from markupsafe import Markup, escape
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from openartifact.web.generated import GeneratedFiles

#: A path segment that names a build: ``v`` and twelve hex digits. Only a segment of this form is read as a build, so a directory of
#: the static files with another name is never taken for one.
BUILD_SEGMENT = re.compile(r"v[0-9a-f]{12}")
IMMUTABLE = "public, max-age=31536000, immutable"
REVALIDATE = "no-cache"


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
    """Serve assets with ``Cache-Control: no-cache``, or, under the URL of the current build, cached for ever.

    Without an explicit policy browsers may reuse a stale ``main.js`` for a while (heuristic freshness) and combine it with newer HTML,
    which breaks the UI after a deployment. ``no-cache`` makes the browser revalidate on every load; the ETag / Last-Modified headers
    turn that into a cheap ``304 Not Modified``. That is the policy of the plain URL ``/static/js/main.js`` (bookmarks, the files a
    distribution names by hand).

    The pages name every file as ``/static/<build>/js/main.js`` (:class:`StaticUrls`), a URL that changes whenever a served file does
    (:func:`fingerprint`): the answer is ``immutable`` and the browser asks for the file once. The build in a URL is a cache key only:
    one other than the current build (a page of the build before, still open) is served the current file, revalidated and never stored
    for ever. With ``immutable`` off (development: the build is read once at the start, files are edited after it) the versioned URL is
    revalidated as well.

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
            # served by the same rule as any file, the current bytes, revalidated
            made = self.generated.get(target.replace(os.sep, "/"))
            if error.status_code != 404 or made is None:
                raise
            response = Response(made[0], media_type=made[1], headers={"Cache-Control": REVALIDATE})
        if versioned and self.immutable and first == self.build:
            response.headers["Cache-Control"] = IMMUTABLE
        return response

    def file_response(self, *args: Any, **kwargs: Any) -> Any:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = REVALIDATE
        return response


#: The files a module names in its static imports and re-exports (``import a from "./a.js"``, ``import {a} from "./a.js"``,
#: ``import "./a.js"``, ``export * from "./a.js"``); comments are cut out first.
_STATIC_IMPORT = re.compile(
    r"""\b(?:import|export)\b[^;'"()]*?\bfrom\s*["']([^"']+)["']|\bimport\s*["']([^"']+)["']"""
)
_COMMENT = re.compile(r"/\*.*?\*/|(?<![:\"'\\])//[^\n]*", re.S)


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
        found: list[str] = []
        for entry in entries:
            relative = entry.removeprefix("/static/").lstrip("/")
            first, _, rest = relative.partition("/")
            for path in self._graph(
                rest if BUILD_SEGMENT.fullmatch(first) else relative
            ):  # a URL that carries the build already
                if path not in found:
                    found.append(path)
        return [self.urls(path) for path in found]

    def links(self, *entries: str) -> Markup:
        """The ``<link rel="modulepreload">`` lines for ``entries`` and what they import, for the head of a page (nothing for no file)."""
        return Markup(
            "".join(f'<link rel="modulepreload" href="{escape(url)}">\n' for url in self(*entries))
        )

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
