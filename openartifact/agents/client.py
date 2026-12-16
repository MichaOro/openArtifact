"""Talking to an OpenAI-compatible endpoint (OpenRouter is one): models and one chat completion.

Every request goes through :func:`~openartifact.engine.http_runner.guarded_exchange`, the path of the
HTTP node: the address is vetted (no cloud metadata, private networks only when allowed), the
connection is pinned to the vetted address, no redirect is followed, no proxy is used and the answer is
read up to a limit. The connection test, the model list and the runtime all call the functions here, so
they cannot differ in what they allow.

Errors come out as :class:`ProviderError` with a text for people, the HTTP status if there was one and
whether trying again can help (``transient``). The API key is sent as ``Authorization: Bearer`` (or, for an
interface that says so, as ``x-api-key``, :attr:`Endpoint.key_header`) and is never part of a message.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from openartifact.agents.interfaces import BEARER, X_API_KEY
from openartifact.engine.http_runner import (
    AddressRefusedError,
    ConnectFailedError,
    guarded_exchange,
)

UNENCRYPTED_REFUSED = (
    "The address uses http, so the API key and every prompt travel unencrypted: tick "
    '"Allow unencrypted connection (HTTP)" to confirm that this is fine for this endpoint'
)
OPENROUTER_URL = "https://openrouter.ai/api/v1"
#: OpenCode's own service (the provider kind ``opencode_zen``, ADR-184, 5.5): the address of its OpenAI chat interface, where ``/chat/completions`` is appended, and
#: the address of its model list, which the service documents at ``/inference/v1/models`` (public; the key is optional there).
OPENCODE_ZEN_URL = "https://opencode.ai/inference/openai/v1"
OPENCODE_ZEN_MODELS_URL = "https://opencode.ai/inference/v1"
#: The version header the Messages API asks for on every request (a gateway forwards or checks it).
ANTHROPIC_VERSION = "2023-06-01"
#: A model list can be long (OpenRouter lists hundreds of models with their descriptions).
MODELS_LIMIT_BYTES = 16 * 1024 * 1024
COMPLETION_LIMIT_BYTES = 2 * 1024 * 1024
DETAIL_MAX_CHARS = 300
RETRY_AFTER_MAX_SECONDS = 3600.0
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


def fixed_address(kind: str) -> str | None:
    """The address of a provider kind that has one fixed in the code (OpenRouter, OpenCode Zen): public, https, never private, and no ``base_url`` is stored for it.
    ``None`` for a kind whose address the owner gives. Read when it is asked, so that a test can point the address at a stand-in."""
    if kind == "openrouter":
        return OPENROUTER_URL
    if kind == "opencode_zen":
        return OPENCODE_ZEN_URL
    return None


class ProviderError(Exception):
    """A request to a provider that did not give a usable answer."""

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        transient: bool = False,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.transient = transient
        self.retry_after = retry_after


class NoModelListError(ProviderError):
    """The endpoint has no ``/models`` (it answered 404, 405 or 501)."""


class IncompatibleError(ProviderError):
    """The endpoint answered, but not like an OpenAI-compatible API."""


@dataclass(frozen=True)
class Endpoint:
    """Where to send a request: the base address, the key (or none) and whether private addresses
    are allowed for it (the provider's switch and the operator's, both). ``key_header`` is how the key goes there:
    ``bearer`` (``Authorization: Bearer``) or ``x-api-key`` (ADR-184)."""

    base_url: str
    api_key: str | None = None
    allow_private: bool = False
    key_header: str = BEARER

    def url(self, path: str) -> str:
        return f"{self.base_url.rstrip('/')}/{path.lstrip('/')}"


@dataclass(frozen=True)
class ToolCall:
    """A call of a tool the model asks for: ``arguments`` is the JSON text it wrote (not checked here)."""

    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class Completion:
    """One answer of a model. Usage numbers the provider did not send are ``None``, never 0."""

    text: str
    finish_reason: str | None
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    status: int
    #: The tools the model wants called before it answers (only when tools were offered).
    tool_calls: tuple[ToolCall, ...] = ()
    #: How many prompt tokens the provider read from its cache, when it says (``None``: it did not say; never 0 by invention).
    cached_tokens: int | None = None

    def usage(self) -> dict[str, int | None]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
        }


def _plain(text: str) -> str:
    return _CONTROL.sub(" ", text).strip()[:DETAIL_MAX_CHARS]


def _error_detail(body: Any) -> str:
    """What the provider says went wrong, as far as it follows the OpenAI error shape."""
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict) and isinstance(error.get("message"), str):
        return _plain(error["message"])
    if isinstance(error, str):
        return _plain(error)
    return ""


def retry_after_seconds(value: str | None, now: datetime | None = None) -> float | None:
    """A ``Retry-After`` header as seconds from now (a number of seconds or an HTTP date)."""
    if not value:
        return None
    value = value.strip()
    if re.fullmatch(r"\d+(?:\.\d+)?", value):
        return min(float(value), RETRY_AFTER_MAX_SECONDS)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    seconds = (when - (now or datetime.now(UTC))).total_seconds()
    return min(max(seconds, 0.0), RETRY_AFTER_MAX_SECONDS)


_STATUS_TEXT = {
    400: "the provider rejected the request",
    401: "the provider did not accept the API key",
    403: "the provider refused the request (the key has no access)",
    404: "not found (check the address and the model)",
    408: "the provider timed out",
    429: "rate limited",
}


def status_error(status: int, body: Any, headers: httpx.Headers | None = None) -> ProviderError:
    """The error for an answer that is not a success."""
    text = _STATUS_TEXT.get(status) or (
        "the provider failed" if status >= 500 else "the provider rejected the request"
    )
    detail = _error_detail(body)
    return ProviderError(
        f"HTTP {status}: {text}" + (f": {detail}" if detail else ""),
        status=status,
        transient=status in (408, 429) or status >= 500,
        retry_after=retry_after_seconds(headers.get("retry-after")) if headers else None,
    )


#: What an answer says when the account of the provider is used up (not when it is only too busy): the text of a 429 that names the quota,
#: the credit or the billing. A 402 says it with its status alone. Retrying such an answer does not help, the next model of an agent may.
_QUOTA_WORDS = re.compile(r"quota|credits?\b|billing", re.IGNORECASE)
#: What an answer says when the request does not fit the context window of the model.
_TOO_LONG_WORDS = re.compile(
    r"context (?:length|window)|maximum context|too (?:long|large)|too many tokens|token limit|reduce the length",
    re.IGNORECASE,
)


def is_quota(status: int | None, message: str) -> bool:
    """Whether a failed request says the quota or the credit of the provider is used up: HTTP 402, or HTTP 429 with a quota, credit or
    billing word in what the provider said. Anything else that fails with 429 is a rate limit that passes."""
    return status == 402 or (status == 429 and _QUOTA_WORDS.search(message) is not None)


def is_too_long(status: int | None, message: str) -> bool:
    """Whether a failed request says the conversation does not fit the context window of the model: HTTP 413, or a 400 or 422 that says so."""
    return status == 413 or (status in (400, 422) and _TOO_LONG_WORDS.search(message) is not None)


async def request(
    endpoint: Endpoint,
    method: str,
    path: str,
    payload: dict[str, Any] | None,
    *,
    timeout: float,
    limit: int,
    headers: dict[str, str] | None = None,
) -> tuple[int, httpx.Headers, Any]:
    """One request; the answer's status, headers and JSON body (``None`` if it is not JSON). ``headers`` are sent besides
    the ones every request has.

    Raises :class:`ProviderError` when no answer came: an address that is refused or not valid is
    permanent, a failed connection or a network error may pass with another try.
    """
    headers = {"Accept": "application/json", **(headers or {})}
    if endpoint.api_key:
        if endpoint.key_header == X_API_KEY:
            headers["x-api-key"] = endpoint.api_key
        else:
            headers["Authorization"] = f"Bearer {endpoint.api_key}"
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    try:
        got = await guarded_exchange(
            method,
            endpoint.url(path),
            headers,
            body,
            timeout=timeout,
            limit=limit,
            allow_private=endpoint.allow_private,
        )
    except AddressRefusedError as error:
        raise ProviderError(str(error)) from error
    except ValueError as error:
        raise ProviderError("The address of the provider is not valid") from error
    except ConnectFailedError as error:
        raise ProviderError(str(error), transient=True) from error
    except httpx.TimeoutException as error:
        raise ProviderError("Timeout", transient=True) from error
    except httpx.HTTPError as error:
        raise ProviderError(
            f"The request failed ({type(error).__name__})", transient=True
        ) from error
    if got.truncated:
        raise ProviderError(
            "The answer of the provider is larger than the limit", status=got.status
        )
    try:
        parsed = json.loads(got.text)
    except ValueError:
        parsed = None
    return got.status, got.headers, parsed


async def _listed(endpoint: Endpoint, timeout: float) -> list[dict[str, Any]]:
    """The entries of the endpoint's ``/models``, checked to be ``{"data": [{"id": "..."}]}``.

    Raises :class:`NoModelListError` when it has no such list, :class:`IncompatibleError` when the answer is not of that shape, and
    :class:`ProviderError` otherwise.
    """
    status, headers, body = await request(
        endpoint, "GET", "models", None, timeout=timeout, limit=MODELS_LIMIT_BYTES
    )
    if status in (404, 405, 501):
        raise NoModelListError(f"HTTP {status}: the endpoint has no /models", status=status)
    if status != 200:
        raise status_error(status, body, headers)
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, list) or not all(
        isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"] for item in data
    ):
        raise IncompatibleError(
            'The answer of /models is not an OpenAI-compatible model list ({"data": [{"id": ...}]})',
            status=status,
        )
    return data


def _pairs(items: list[dict[str, Any]]) -> list[tuple[str, str]]:
    found: dict[str, str] = {}
    for item in items:
        label = item.get("name")
        found[item["id"]] = label if isinstance(label, str) else ""
    return list(found.items())


async def list_models(endpoint: Endpoint, *, timeout: float = 30.0) -> list[tuple[str, str]]:
    """``(id, label)`` of the models the endpoint lists at ``/models``.

    Raises :class:`NoModelListError` when it has no such list, :class:`IncompatibleError` when the
    answer is not ``{"data": [{"id": "..."}]}``, and :class:`ProviderError` otherwise.
    """
    return _pairs(await _listed(endpoint, timeout))


def _text_price(entry: dict[str, Any], side: str) -> float:
    """The price of one side (``input`` or ``output``) of the text of a model of the service's list, per million tokens; 0 when it states none or states
    something that is not a number (a boolean is not one)."""
    cost = entry.get("cost")
    text = cost.get("text") if isinstance(cost, dict) else None
    part = text.get(side) if isinstance(text, dict) else None
    price = part.get("price") if isinstance(part, dict) else None
    return price if isinstance(price, int | float) and not isinstance(price, bool) else 0


def is_priced_chat(entry: dict[str, Any]) -> bool:
    """Whether an entry of the service's model list is a chat model that has a price: ``type`` is ``chat`` and a text price above 0 is stated. What is not known to
    be priced is not kept: the list also holds embeddings, images, video and speech, and the free-tier chat models (price 0) answer 403 to every client but OpenCode
    itself, so they stay with the keyless provider (ADR-184, 5.5)."""
    return entry.get("type") == "chat" and (
        _text_price(entry, "input") > 0 or _text_price(entry, "output") > 0
    )


@dataclass(frozen=True)
class ZenModels:
    """The models of OpenCode's service this application offers, and the one the connection test asks (the cheapest one the service serves with chat
    completions itself)."""

    models: list[tuple[str, str]]
    cheapest: str


def _serves_chat(entry: dict[str, Any]) -> bool:
    api = entry.get("api")
    return isinstance(api, dict) and "chat-completions" in api


async def list_zen_models(*, timeout: float = 30.0) -> ZenModels:
    """The chat models with a price of the service's own list (``OPENCODE_ZEN_MODELS_URL``, asked without a key: the list is public, which the key would only
    narrow to what its workspace can use), ``(id, label)`` each, and the model for the test of the connection.

    The cheapest model is the one with the lowest text price (input plus output) among those the service serves with the OpenAI chat interface itself, else
    among all: the service translates the other families for this address, and the test of a key should not depend on that. Raises what :func:`list_models`
    raises and :class:`IncompatibleError` when the list holds no chat model with a price.
    """
    items = [
        i for i in await _listed(Endpoint(OPENCODE_ZEN_MODELS_URL), timeout) if is_priced_chat(i)
    ]
    if not items:
        raise IncompatibleError(
            "The list of the service lists no chat model with a price, so there is nothing to offer"
        )
    pool = [i for i in items if _serves_chat(i)] or items
    cheapest = min(
        pool, key=lambda i: (_text_price(i, "input") + _text_price(i, "output"), i["id"])
    )
    return ZenModels(models=_pairs(items), cheapest=cheapest["id"])


async def check_key(endpoint: Endpoint, *, timeout: float = 30.0) -> None:
    """OpenRouter only: whether the key is accepted (its ``/models`` is public, so it cannot tell)."""
    status, headers, body = await request(
        endpoint, "GET", "key", None, timeout=timeout, limit=COMPLETION_LIMIT_BYTES
    )
    if status != 200:
        raise status_error(status, body, headers)
    if not isinstance(body, dict) or not isinstance(body.get("data"), dict):
        raise IncompatibleError(
            "The answer to the key check is not the expected one", status=status
        )


async def probe_messages(endpoint: Endpoint, model: str, *, timeout: float) -> None:
    """Whether the endpoint answers the Anthropic Messages interface (ADR-184): one ``POST <base>/v1/messages`` with ``max_tokens`` 1,
    sent through the same guarded path as every provider call, the key in the form ``endpoint.key_header`` says.

    Raises :class:`ProviderError` when it does not; :class:`IncompatibleError` when it answers with something that is not a message.
    """
    payload = {"model": model, "max_tokens": 1, "messages": [{"role": "user", "content": "ping"}]}
    status, headers, body = await request(
        endpoint,
        "POST",
        "v1/messages",
        payload,
        timeout=timeout,
        limit=COMPLETION_LIMIT_BYTES,
        headers={"anthropic-version": ANTHROPIC_VERSION},
    )
    if status != 200:
        raise status_error(status, body, headers)
    if not (
        isinstance(body, dict)
        and body.get("type") == "message"
        and isinstance(body.get("content"), list)
    ):
        raise IncompatibleError(
            "The answer is not an Anthropic Messages answer (no content)", status=status
        )


async def probe_served(endpoint: Endpoint, path: str, *, timeout: float) -> int:
    """The status the endpoint gives a ``POST <base>/<path>`` with an empty object: a request that must fail validation, so that nothing is run and no token is
    spent. 404 and 405 say the path is not served; 400 and 422 say it is, with the key accepted; 401 and 403 say a route is there but the key form is not accepted.
    The answer's body is not read for anything: it can name a model or a key, and is never kept.

    Raises :class:`ProviderError` when no answer came.
    """
    status, _, _ = await request(
        endpoint,
        "POST",
        path,
        {},
        timeout=timeout,
        limit=COMPLETION_LIMIT_BYTES,
        headers={"anthropic-version": ANTHROPIC_VERSION},
    )
    return status


def _content(message: Any) -> str:
    """The text of an answer: a string, or the text parts of a list of content parts."""
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            part["text"]
            for part in content
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        )
    return ""


def _tool_calls(message: Any) -> tuple[ToolCall, ...]:
    """The ``tool_calls`` of an answer; entries without a name are left out, arguments sent as an
    object (some providers do) become JSON text."""
    calls = message.get("tool_calls") if isinstance(message, dict) else None
    found = []
    for number, call in enumerate(calls if isinstance(calls, list) else [], start=1):
        function = call.get("function") if isinstance(call, dict) else None
        name = function.get("name") if isinstance(function, dict) else None
        if not isinstance(name, str) or not name:
            continue
        arguments = function.get("arguments") if isinstance(function, dict) else None
        if not isinstance(arguments, str):
            arguments = json.dumps(arguments if arguments is not None else {}, ensure_ascii=False)
        ident = call.get("id")
        found.append(
            ToolCall(
                ident if isinstance(ident, str) and ident else f"call_{number}", name, arguments
            )
        )
    return tuple(found)


def _cached(usage: Any) -> int | None:
    """The cached prompt tokens as OpenAI-compatible endpoints report them (``prompt_tokens_details.cached_tokens``), as DeepSeek
    does (``prompt_cache_hit_tokens``) and as an Anthropic-style pass-through does (``cache_read_input_tokens``)."""
    if not isinstance(usage, dict):
        return None
    details = usage.get("prompt_tokens_details")
    for source, key in (
        (details, "cached_tokens"),
        (usage, "prompt_cache_hit_tokens"),
        (usage, "cache_read_input_tokens"),
    ):
        if (found := _count(source, key)) is not None:
            return found
    return None


def _count(usage: Any, key: str) -> int | None:
    value = usage.get(key) if isinstance(usage, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


async def complete(
    endpoint: Endpoint,
    model: str,
    messages: list[dict[str, Any]],
    *,
    temperature: float | None = None,
    max_tokens: int | None = None,
    timeout: float,
    limit: int = COMPLETION_LIMIT_BYTES,
    tools: list[dict[str, Any]] | None = None,
) -> Completion:
    """One chat completion (no streaming). ``tools``: OpenAI function tools the model may call; not
    sent when there are none. Raises :class:`ProviderError`."""
    payload: dict[str, Any] = {"model": model, "messages": messages, "stream": False}
    if tools:
        payload["tools"] = tools
    if temperature is not None:
        payload["temperature"] = temperature
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens
    status, headers, body = await request(
        endpoint, "POST", "chat/completions", payload, timeout=timeout, limit=limit
    )
    if status != 200:
        raise status_error(status, body, headers)
    if isinstance(body, dict) and body.get("error"):
        # some providers answer 200 and report the failure in the body
        code = body["error"].get("code") if isinstance(body["error"], dict) else None
        inner = code if isinstance(code, int) and 400 <= code <= 599 else 502
        raise status_error(inner, body, headers)
    choices = body.get("choices") if isinstance(body, dict) else None
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise IncompatibleError(
            "The answer is not an OpenAI-compatible chat completion (no choices)", status=status
        )
    choice = choices[0]
    finish = choice.get("finish_reason")
    usage = body.get("usage")
    return Completion(
        text=_content(choice.get("message")),
        finish_reason=finish if isinstance(finish, str) else None,
        prompt_tokens=_count(usage, "prompt_tokens"),
        completion_tokens=_count(usage, "completion_tokens"),
        total_tokens=_count(usage, "total_tokens"),
        status=status,
        tool_calls=_tool_calls(choice.get("message")) if tools else (),
        cached_tokens=_cached(usage),
    )
