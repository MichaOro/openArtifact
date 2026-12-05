"""Static file serving with revalidation instead of heuristic caching."""

from __future__ import annotations

import os
from collections.abc import Sequence
from typing import Any

from starlette.staticfiles import StaticFiles


class RevalidatingStaticFiles(StaticFiles):
    """Serve assets with ``Cache-Control: no-cache``.

    The assets are not fingerprinted. Without an explicit policy browsers may reuse a stale
    ``main.js`` for a while (heuristic freshness) and combine it with newer HTML, which
    breaks the UI after a deployment. ``no-cache`` makes the browser revalidate on every
    load; the ETag / Last-Modified headers turn that into a cheap ``304 Not Modified``.

    ``directories`` are several directories served under one prefix: a path is looked up in them in order and the first
    that has it wins (the static files of the distributions, ``assets.static``). A path outside of a directory is never
    served from it, as before.
    """

    def __init__(
        self,
        *,
        directory: str | os.PathLike[str] | None = None,
        directories: Sequence[str | os.PathLike[str]] = (),
    ) -> None:
        super().__init__(directory=directory if directory is not None else directories[0])
        if directories:
            self.all_directories = [os.fspath(d) for d in directories]

    def file_response(self, *args: Any, **kwargs: Any) -> Any:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response
