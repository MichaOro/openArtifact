"""Validators of the data endpoints (ADR-192, 5.2): a weak ``ETag`` and the answer ``304``.

``Cache-Control`` is not set here: every response that is not a public static file is ``no-store`` (ADR-194, 5.2), written once by the
security headers, a ``304`` included. A ``304`` has no body.
"""

from __future__ import annotations

import hashlib
from collections.abc import Hashable

from fastapi import Request, Response

#: ``Cache-Control`` of a public file whose URL names its build: it never changes under that URL (ADR-194). Lives here, in the cache
#: package, so the request hardening (``api``) and the static files (``web``) share it without importing each other.
IMMUTABLE = "public, max-age=31536000, immutable"


def etag_of(*parts: Hashable | bytes) -> str:
    """A weak ``ETag`` over ``parts``. Give every input of the answer: a paged list passes its query, the page and the total, so a
    changed total is a changed tag."""
    digest = hashlib.sha256()
    for part in parts:
        raw = part if isinstance(part, bytes) else repr(part).encode()
        digest.update(len(raw).to_bytes(8, "big"))
        digest.update(raw)
    return f'W/"{digest.hexdigest()[:32]}"'


def _tags(header: str) -> list[str]:
    return [tag.strip().removeprefix("W/") for tag in header.split(",") if tag.strip()]


def not_modified(request: Request, etag: str) -> Response | None:
    """The ``304`` for a ``GET`` or ``HEAD`` that already holds ``etag`` (``If-None-Match``, ``*`` and weak comparison); ``None``
    otherwise. Call it inside the handler, after the gate, and only for an answer that would be a ``2xx``."""
    if request.method not in ("GET", "HEAD"):
        return None
    sent = request.headers.get("if-none-match")
    if sent is None:
        return None
    tags = _tags(sent)
    if "*" not in tags and etag.removeprefix("W/") not in tags:
        return None
    return Response(status_code=304, headers={"ETag": etag, "Cache-Control": "no-store"})
