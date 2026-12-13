"""The run tokens of the model relay: one owner, memory only (ADR-184, section 5.3; the manner of ADR-136 and ADR-094).

A token belongs to one run of an external coding agent. It is ``oar_`` and 256 bits of randomness; only its SHA-256 is kept, as the key
under which the record is found, so the memory of the process holds no value that could be sent to the relay. The record holds who the
token is for (execution and node), the frozen provider (its address, the header its key goes into, and the key itself, read once when
the node starts), the interface and the one model of the run, the deadline and the counters. It lives from :meth:`RelayTokens.open`
to :meth:`RelayTokens.close` (the ``finally`` of the node), or until it is revoked, or until the process ends; the key and the token are
masked in every log line while it lives.

The owner decides, and decides synchronously: whether a request may begin (requests in flight, per minute, per run), and whether a
token has been refused so often that it is revoked. It holds the numbers of the rules, never the rules' sizes: those are settings
(``relay/limits.py``) that the caller passes. Everything here runs in the one event loop of the application; nothing awaits.
"""

from __future__ import annotations

import asyncio
import hashlib
import math
import secrets
import time
from collections import deque
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass, field
from typing import NamedTuple
from urllib.parse import urlsplit

from openartifact.logging_config import masked_in_logs

TOKEN_PREFIX = "oar_"
#: The interfaces a token can be for, and the headers the provider's key goes into (ADR-184, section 5.1).
INTERFACES = ("openai_chat", "anthropic_messages")
KEY_HEADERS = ("bearer", "x-api-key")
#: A token that is refused this many times (an unknown path, a wrong interface, a wrong model) is revoked: a loop of refusals is not a CLI.
MAX_REFUSALS = 20
#: The minute of the rate limits, in seconds.
WINDOW_SECONDS = 60.0
UNENCRYPTED = "The upstream address uses http, which the provider does not allow: the key and every prompt would travel unencrypted"


class Refusal(NamedTuple):
    """Why a request may not begin: the status to answer, a sentence for the CLI and, for a rate, the whole seconds to wait."""

    status: int
    reason: str
    retry_after: int | None


@dataclass
class RelayCounters:
    """What a run used of the relay, for the detail of its step: requests (all that were let in), refusals, and the bytes of the request
    bodies and of the answers passed on."""

    requests: int = 0
    refused: int = 0
    bytes_in: int = 0
    bytes_out: int = 0

    def as_detail(self) -> dict[str, int]:
        return {
            "requests": self.requests,
            "refused": self.refused,
            "bytes_in": self.bytes_in,
            "bytes_out": self.bytes_out,
        }


@dataclass(eq=False)
class RelayRecord:
    """The record of one token. The key is in it and nowhere in its text form; the token is not in it at all."""

    execution_id: str
    node_id: str
    provider_id: str
    provider_name: str
    provider_kind: str
    interface: str
    upstream_base: str
    key_header: str
    key: str = field(repr=False)
    model: str
    allow_http: bool
    allow_private: bool
    #: On the owner's clock (``time.monotonic``): the moment from which the token is refused.
    deadline: float
    digest: str = field(repr=False)
    counters: RelayCounters = field(default_factory=RelayCounters)
    in_flight: int = 0
    #: Refusals that count towards a revocation.
    refusals: int = 0
    #: ``""`` while the token lives, then ``closed`` (the run ended) or ``revoked`` (too many refusals).
    ended: str = ""
    #: When the last security event for this token was written (the relay writes at most one a minute); ``None``: none yet.
    last_event: float | None = None
    window: deque[float] = field(default_factory=deque, repr=False)
    tasks: set[asyncio.Task[object]] = field(default_factory=set, repr=False)
    masking: ExitStack = field(default_factory=ExitStack, repr=False)


def _current_task() -> asyncio.Task[object] | None:
    try:
        return asyncio.current_task()
    except RuntimeError:  # called outside an event loop (a test of the owner alone)
        return None


