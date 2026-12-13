"""The endpoint table of the relay and the parts of a forwarded request (ADR-184, section 5.3).

The table is exact: four entries, each a method and a path matched as the client wrote it on the wire (no decoding, no trailing slash, no
query), and nothing else exists. What goes upstream is the stored address of the provider plus a fixed path, the body as it came, and
a fixed list of headers; the CLI's credential is never among them and the provider's key is put in the header the provider says.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import parse_qsl

from openartifact.credentials.refs import forms_of
from openartifact.logging_config import MASK, MIN_SECRET_LENGTH
from openartifact.relay.tokens import RelayRecord

OPENAI = "openai_chat"
ANTHROPIC = "anthropic_messages"


@dataclass(frozen=True)
class Route:
    """What the relay does for one method and path."""

    interface: str
    #: Answered by the relay itself (the list of models), nothing is asked of the provider.
    local: bool
    #: Appended to the stored address of the provider.
    upstream_path: str
    #: Whether the query ``beta=true`` goes on (Claude Code posts its inference to ``/v1/messages?beta=true``); no other query does.
    keep_beta: bool = False


ROUTES: dict[tuple[str, str], Route] = {
    ("POST", "/v1/chat/completions"): Route(OPENAI, False, "/chat/completions"),
    ("GET", "/v1/models"): Route(OPENAI, True, ""),
    ("POST", "/v1/messages"): Route(ANTHROPIC, False, "/v1/messages", keep_beta=True),
    ("POST", "/v1/messages/count_tokens"): Route(ANTHROPIC, False, "/v1/messages/count_tokens"),
}

#: The headers of the CLI that go upstream, all others are dropped (no cookie, no forwarded address, no credential): the type of the body, what
#: it accepts, the two Anthropic headers Claude Code's gateway pages ask to be forwarded as they are, and the session ids a gateway keeps its
#: prompt cache by. ``Accept-Encoding`` is always ``identity``.
FORWARDED_REQUEST_HEADERS = (
    "content-type",
    "accept",
    "anthropic-version",
    "anthropic-beta",
    "x-opencode-session",
    "x-claude-code-session-id",
)
#: The headers of the provider's answer that come back besides the status: the type of the body and what Claude Code reads to decide on retries.
PASSED_RESPONSE_HEADERS = frozenset(
    {b"content-type", b"retry-after", b"x-should-retry", b"request-id"}
)
PASSED_RESPONSE_PREFIX = b"anthropic-ratelimit-"

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_CONTROL_RUN = re.compile(r"[\x00-\x1f\x7f]+")
_BAD_VALUE = (b"\r", b"\n", b"\x00")


class HeaderRefusedError(ValueError):
    """A header value of the CLI that may not go on (a control character, a line break)."""


def find_route(method: str, raw_path: str) -> Route | None:
    """The route of a request, or ``None``: matched on the method and the path as written (the query is not part of ``raw_path``)."""
    return ROUTES.get((method, raw_path))


def shape_of_path(raw_path: str) -> str:
    """The interface whose error shape fits a path, when no token says (a request with an unknown token)."""
    return ANTHROPIC if raw_path.startswith("/v1/messages") else OPENAI


def clean(text: str, limit: int = 60) -> str:
    """Text the CLI chose, for a sentence of the relay: control characters become a space, and it is cut."""
    return _CONTROL_RUN.sub(" ", text)[:limit]


# ── errors in the shape of the interface ─────────────────────────────

_OPENAI_TYPES = {
    401: "authentication_error",
    403: "permission_error",
    429: "rate_limit_error",
}
_ANTHROPIC_TYPES = {
    401: "authentication_error",
    403: "permission_error",
    404: "not_found_error",
    413: "request_too_large",
    429: "rate_limit_error",
    504: "timeout_error",
}


def error_body(shape: str, status: int, message: str) -> bytes:
    """An error answer as the interface's own API writes one (the CLI reads it to say what went wrong and whether to try again)."""
    if shape == ANTHROPIC:
        kind = _ANTHROPIC_TYPES.get(status) or (
            "invalid_request_error" if status < 500 else "api_error"
        )
        body: dict[str, object] = {"type": "error", "error": {"type": kind, "message": message}}
    else:
        kind = _OPENAI_TYPES.get(status) or (
            "invalid_request_error" if status < 500 else "server_error"
        )
        body = {"error": {"message": message, "type": kind, "param": None, "code": None}}
    return json.dumps(body).encode()


