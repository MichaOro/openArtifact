"""The files the application makes at start and serves like static files (ADR-188), and how they enter the build.

``fingerprint()`` (``web/static.py``) hashes the static directories only. A file made at start (the dictionary of a language, ADR-190)
comes from somewhere else, so a release that changes only that source would keep the build, and with it the URL the browser holds for
a year. :meth:`GeneratedFiles.build` folds the files into the build: a changed byte is a new build, an unchanged tree the same one.
"""

from __future__ import annotations

import hashlib
from collections.abc import ItemsView

#: The media type of a generated file when none is named.
JSON = "application/json"


class GeneratedFiles:
    """The registry of generated files: ``path`` (relative to the static prefix, ``i18n/en.json``) -> (bytes, media type)."""

    def __init__(self) -> None:
        self._files: dict[str, tuple[bytes, str]] = {}

    def add(self, path: str, body: bytes, media_type: str = JSON) -> None:
        """Register a file; a path is registered once."""
        if path in self._files:
            raise ValueError(f"{path}: generated twice")
        self._files[path] = (body, media_type)

    def items(self) -> ItemsView[str, tuple[bytes, str]]:
        return self._files.items()

    def digest(self) -> str:
        """A hash over the paths and bytes of every file, in path order; empty registry, empty hash input."""
        digest = hashlib.sha256()
        for path in sorted(self._files):
            body, media_type = self._files[path]
            digest.update(path.encode() + b"\0" + media_type.encode() + b"\0")
            digest.update(hashlib.sha256(body).digest())
        return digest.hexdigest()

    def build(self, static_build: str) -> str:
        """The build of the static files and these files together: ``v`` and twelve hex digits, as :func:`fingerprint` makes it.
        Without generated files the build of the static files is returned as it is."""
        if not self._files:
            return static_build
        return "v" + hashlib.sha256(f"{static_build}\0{self.digest()}".encode()).hexdigest()[:12]