def _check_base(base: str, allow_http: bool) -> str:
    """The upstream address as the relay uses it (no trailing slash); raises :class:`ValueError` for one it could not use."""
    text = base.strip()
    try:
        parts = urlsplit(text)
        parts.port  # noqa: B018 - the property raises for a port that is no number
    except ValueError as error:
        raise ValueError("The upstream address is not valid") from error
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("The upstream address must be an http or https address with a host")
    if parts.username is not None or parts.password is not None:
        raise ValueError("The upstream address must not contain a user name or password")
    if parts.query or parts.fragment:
        raise ValueError("The upstream address must not carry a query or a fragment")
    if parts.scheme == "http" and not allow_http:
        raise ValueError(UNENCRYPTED)
    return text.rstrip("/")


class RelayTokens:
    """All tokens of this process. ``clock`` is the time source (``time.monotonic``); a test passes its own."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._records: dict[str, RelayRecord] = {}
        #: Requests in flight over all tokens.
        self._in_flight = 0
        #: When the attempts with a token the relay does not know were made (the last minute).
        self._unknown: deque[float] = deque()

    def __len__(self) -> int:
        return len(self._records)

    def now(self) -> float:
        """The owner's clock, for the rules that live outside it (a security event at most once a minute for a token)."""
        return self._clock()

    @staticmethod
    def _digest(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()

    # ── the life of a token ──────────────────────────────────────────

    def open(
        self,
        *,
        execution_id: str,
        node_id: str,
        provider_id: str,
        provider_name: str,
        interface: str,
        upstream_base: str,
        key_header: str,
        key: str,
        model: str,
        lifetime_seconds: float,
        provider_kind: str = "",
        allow_http: bool = False,
        allow_private: bool = True,
    ) -> str:
        """A token for one run: this provider, this interface, this model, for ``lifetime_seconds`` (the job's time limit and a grace).

        ``key`` may be empty (a model server without a key: no credential is sent). ``allow_private`` is what the internal agents have
        for the same provider (every address but OpenRouter's, ADR-042). Raises :class:`ValueError`, naming what is wrong, and then
        leaves nothing behind. Returns the token: the only copy there is.
        """
        if interface not in INTERFACES:
            raise ValueError(f"Unknown interface '{interface}'")
        if key_header not in KEY_HEADERS:
            raise ValueError(f"Unknown key_header '{key_header}'")
        if not model:
            raise ValueError("The model of the run is empty")
        if lifetime_seconds <= 0:
            raise ValueError("The lifetime of a token must be positive")
        base = _check_base(upstream_base, allow_http)
        token = TOKEN_PREFIX + secrets.token_urlsafe(32)
        digest = self._digest(token)
        record = RelayRecord(
            execution_id=execution_id,
            node_id=node_id,
            provider_id=provider_id,
            provider_name=provider_name,
            provider_kind=provider_kind,
            interface=interface,
            upstream_base=base,
            key_header=key_header,
            key=key,
            model=model,
            allow_http=allow_http,
            allow_private=allow_private,
            deadline=self._clock() + lifetime_seconds,
            digest=digest,
        )
        record.masking.enter_context(masked_in_logs([token, key]))
        self._records[digest] = record
        return token

    def lookup(self, token: str) -> RelayRecord | None:
        """The record of ``token``, found by the hash of the exact text; ``None`` for anything else. An expired one is still found
        (the run's owner closes it and reads the counters); :meth:`expired` says whether to refuse it."""
        return self._records.get(self._digest(token))

    def expired(self, record: RelayRecord) -> bool:
        return self._clock() >= record.deadline

    def close(self, token: str) -> RelayCounters | None:
        """End the token (the run is over): its requests on their way are cancelled, its key is no longer masked. The counters, or
        ``None`` when the token is unknown or already closed (closing twice is no error)."""
        record = self.lookup(token)
        if record is None:
            return None
        self._end(record, "closed")
        return record.counters

    def close_all(self) -> None:
        """End every token (the relay stops, or a test ends)."""
        for record in list(self._records.values()):
            self._end(record, "closed")

    def counters(self, token: str) -> RelayCounters | None:
        record = self.lookup(token)
        return record.counters if record else None

    def _end(self, record: RelayRecord, how: str) -> None:
        if record.ended:
            return
        record.ended = how
        self._records.pop(record.digest, None)
        self._in_flight -= record.in_flight
        record.in_flight = 0
        current = _current_task()
        for task in list(record.tasks):
            if task is not current:
                task.cancel(f"relay token {how}")
        record.tasks.clear()
        record.masking.close()

    # ── what a request may do ────────────────────────────────────────

    def admit(
        self,
        record: RelayRecord,
        *,
        per_token_in_flight: int,
        total_in_flight: int,
        per_minute: int,
        per_run: int,
    ) -> Refusal | None:
        """Let a request begin, or say why not. A request that is let in takes a place, counts as a request of the run and of the
        minute, and gives the place back with :meth:`finish`. A refused one takes and counts nothing here (:meth:`refuse` counts it)."""
        now = self._clock()
        if record.counters.requests >= per_run:
            return Refusal(
                403, f"The request count of the run is used up ({per_run} requests)", None
            )
        while record.window and record.window[0] <= now - WINDOW_SECONDS:
            record.window.popleft()
        if len(record.window) >= per_minute:
            wait = max(1, math.ceil(record.window[0] + WINDOW_SECONDS - now))
            return Refusal(429, f"More than {per_minute} requests in a minute", wait)
        if record.in_flight >= per_token_in_flight:
            return Refusal(429, f"{per_token_in_flight} requests of the run are in flight", 1)
        if self._in_flight >= total_in_flight:
            return Refusal(429, f"{total_in_flight} requests of the relay are in flight", 1)
        record.window.append(now)
        record.counters.requests += 1
        record.in_flight += 1
        self._in_flight += 1
        task = _current_task()
        if task is not None:
            record.tasks.add(task)
        return None

    def finish(self, record: RelayRecord) -> None:
        """Give back the place of a request that :meth:`admit` let in (a token that has ended has none left)."""
        if record.ended or record.in_flight <= 0:
            return
        record.in_flight -= 1
        self._in_flight -= 1
        task = _current_task()
        if task is not None:
            record.tasks.discard(task)

    def refuse(self, record: RelayRecord, *, limit: int | None) -> bool:
        """Count a refused request. With a ``limit`` it also counts towards a revocation (an unknown path, a wrong interface or model,
        a body that is too large): the token that reaches it is revoked, its requests on their way are cancelled, and the answer is
        ``True``. ``limit=None`` only counts (a rate limit is no sign of a loop)."""
        if record.ended:
            return False
        record.counters.refused += 1
        if limit is None:
            return False
        record.refusals += 1
        if record.refusals >= limit:
            self._end(record, "revoked")
            return True
        return False

    def unknown_attempt(self, *, per_minute: int) -> Refusal | None:
        """Count a request with a token the relay does not know. More than ``per_minute`` of them in a minute, for the relay as a whole,
        are answered ``429`` without further ado (guessing a 256-bit token is no use, but it is not free either)."""
        now = self._clock()
        while self._unknown and self._unknown[0] <= now - WINDOW_SECONDS:
            self._unknown.popleft()
        if len(self._unknown) >= per_minute:
            wait = max(1, math.ceil(self._unknown[0] + WINDOW_SECONDS - now))
            return Refusal(429, "Too many requests with a token the relay does not know", wait)
        self._unknown.append(now)
        return None

    def count_in(self, record: RelayRecord, size: int) -> int:
        """Bytes of a request body let through; the sum of the run."""
        record.counters.bytes_in += size
        return record.counters.bytes_in

    def count_out(self, record: RelayRecord, size: int) -> int:
        """Bytes of an answer passed on; the sum of the run (the relay ends a stream that goes beyond the run's budget)."""
        record.counters.bytes_out += size
        return record.counters.bytes_out


#: The tokens of this process (ADR-094: one process for each data directory). The node of an external agent calls ``tokens.open(...)`` at
#: its start and ``tokens.close(token)`` in the ``finally`` that releases its branch.
registry = RelayTokens()
open = registry.open
close = registry.close