def models_answer(record: RelayRecord) -> bytes:
    """The list of models of the OpenAI interface: the one model of the run. The provider's own list is never shown."""
    entry = {"id": record.model, "object": "model", "created": 0, "owned_by": "openartifact-relay"}
    return json.dumps({"object": "list", "data": [entry]}).encode()


# ── the request ──────────────────────────────────────────────────────


def body_problem(parsed: object, record: RelayRecord) -> tuple[str, str] | None:
    """Why the body of a request is refused, as (reason, sentence); ``None`` when it is a JSON object whose ``model`` is the model of
    the run. ``parsed`` is ``json.loads(body)``, or the ``ValueError`` it raised (the caller may parse in a thread)."""
    if isinstance(parsed, ValueError):
        return "not_json", "The body is not JSON"
    if not isinstance(parsed, dict):
        return "not_json_object", "The body is not a JSON object"
    model = parsed.get("model")
    if not isinstance(model, str):
        return "no_model", f'The body names no model (the model of this run is "{record.model}")'
    if model != record.model:
        return (
            "wrong_model",
            f'The model "{clean(model)}" is not the model of this run ("{record.model}")',
        )
    return None


def upstream_url(record: RelayRecord, route: Route, query_string: bytes) -> str:
    """The stored address of the provider plus the fixed path; the agent chooses neither host nor path."""
    url = record.upstream_base + route.upstream_path
    if route.keep_beta:
        pairs = parse_qsl(query_string.decode("latin-1"), keep_blank_values=True)
        if ("beta", "true") in pairs:
            url += "?beta=true"
    return url


def upstream_headers(record: RelayRecord, received: Mapping[str, str]) -> dict[str, str]:
    """The headers of the upstream request: the fixed list from what the CLI sent, then the provider's key in the header the provider
    says (none when the provider has no key). Raises :class:`HeaderRefusedError` for a value with a control character."""
    headers: dict[str, str] = {}
    for name in FORWARDED_REQUEST_HEADERS:
        value = received.get(name)
        if value is None:
            continue
        if _CONTROL.search(value):
            raise HeaderRefusedError(f"The header '{name}' has a control character")
        headers[name] = value
    headers.setdefault("content-type", "application/json")
    if record.key:
        if record.key_header == "bearer":
            headers["authorization"] = f"Bearer {record.key}"
        else:
            headers["x-api-key"] = record.key
    return headers


# ── the answer ───────────────────────────────────────────────────────


def passed_response_headers(raw: list[tuple[bytes, bytes]]) -> list[tuple[bytes, bytes]]:
    """The headers of the provider's answer that go on: only the list above, and never a value with a line break."""
    passed = []
    for name, value in raw:
        lower = name.lower()
        listed = lower in PASSED_RESPONSE_HEADERS or lower.startswith(PASSED_RESPONSE_PREFIX)
        if listed and not any(bad in value for bad in _BAD_VALUE):
            passed.append((lower, value))
    return passed


def mask_key(data: bytes, key: str) -> bytes:
    """``data`` with the provider's key masked in every form it may show up in (as it is, percent-encoded, Base64, JSON-escaped). A key
    shorter than the logs' limit is not masked by value: it would mangle ordinary words, as in the log."""
    if len(key) < MIN_SECRET_LENGTH:
        return data
    for form in forms_of(key):
        data = data.replace(form.encode("utf-8"), MASK.encode())
    return data
