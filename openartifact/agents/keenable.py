"""The Keenable web tools' wire format (ADR-117): what the service is sent and how its answers are read.

Everything here is taken from Keenable's own API reference (docs.keenable.ai, read 2026-11-30) and checked once against the service
without a key (``/v1/search/public``, ``/v1/fetch/public``); nothing is assumed:

* **Search** is ``POST {base}/search`` with a JSON body ``{"query": ..., "max_results": 1..50, "snippet_max_length": 180..10000,
  "published_after": "7d"}``. A field the service does not know is a ``400`` that names it (``"q"`` is one). The answer is
  ``{"query", "mode", "results": [{"title", "url", "snippet", "published_at", "acquired_at"}]}``; ``snippet`` and ``published_at``
  are left out when the service has none. ``published_after`` takes a date, a timestamp or a relative delta (``7d``, ``30d``); pages
  with no known publish date are then left out.
* **Fetch** is ``POST {base}/fetch`` with ``{"urls": [...], "content": {"max_chars": n}}``; the answer is ``{"results": [{"url",
  "title", "content", "published_at", "truncated", "total_chars"}]}`` in the order sent, a page that cannot be read has ``error``
  (``{"status", "code", "message"}``) instead of ``content``. The service may give the address back with another trailing slash.
* **Sign-in**: with a key, ``X-API-Key``; without one, the same body to ``{base}/search/public`` and ``{base}/fetch/public`` with an
  ``X-Keenable-Title`` header that names the application (free, 1000 requests per hour and 10 per second for each IP address).
* **Errors** are flat JSON (``error``, ``message``, ``code``, ``fix``, ``retryable``); ``429`` has ``Retry-After``, ``402`` is not
  retried.
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Mapping
from typing import Any
from urllib.parse import urlsplit

#: Fixed address of the Keenable service (never configurable: the key is only ever sent here).
API_URL = "https://api.keenable.ai/v1"
#: Names this application to the service; it is required without a key and carries no secret.
APP_TITLE = "openArtifact"

#: What the model may pick as a time window and the relative delta of the service it becomes (``published_after``).
RECENCY = {"day": "1d", "week": "7d", "month": "30d", "year": "365d"}
DEFAULT_RESULTS = 5
MAX_RESULTS = 10
SNIPPET_CHARS = 500
#: The most characters of one page the service returns: 50,000, what its documentation names as the length of a page it reads whole (its own limit; a longer page
#: says ``truncated`` and its ``total_chars``). It was 12,000 (ADR-142, second pass). What the model gets of it is the limit of the node's box (ADR-170).
PAGE_CHARS = 50000


def search_request(
    query: str, results: int, recency: str | None, key: str | None
) -> tuple[str, dict[str, str], bytes]:
    """The address, headers and body of one search. ``key`` only goes into a header, never into the address."""
    body: dict[str, Any] = {
        "query": query,
        "max_results": max(1, min(results, MAX_RESULTS)),
        "snippet_max_length": SNIPPET_CHARS,
    }
    if recency:
        body["published_after"] = RECENCY[recency]
    return _call("search", key, body)


def fetch_request(url: str, key: str | None) -> tuple[str, dict[str, str], bytes]:
    """The address, headers and body of one page read."""
    return _call("fetch", key, {"urls": [url], "content": {"max_chars": PAGE_CHARS}})


def _call(path: str, key: str | None, body: Mapping[str, Any]) -> tuple[str, dict[str, str], bytes]:
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if key:
        headers["X-API-Key"] = key
        url = f"{API_URL}/{path}"
    else:
        headers["X-Keenable-Title"] = APP_TITLE
        url = f"{API_URL}/{path}/public"
    return url, headers, json.dumps(body).encode("utf-8")


def normalise(url: str) -> str:
    """An address as compared for the read permission: lower-case scheme and host, no fragment, no trailing slash on the path.

    The service gives an address back with another trailing slash than the one it was sent; any other difference (host, path, query)
    is a different page and is not matched."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ""
    port = f":{parts.port}" if parts.port else ""
    query = f"?{parts.query}" if parts.query else ""
    return f"{parts.scheme}://{parts.hostname.lower()}{port}{parts.path.rstrip('/')}{query}"


