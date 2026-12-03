"""The request of the handbook sync (card #283): the application's own guarded path for outgoing requests
(:func:`openartifact.engine.http_runner.guarded_exchange`), not a client of its own.

The address is vetted like every outgoing request (http(s) only, every address of the host checked, a private or metadata address
refused, the connection pinned to a vetted address, no redirect, no proxy, no credential) and the body is read up to a limit. The
request carries nothing of the user: only ``User-Agent``, ``Accept`` and, when there is one, ``If-None-Match``.
"""

from __future__ import annotations

import httpx

from openartifact.engine.http_runner import (
    AddressRefusedError,
    ConnectFailedError,
    guarded_exchange,
)
from openartifact.handbook.sync import TIMEOUT_SECONDS, Download, Fetch, FetchError

USER_AGENT = "OpenArtifact-handbook-sync"


def guarded_fetch(*, allow_private: bool = False) -> Fetch:
    """The fetch the routes use. ``allow_private`` is on only for the tests that serve the archive from this machine."""

    async def fetch(url: str, etag: str | None, limit: int) -> Download:
        headers = {"User-Agent": USER_AGENT, "Accept": "application/gzip"}
        if etag:
            headers["If-None-Match"] = etag
        try:
            got = await guarded_exchange(
                "GET",
                url,
                headers,
                None,
                timeout=float(TIMEOUT_SECONDS),
                limit=limit,
                allow_private=allow_private,
                raw=True,
            )
        except (AddressRefusedError, ConnectFailedError, ValueError) as error:
            raise FetchError(f"the repository could not be reached: {error}") from None
        except httpx.HTTPError as error:
            raise FetchError(
                f"the repository could not be reached ({type(error).__name__})"
            ) from None
        return Download(got.status, got.headers.get("etag"), got.body, got.truncated)

    return fetch
