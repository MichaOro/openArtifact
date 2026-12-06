"""Static file serving: cached for ever under a URL that carries the build, revalidated under the plain URL."""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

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
    ) -> None:
        super().__init__(directory=directory if directory is not None else directories[0])
        if directories:
            self.all_directories = [os.fspath(d) for d in directories]
        self.build = build
        self.immutable = immutable

    async def get_response(self, path: str, scope: Scope) -> Response:
        first, _, rest = path.partition(os.sep)
        if not BUILD_SEGMENT.fullmatch(first):
            return await super().get_response(path, scope)
        # the build is stripped, the rest is looked up (and checked against leaving a directory) as any path
        response = await super().get_response(rest or ".", scope)
        if self.immutable and first == self.build:
            response.headers["Cache-Control"] = IMMUTABLE
        return response

    def file_response(self, *args: Any, **kwargs: Any) -> Any:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = REVALIDATE
        return response
