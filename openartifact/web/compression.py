"""gzip for the HTML pages and the JSON answers of the application (ADR-188).

Starlette's :class:`~starlette.middleware.gzip.GZipMiddleware` does the work (it leaves ``text/event-stream`` alone, so the event stream
keeps streaming event by event, skips an answer that has a ``Content-Encoding`` already or is partial, and compresses a large body in a
worker thread, not on the event loop). This subclass narrows it to what the application wants:

* only ``GET`` and ``HEAD``: the answer to a write carries no page worth the CPU, and a POST that answers with a secret stays as it is;
* only HTML and JSON, from 1 KiB: images, archives, downloads and everything else are sent as they are;
* nothing for a response that says ``Cache-Control: no-transform``;
* a strong ``ETag`` becomes weak only when the answer is in fact compressed (as its bytes then depend on ``Accept-Encoding``); a small
  answer, a ``304`` or a type left alone keeps its validator, so every client sees one validator for one body.

BREACH (a secret in a compressed answer next to input the attacker can reflect and repeat requests) does not apply: no HTML or JSON
answer carries a CSRF token (the session cookie is ``SameSite=Strict``, :class:`~openartifact.api.hardening.CrossSiteGuard` refuses a
foreign write), the cookie and the API token are never in a body, and a page of another site cannot make the browser send the session
cookie with a request, so it cannot get an authenticated answer to measure. See ADR-188.
"""

from __future__ import annotations

from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.gzip import GZipMiddleware, GZipResponder
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from openartifact.web.static_fast import accepts_gzip

#: Smaller answers are sent as they are: the gzip header and the work are not worth the few bytes.
MINIMUM_SIZE = 1024
#: Level 6 is within a few percent of 9 on text and several times faster, which matters for pages made per request.
LEVEL = 6


def is_page_or_json(media_type: str) -> bool:
    """Whether a media type is an HTML page or JSON (``application/json``, ``application/problem+json``, ...)."""
    media = media_type.partition(";")[0].strip().lower()
    return media == "text/html" or media == "application/json" or media.endswith("+json")


class _Responder(GZipResponder):
    """The gzip responder of Starlette, with the choice of what to compress made by :func:`is_page_or_json`."""

    async def send_with_compression(self, message: Message) -> None:
        if message["type"] == "http.response.start":
            headers = Headers(raw=message.get("headers", []))
            media = headers.get("content-type", "").partition(";")[0].strip().lower()
            if (
                not is_page_or_json(media)
                or "no-transform" in headers.get("cache-control", "").lower()
            ):
                # a type the parent leaves alone: it checks the exclusion list by exact type
                self.exclude_content_types = (media,)
        await super().send_with_compression(message)

    async def apply_compression(self, body: bytes, *, more_body: bool) -> bytes:
        """Called only for an answer that is compressed (not for a small body, a 304 or a type left alone): its strong ETag
        turns weak here, before the head is sent, so that an answer that stays as it is keeps one validator for every client."""
        start = self.initial_message
        weak = MutableHeaders(raw=start.setdefault("headers", []))
        etag = weak.get("etag")
        if etag is not None and not etag.startswith("W/"):
            weak["etag"] = f"W/{etag}"
        return await super().apply_compression(body, more_body=more_body)


class CompressResponses(GZipMiddleware):
    """gzip for ``GET`` and ``HEAD`` answers of type HTML or JSON of 1 KiB and more, for a client that accepts it."""

    def __init__(
        self, app: ASGIApp, minimum_size: int = MINIMUM_SIZE, compresslevel: int = LEVEL
    ) -> None:
        super().__init__(app, minimum_size=minimum_size, compresslevel=compresslevel)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] not in ("GET", "HEAD")
            or not accepts_gzip(Headers(scope=scope).get("accept-encoding", ""))
        ):
            await self.app(scope, receive, send)
            return
        responder = _Responder(
            self.app,
            self.minimum_size,
            compresslevel=self.compresslevel,
            thread_minimum_size=128 * 1024,
        )
        await responder(scope, receive, send)
