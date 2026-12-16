"""Runs an HTTP node: one request, no redirects, bounded in time and size, and guarded against SSRF.

Before any connection the host name is resolved here and every address is checked; the request is
then sent to the checked address itself (the URL's host becomes the IP, the ``Host`` header and the
TLS server name stay the original), so the name cannot resolve to something else between the check
and the connection (DNS rebinding). Loopback, private, link-local, carrier-grade NAT and other
non-public addresses are refused unless ``http_allow_private_networks`` is on; unspecified,
multicast and cloud metadata addresses are refused always. Redirects are never followed (a 3xx
status is simply a status), proxies from the environment are ignored, and the response body is
read only up to a limit, uncompressed. ``guarded_stream`` is the same path for an answer that is
handed on in chunks, as the relay of model calls does (ADR-184).
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
import socket
import time
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

from openartifact.credentials.refs import SecretReferenceError, check_url_references
from openartifact.engine.context import ContextError, RunView, check_url_placement
from openartifact.engine.error_kinds import kind_for_http_status
from openartifact.engine.results import NodeResult, failed
from openartifact.graph.node_types import SettingError, parse_status_spec

TRUNCATED_MARK = "[response truncated]"
MAX_ADDRESSES = 4
#: Addresses that hand out the credentials of a cloud host; never reachable, whatever the settings.
METADATA_ADDRESSES = frozenset(
    ipaddress.ip_address(a)
    for a in (
        "169.254.169.254",  # AWS, GCP, Azure, OpenStack, ...
        "169.254.170.2",  # AWS ECS task credentials
        "100.100.100.200",  # Alibaba Cloud
        "168.63.129.16",  # Azure WireServer (a public address that hands out the VM's configuration)
        "fd00:ec2::254",  # AWS IPv6
        "fd20:ce::254",  # GCP IPv6
    )
)
#: IPv6 forms that carry an IPv4 address in their last 32 bits: judged by that address (SA-12). Mapped (``::ffff:a.b.c.d``) is
#: read by ``ipv4_mapped``; these are the others, deprecated or for translation, that the ``ipaddress`` module calls global.
_EMBEDDED_IPV4 = tuple(
    ipaddress.ip_network(n)
    for n in (
        "64:ff9b::/96",  # NAT64 (RFC 6052)
        "64:ff9b:1::/48",  # local NAT64 (RFC 8215)
        "::ffff:0:0:0/96",  # IPv4-translated (RFC 2765)
        "::/96",  # IPv4-compatible (deprecated, RFC 4291)
    )
)
_TOKEN = re.compile(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+")

logger = logging.getLogger(__name__)

#: Seconds before the second lookup after a temporary failure.
RESOLVE_RETRY_PAUSE = 0.5

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


class AddressRefusedError(Exception):
    """The address of the host is not one an HTTP node may call."""


class HostNotResolvedError(AddressRefusedError):
    """The name of the host could not be resolved (it may work a moment later; an address that is not allowed never does)."""


def address_problem(address: IPAddress, allow_private: bool) -> str | None:
    """Why ``address`` may not be called (``None``: it may)."""
    if address in METADATA_ADDRESSES:
        return "cloud metadata address"
    if isinstance(address, ipaddress.IPv6Address):
        if address.is_unspecified:
            return "unspecified or multicast address"
        # ::ffff:10.0.0.1, the NAT64 forms and the deprecated ones carry an IPv4 address: judge that one
        embedded = address.ipv4_mapped
        if embedded is None and any(address in network for network in _EMBEDDED_IPV4):
            embedded = ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
        if embedded is not None:
            return address_problem(embedded, allow_private)
        if (
            address.is_site_local and not allow_private
        ):  # fec0::/10, deprecated but still routed by some networks
            return "private network address"
    if address.is_unspecified or address.is_multicast:
        return "unspecified or multicast address"
    if not allow_private and not address.is_global:
        return "private network address"
    return None


async def _resolve(host: str, port: int) -> list[IPAddress]:
    """The addresses a name resolves to (numeric forms such as ``0x7f.1`` come out as the IP)."""
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    found: list[IPAddress] = []
    for info in infos:
        address = ipaddress.ip_address(str(info[4][0]).split("%", 1)[0])
        if address not in found:
            found.append(address)
    return found


def _host_name(host: str) -> str:
    """The host as a message names it. A password with an ``@`` in a connection URL is cut at the first one and the rest of it
    ends up in the host: a host with an ``@`` is never written out."""
    return f"'{host}'" if "@" not in host else "(not shown: it contains '@')"


def _resolution_failure(host: str, error: BaseException) -> str:
    """What the answer says about a failed lookup: the host and the kind of failure, nothing else."""
    if isinstance(error, socket.gaierror) and error.errno is not None:
        code = error.errno
        name = next(
            (n for n in dir(socket) if n.startswith("EAI_") and getattr(socket, n) == code),
            None,
        )
        detail = f"{name or 'error ' + str(code)}, {error.strerror}"
    else:
        detail = f"{type(error).__name__}, {error}"[:200]
    return f"The host name {_host_name(host)} could not be resolved (getaddrinfo: {detail})"


async def vetted_addresses(host: str, port: int, allow_private: bool) -> list[IPAddress]:
    """The addresses of ``host`` that may be called; raises :class:`AddressRefusedError` if any is not.

    One refused address refuses the host: a name that also points at an internal address is not
    trusted for the others. A lookup that fails only for now (``EAI_AGAIN``) is tried once more after a
    short pause; a final one (``EAI_NONAME``) is not. The failure is logged with the host and its kind.
    """
    attempt = 1
    while True:
        try:
            addresses = await _resolve(host, port)
            break
        except (OSError, ValueError) as error:
            message = _resolution_failure(host, error)
            temporary = isinstance(error, socket.gaierror) and error.errno == socket.EAI_AGAIN
            if temporary and attempt == 1:
                logger.warning("%s; trying once more", message, exc_info=error)
                attempt = 2
                await asyncio.sleep(RESOLVE_RETRY_PAUSE)
                continue
            logger.warning("%s (attempt %d)", message, attempt, exc_info=error)
            raise HostNotResolvedError(message) from error
    if not addresses:
        raise HostNotResolvedError(
            f"The host name {_host_name(host)} could not be resolved (no address)"
        )
    for address in addresses:
        problem = address_problem(address, allow_private)
        if problem:
            raise AddressRefusedError(f"The address is not allowed ({problem})")
    return addresses[:MAX_ADDRESSES]


def dot_segments_added(template: str, url: str) -> bool:
    """Whether filling in values gave the path of ``url`` a ``.`` or ``..`` segment the ``template`` does not have (N-05).

    A value is percent-encoded, so it cannot add a ``/``; but a value that is ``..`` as a whole is a segment of its own, and the
    HTTP client resolves it (``/items/..`` goes to ``/``): the value would climb out of the path the author wrote."""

    def count(text: str) -> int:
        try:
            path = urlsplit(text.strip()).path
        except ValueError:
            return 0
        return sum(1 for segment in path.split("/") if segment in (".", ".."))

    return count(url) > count(template)


def parse_headers(text: str) -> dict[str, str]:
    """``Name: value`` per line (empty lines are skipped); raises :class:`ValueError`."""
    headers: dict[str, str] = {}
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        name, colon, value = line.partition(":")
        name = name.strip()
        if not colon or not _TOKEN.fullmatch(name):
            raise ValueError(f"Header line {number} is not 'Name: value'")
        if name.lower() in ("host", "content-length", "transfer-encoding", "connection"):
            raise ValueError(f"The header '{name}' cannot be set")
        if any((ord(c) < 32 and c != "\t") or ord(c) == 127 for c in value):
            raise ValueError(f"Header line {number} has a control character")
        headers[name] = value.strip()
    return headers


def _url_parts(url: str) -> tuple[str, str, int]:
    """(scheme, host, port) of a valid http(s) URL without credentials; raises :class:`ValueError`."""
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https"):
        raise ValueError("Only http and https addresses are allowed")
    if not parts.hostname:
        raise ValueError("The address has no host")
    if parts.username is not None or parts.password is not None:
        raise ValueError("The address must not contain a user name or password")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return parts.scheme, parts.hostname, port


def _status_ok(status: int, spec: str) -> bool:
    return any(low <= status <= high for low, high in parse_status_spec(spec))


async def _read_capped_bytes(response: httpx.Response, limit: int) -> tuple[bytes, bool]:
    body = bytearray()
    cut = False
    async for chunk in response.aiter_raw():
        room = limit - len(body)
        body += chunk[: max(room, 0)]
        if len(chunk) > room:
            cut = True
            break
    return bytes(body), cut


async def _read_capped(response: httpx.Response, limit: int) -> tuple[str, bool]:
    body, cut = await _read_capped_bytes(response, limit)
    return body.decode("utf-8", errors="replace"), cut


async def run_http(
    config: dict[str, Any],
    *,
    response_limit_bytes: int,
    allow_private_networks: bool,
    secrets: Mapping[str, str] | None = None,
    view: RunView | None = None,
) -> NodeResult:
    """Send the request the node describes; pass when the status is an accepted one.

    ``secrets`` holds the values of the ``${secret:NAME}`` references in the URL, headers and body;
    ``view`` the run context the ``${node...}`` and ``${var...}`` references read. Both are put in
    here, and only here, in one pass (a replaced value is not scanned again): the URL after the
    substitution (percent-encoded values) is the one that is vetted for SSRF, and a reference before
    the path is refused. A reference that cannot be resolved fails the node.
    """
    values = secrets or {}
    view = view or RunView()
    url = str(config.get("url") or "").strip()
    if not url:
        return failed("The URL is empty", kind="invalid_input")
    started = time.monotonic()
    timeout = int(config.get("timeout_seconds") or 30)
    try:
        check_url_references(url)
        check_url_placement(url)
        template = url
        url = view.render(url, secrets=values, percent_encode=True)
        if dot_segments_added(template, url):
            return failed(
                "A value put into the path of the URL may not be '.' or '..'", kind="invalid_input"
            )
        scheme, host, port = _url_parts(url)
        headers = {
            name: view.render(value, secrets=values)
            for name, value in parse_headers(str(config.get("headers") or "")).items()
        }
        body = view.render(str(config.get("body") or ""), secrets=values)
        for name, value in headers.items():
            if any((ord(c) < 32 and c != "\t") or ord(c) == 127 for c in value):
                raise ValueError(f"The header '{name}' has a control character")
        accepted = str(config.get("success_status") or "200-299")
        parse_status_spec(accepted)
    except (ValueError, SettingError, SecretReferenceError) as error:
        return failed(
            str(error)
            if isinstance(error, SettingError | SecretReferenceError | ContextError)
            else _clean(error),
            kind="invalid_input",
        )
    try:
        async with asyncio.timeout(timeout):
            addresses = await vetted_addresses(host, port, allow_private_networks)
            return await _send(
                {**config, "body": body}, url, scheme, host, port, headers, accepted, addresses,
                timeout, response_limit_bytes, started,
            )  # fmt: skip
    except AddressRefusedError as error:
        return failed(str(error), kind="refused", duration=time.monotonic() - started)
    except TimeoutError:
        return failed(
            f"Timeout after {timeout} s", kind="timeout", duration=time.monotonic() - started
        )


def _clean(error: ValueError) -> str:
    """A message of this module's own checks; any other ValueError (a URL parser's) is not echoed."""
    text = str(error)
    own = ("Only http", "The address", "Header line", "The header")
    return text if text.startswith(own) else "The URL is not valid"


class ConnectFailedError(Exception):
    """None of the checked addresses of the host took the connection."""


class ConnectTimedOutError(ConnectFailedError):
    """No checked address of the host answered in time (a connection that is refused is the parent's case)."""


@dataclass(frozen=True)
class Exchange:
    """A response as far as it was read: status, headers and the body up to the limit."""

    status: int
    headers: httpx.Headers
    text: str
    truncated: bool
    #: The body as bytes, only when the caller asked for it (``raw=True``); then ``text`` is empty.
    body: bytes = b""


async def _exchange(
    method: str,
    url: str,
    scheme: str,
    host: str,
    port: int,
    headers: Mapping[str, str],
    body: bytes | None,
    addresses: list[IPAddress],
    timeout: float,
    limit: int,
    raw: bool = False,
) -> Exchange:
    """Send one request to the checked addresses of ``host``, one after the other until one connects.

    The connection goes to the address itself (``Host`` and the TLS server name stay the host's), no
    redirect is followed, no proxy of the environment is used, the body is read up to ``limit``.
    Raises :class:`ConnectFailedError` when no address connects and ``httpx.HTTPError`` for anything
    that goes wrong after that.
    """
    target = httpx.URL(url.strip())
    default_port = 443 if scheme == "https" else 80
    send_headers = {"Accept-Encoding": "identity", **headers}
    send_headers["Host"] = host if port == default_port else f"{host}:{port}"
    last_error = "The connection failed"
    for address in addresses:
        ip_url = target.copy_with(host=str(address))
        try:
            async with httpx.AsyncClient(
                follow_redirects=False,
                trust_env=False,
                timeout=httpx.Timeout(timeout),
            ) as client:
                request = client.build_request(
                    method,
                    ip_url,
                    headers=send_headers,
                    content=body or None,
                    extensions={"sni_hostname": host} if scheme == "https" else None,
                )
                response = await client.send(request, stream=True)
                try:
                    if raw:
                        data, cut = await _read_capped_bytes(response, limit)
                        text = ""
                    else:
                        data, (text, cut) = b"", await _read_capped(response, limit)
                finally:
                    await response.aclose()
        except (httpx.ConnectError, httpx.ConnectTimeout) as error:
            last_error = f"The connection failed ({type(error).__name__})"
            continue
        return Exchange(response.status_code, response.headers, text, cut, data)
    raise ConnectFailedError(last_error)


async def guarded_exchange(
    method: str,
    url: str,
    headers: Mapping[str, str],
    body: bytes | None,
    *,
    timeout: float,
    limit: int,
    allow_private: bool,
    raw: bool = False,
) -> Exchange:
    """One request with every check an HTTP node gets, for the parts of the application that call out
    themselves (the LLM providers): only http(s) without credentials in the address, every address of
    the host vetted (:func:`vetted_addresses`), the connection pinned to a vetted address, no redirect,
    no proxy, a capped body. ``raw=True`` keeps the body as bytes in ``Exchange.body`` (an archive), not as text.

    Raises ``ValueError`` (the address is not usable), :class:`AddressRefusedError`,
    :class:`ConnectFailedError` and ``httpx.HTTPError``; the caller bounds the time as a whole.
    """
    scheme, host, port = _url_parts(url)
    addresses = await vetted_addresses(host, port, allow_private)
    return await _exchange(
        method, url, scheme, host, port, headers, body, addresses, timeout, limit, raw
    )


@dataclass
class StreamedResponse:
    """The start of an answer that is read chunk by chunk: its status and headers are here, its body comes with :meth:`chunks`."""

    status: int
    headers: httpx.Headers
    _response: httpx.Response

    async def chunks(self) -> AsyncIterator[bytes]:
        """The body as it arrives (decoded when the provider compressed it in spite of ``Accept-Encoding: identity``), nothing buffered.

        Raises ``httpx.ReadTimeout`` when the provider is silent for longer than the idle time, and ``httpx.HTTPError`` when it goes away."""
        async for chunk in self._response.aiter_bytes():
            if chunk:
                yield chunk


@asynccontextmanager
async def guarded_stream(
    method: str,
    url: str,
    headers: Mapping[str, str],
    body: bytes | None,
    *,
    connect_timeout: float,
    idle_timeout: float,
    allow_private: bool,
) -> AsyncIterator[StreamedResponse]:
    """One request with the checks of :func:`guarded_exchange` (only http(s) without credentials in the address, every address of the
    host vetted, the connection pinned to a vetted address, no redirect, no proxy), the answer handed on in chunks instead of read
    whole (ADR-184: the relay of model calls). ``async with`` gives the status and the headers as soon as the provider has sent them.

    ``connect_timeout`` bounds the lookup of the host and the connection; ``idle_timeout`` is the longest silence of the provider between
    two chunks (a ping is a chunk), and also before the first. Leaving the block, by an exception or because the task was cancelled, closes
    the connection to the provider, so a client that went away does not leave a request running upstream.

    Raises ``ValueError`` (the address is not usable), :class:`AddressRefusedError`, :class:`ConnectFailedError` (:class:`ConnectTimedOutError`
    when no address answered in time) and ``httpx.HTTPError``; the body's chunks raise ``httpx.HTTPError`` as well.
    """
    scheme, host, port = _url_parts(url)
    try:
        async with asyncio.timeout(connect_timeout):
            addresses = await vetted_addresses(host, port, allow_private)
    except TimeoutError as error:
        raise ConnectTimedOutError(
            f"The host name {_host_name(host)} was not resolved within {connect_timeout:g} s"
        ) from error
    target = httpx.URL(url.strip())
    default_port = 443 if scheme == "https" else 80
    send_headers = {"Accept-Encoding": "identity", **headers}
    send_headers["Host"] = host if port == default_port else f"{host}:{port}"
    timeouts = httpx.Timeout(
        connect=connect_timeout, read=idle_timeout, write=idle_timeout, pool=connect_timeout
    )
    last_error = "The connection failed"
    timed_out = True
    for address in addresses:
        client = httpx.AsyncClient(follow_redirects=False, trust_env=False, timeout=timeouts)
        try:
            request = client.build_request(
                method,
                target.copy_with(host=str(address)),
                headers=send_headers,
                content=body or None,
                extensions={"sni_hostname": host} if scheme == "https" else None,
            )
            response = await client.send(request, stream=True)
        except (httpx.ConnectError, httpx.ConnectTimeout) as error:
            await client.aclose()
            last_error = f"The connection failed ({type(error).__name__})"
            timed_out = timed_out and isinstance(error, httpx.ConnectTimeout)
            continue
        except BaseException:
            await client.aclose()
            raise
        try:
            yield StreamedResponse(response.status_code, response.headers, response)
        finally:
            await response.aclose()
            await client.aclose()
        return
    if timed_out:
        raise ConnectTimedOutError(f"The connection did not answer within {connect_timeout:g} s")
    raise ConnectFailedError(last_error)


async def _send(
    config: dict[str, Any],
    url: str,
    scheme: str,
    host: str,
    port: int,
    headers: dict[str, str],
    accepted: str,
    addresses: list[IPAddress],
    timeout: int,
    limit: int,
    started: float,
) -> NodeResult:
    method = str(config.get("method") or "GET")
    body = str(config.get("body") or "")
    try:
        got = await _exchange(
            method, url, scheme, host, port, headers, body.encode("utf-8") if body else None,
            addresses, timeout, limit,
        )  # fmt: skip
    except ConnectFailedError as error:
        return failed(str(error), kind="unavailable", duration=time.monotonic() - started)
    except httpx.HTTPError as error:
        return failed(
            f"The request failed ({type(error).__name__})",
            kind="unavailable",
            duration=time.monotonic() - started,
        )
    ok = _status_ok(got.status, accepted)
    return NodeResult(
        "pass" if ok else "fail",
        output=f"{got.text}\n{TRUNCATED_MARK}" if got.truncated else got.text,
        reason=None if ok else f"HTTP {got.status} is not an accepted status ({accepted})",
        error_kind="" if ok else kind_for_http_status(got.status),
        data={
            "status": got.status,
            "content_type": got.headers.get("content-type"),
            "truncated": got.truncated,
        },
        duration=time.monotonic() - started,
    )