def _json(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return None


def failure(status: int, text: str, retry_after: str | None, secret: str | None) -> str:
    """``Error: ...`` for a status that is not ``200``: the service's own text (a ``400`` names the field it refused, so the model can
    correct it), a clear sentence for 401, 402, 403 and 429. The key is removed from whatever the service said."""
    data = _json(text)
    said = ""
    if isinstance(data, dict):
        said = " ".join(
            str(data[name]) for name in ("message", "fix") if isinstance(data.get(name), str)
        )
    said = (said or text).strip()[:600]
    if secret:
        said = said.replace(secret, "[key]")
    if status == 400:
        return f"Error: the search service refused the request (Bad request): {said}"
    if status == 401:
        return (
            "Error: the search service does not accept the key (401). The credential of this tool is wrong, "
            "missing or revoked; do not retry, tell the user"
        )
    if status == 402:
        return (
            "Error: the free allowance and the balance of the Keenable account are used up (402). Do not retry; "
            "tell the user to add credits"
        )
    if status == 403:
        return f"Error: the search service refused this request (403): {said}"
    if status == 429:
        wait = f" Wait {retry_after} s before the next call." if retry_after else ""
        return f"Error: the search service is rate limited (429).{wait} Do not call again straight away; {said}"
    if status == 422:
        return f"Error: the page could not be read (422): {said}"
    return f"Error: the search service failed ({status}): {said}"[:700]


def read_results(text: str) -> list[dict[str, Any]] | None:
    """The result entries of an answer, or ``None`` when it is not the shape the service documents."""
    data = _json(text)
    items = data.get("results") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return None
    return [item for item in items if isinstance(item, dict)]


def format_search(text: str, recency: str | None) -> tuple[str, set[str]] | str:
    """The search answer as numbered lines (title, address, publish date, excerpt) and the addresses it named; ``Error: ...`` when
    the answer has not the documented shape. A result without a publish date says so."""
    items = read_results(text)
    if items is None:
        return "Error: the search service answered in a form that is not known; nothing was read from it"
    if not items:
        return "No results" + (f" for the last {recency}" if recency else "")
    blocks: list[str] = []
    urls: set[str] = set()
    undated = 0
    for number, item in enumerate(items, 1):
        url = item.get("url")
        if not isinstance(url, str) or not normalise(url):
            continue
        urls.add(normalise(url))
        published = item.get("published_at")
        if not isinstance(published, str) or not published:
            published = ""
            undated += 1
        lines = [
            f"[{number}] {_line(item.get('title')) or url}",
            f"URL: {url}",
            f"Published: {published or 'no publish date known'}",
        ]
        if isinstance(item.get("snippet"), str) and item["snippet"].strip():
            lines.append(f"Excerpt: {_line(item['snippet'])}")
        blocks.append("\n".join(lines))
    if undated:
        blocks.append(f"({undated} of {len(blocks)} results have no publish date in the service.)")
    return "\n\n".join(blocks), urls


def _line(value: Any) -> str:
    return re.sub(r"\s+", " ", value).strip() if isinstance(value, str) else ""


def format_page(text: str) -> str:
    """The page read as title, publish date and content; ``Error: ...`` for a page the service could not read."""
    items = read_results(text)
    if not items:
        return "Error: the search service answered in a form that is not known; nothing was read from it"
    page = items[0]
    error = page.get("error")
    if isinstance(error, dict):
        return f"Error: the page could not be read ({error.get('code') or error.get('status')}): {_line(error.get('message'))[:300]}"
    content = page.get("content")
    if not isinstance(content, str) or not content.strip():
        return "Error: the page has no readable content"
    published = page.get("published_at")
    head = [f"Title: {_line(page.get('title'))}", f"URL: {page.get('url')}"]
    head.append(
        f"Published: {published if isinstance(published, str) and published else 'no publish date known'}"
    )
    total = page.get("total_chars")
    cut = (
        "\n[the page is longer than this answer"
        + (
            f" (it has {total} characters, the service reads {PAGE_CHARS})"
            if isinstance(total, int)
            else ""
        )
        + "; the rest was cut. The HTTP Request tool reads a page in parts, if the agent has it]"
        if page.get("truncated")
        else ""
    )
    return "\n".join(head) + "\n\n" + content.strip() + cut


def allowed(url: str, urls: Collection[str]) -> bool:
    """Whether ``url`` is exactly one of the addresses a search of this run named (the protection against sending data out by
    reading an address the model made up)."""
    wanted = normalise(url)
    return bool(wanted) and wanted in urls
