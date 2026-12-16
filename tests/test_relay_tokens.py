"""The owner of the run tokens of the model relay (ADR-184, section 5.3): memory only, only the SHA-256 of a token is kept."""

from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import re
from collections.abc import Iterator
from typing import Any

import pytest

from openartifact.logging_config import _SensitiveFilter
from openartifact.relay.tokens import (
    MAX_REFUSALS,
    TOKEN_PREFIX,
    RelayRecord,
    RelayTokens,
)

KEY = "sk-provider-secret-0123456789"


class Clock:
    """A clock the test moves by hand."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def make(tokens: RelayTokens, **changes: Any) -> str:
    values: dict[str, Any] = {
        "execution_id": "11111111-aaaa-bbbb-cccc-000000000001",
        "node_id": "22222222-aaaa-bbbb-cccc-000000000002",
        "provider_id": "p1",
        "provider_name": "LiteLLM",
        "interface": "openai_chat",
        "upstream_base": "https://litellm.example/v1",
        "key_header": "bearer",
        "key": KEY,
        "model": "gpt-x",
        "lifetime_seconds": 600,
    }
    values.update(changes)
    return tokens.open(**values)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def tokens(clock: Clock) -> Iterator[RelayTokens]:
    registry = RelayTokens(clock=clock)
    yield registry
    registry.close_all()  # a test must not leave a value masked in the logs of the next one


# ── a token ──────────────────────────────────────────────────────────


def test_a_token_is_oar_and_256_bits_of_randomness(tokens: RelayTokens) -> None:
    first, second = make(tokens), make(tokens)
    for token in (first, second):
        assert token.startswith(TOKEN_PREFIX) and TOKEN_PREFIX == "oar_"
        # 256 bits as URL-safe base64 are 43 characters
        assert re.fullmatch(r"[A-Za-z0-9_-]{43}", token[len(TOKEN_PREFIX) :])
    assert first != second


def test_only_the_sha256_of_a_token_is_kept(tokens: RelayTokens) -> None:
    token = make(tokens)
    digest = hashlib.sha256(token.encode()).hexdigest()
    held = repr(vars(tokens))
    assert token not in held
    assert digest in held
    record = tokens.lookup(token)
    assert record is not None
    assert token not in repr(vars(record))


def test_a_lookup_goes_by_the_hash_and_finds_only_the_exact_token(tokens: RelayTokens) -> None:
    token = make(tokens)
    record = tokens.lookup(token)
    assert isinstance(record, RelayRecord)
    assert record.provider_name == "LiteLLM"
    assert record.model == "gpt-x"
    for wrong in (
        "",
        token[:-1],
        token + "x",
        token.upper(),
        f" {token}",
        token.removeprefix(TOKEN_PREFIX),
    ):
        assert tokens.lookup(wrong) is None, wrong


def test_the_record_keeps_what_the_relay_needs_and_never_shows_the_key(
    tokens: RelayTokens,
) -> None:
    token = make(
        tokens,
        provider_kind="openai_compatible",
        key_header="x-api-key",
        interface="anthropic_messages",
        upstream_base="https://litellm.example",
    )
    record = tokens.lookup(token)
    assert record is not None
    assert (record.execution_id, record.node_id) == (
        "11111111-aaaa-bbbb-cccc-000000000001",
        "22222222-aaaa-bbbb-cccc-000000000002",
    )
    assert (record.provider_id, record.provider_name, record.provider_kind) == (
        "p1",
        "LiteLLM",
        "openai_compatible",
    )
    assert (record.interface, record.key_header) == ("anthropic_messages", "x-api-key")
    assert record.upstream_base == "https://litellm.example"
    assert record.key == KEY  # the relay needs it to put it into the upstream request
    assert KEY not in repr(record) and KEY not in str(record)
    assert record.counters.as_detail() == {
        "requests": 0,
        "refused": 0,
        "bytes_in": 0,
        "bytes_out": 0,
    }


# ── what open refuses ────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"interface": "openai_responses"}, "interface"),
        ({"key_header": "cookie"}, "key_header"),
        ({"model": ""}, "model"),
        ({"lifetime_seconds": 0}, "lifetime"),
        ({"upstream_base": "litellm.example/v1"}, "http or https"),
        ({"upstream_base": "ftp://litellm.example/v1"}, "http or https"),
        ({"upstream_base": "https://user:pw@litellm.example/v1"}, "user name or password"),
        ({"upstream_base": "https://litellm.example/v1?x=1"}, "query"),
        ({"upstream_base": "https://litellm.example/v1#frag"}, "query"),
        ({"upstream_base": "http://litellm:4000/v1"}, "unencrypted"),
    ],
)
def test_open_refuses_what_the_relay_could_not_use(
    tokens: RelayTokens, changes: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        make(tokens, **changes)
    assert len(tokens) == 0  # nothing was left behind


def test_an_http_address_is_used_only_when_the_provider_allows_it(tokens: RelayTokens) -> None:
    token = make(tokens, upstream_base="http://litellm:4000/v1", allow_http=True)
    record = tokens.lookup(token)
    assert record is not None and record.allow_http is True


def test_a_provider_without_a_key_is_allowed(tokens: RelayTokens) -> None:
    record = tokens.lookup(make(tokens, key=""))
    assert record is not None and record.key == ""


# ── close, deadline ──────────────────────────────────────────────────


def test_close_ends_the_token_and_hands_back_the_counters(tokens: RelayTokens) -> None:
    token = make(tokens)
    record = tokens.lookup(token)
    assert record is not None
    tokens.count_in(record, 120)
    tokens.count_out(record, 4000)
    counters = tokens.close(token)
    assert counters is not None
    assert counters.as_detail() == {"requests": 0, "refused": 0, "bytes_in": 120, "bytes_out": 4000}
    assert tokens.lookup(token) is None
    assert len(tokens) == 0
    assert record.ended == "closed"


def test_closing_twice_or_an_unknown_token_is_not_an_error(tokens: RelayTokens) -> None:
    token = make(tokens)
    assert tokens.close(token) is not None
    assert tokens.close(token) is None
    assert tokens.close("oar_never-issued") is None


def test_a_token_expires_at_its_deadline_and_stays_known_until_it_is_closed(
    tokens: RelayTokens, clock: Clock
) -> None:
    token = make(tokens, lifetime_seconds=600)
    record = tokens.lookup(token)
    assert record is not None
    clock.now += 599
    assert tokens.expired(record) is False
    clock.now += 1
    assert tokens.expired(record) is True
    assert (
        tokens.lookup(token) is record
    )  # the owner of the run still closes it and reads the counters
    assert tokens.close(token) is not None


def test_two_tokens_count_on_their_own(tokens: RelayTokens) -> None:
    first, second = make(tokens), make(tokens, node_id="other")
    a, b = tokens.lookup(first), tokens.lookup(second)
    assert a is not None and b is not None
    tokens.count_out(a, 10)
    assert (a.counters.bytes_out, b.counters.bytes_out) == (10, 0)
    counters = tokens.counters(first)
    assert counters is not None and counters.bytes_out == 10
    assert tokens.counters("oar_unknown") is None


# ── a value of a run is masked in the logs while the token lives ─────


def _filtered(message: str) -> str:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.addFilter(_SensitiveFilter())
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger = logging.getLogger("openartifact.test_relay_tokens")
    logger.propagate = False
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    try:
        logger.info(message)
    finally:
        logger.removeHandler(handler)
    return stream.getvalue().strip()


def test_the_key_and_the_token_are_masked_in_every_log_line_until_close(
    tokens: RelayTokens,
) -> None:
    token = make(tokens)
    assert _filtered(f"seen {KEY} and {token}") == "seen *** and ***"
    tokens.close(token)
    assert _filtered(f"seen {KEY} and {token}") == f"seen {KEY} and {token}"


# ── refusals revoke ──────────────────────────────────────────────────


def test_a_token_that_is_refused_20_times_is_revoked(tokens: RelayTokens) -> None:
    assert MAX_REFUSALS == 20
    token = make(tokens)
    record = tokens.lookup(token)
    assert record is not None
    outcomes = [tokens.refuse(record, limit=MAX_REFUSALS) for _ in range(MAX_REFUSALS)]
    assert outcomes == [False] * (MAX_REFUSALS - 1) + [True]
    assert tokens.lookup(token) is None
    assert record.ended == "revoked"
    assert record.counters.refused == 20


def test_a_refusal_that_only_counts_never_revokes(tokens: RelayTokens) -> None:
    token = make(tokens)
    record = tokens.lookup(token)
    assert record is not None
    for _ in range(50):
        assert tokens.refuse(record, limit=None) is False
    assert tokens.lookup(token) is record
    assert record.counters.refused == 50


# ── admission: in flight, per minute, per run ────────────────────────

LIMITS: dict[str, int] = {
    "per_token_in_flight": 4,
    "total_in_flight": 16,
    "per_minute": 120,
    "per_run": 5000,
}


def test_4_requests_in_flight_for_a_token_and_the_fifth_waits(tokens: RelayTokens) -> None:
    record = tokens.lookup(make(tokens))
    assert record is not None
    for _ in range(4):
        assert tokens.admit(record, **LIMITS) is None
    refusal = tokens.admit(record, **LIMITS)
    assert refusal is not None
    assert (refusal.status, refusal.retry_after) == (429, 1)
    assert "in flight" in refusal.reason
    tokens.finish(record)
    assert tokens.admit(record, **LIMITS) is None  # one place was given back


def test_16_requests_in_flight_for_the_relay_as_a_whole(tokens: RelayTokens) -> None:
    records = [tokens.lookup(make(tokens, node_id=f"n{i}")) for i in range(5)]
    admitted = 0
    refusal = None
    for record in records:
        assert record is not None
        for _ in range(4):
            refusal = tokens.admit(record, **LIMITS)
            if refusal is not None:
                break
            admitted += 1
    assert admitted == 16
    assert refusal is not None and (refusal.status, refusal.retry_after) == (429, 1)
    assert "relay" in refusal.reason


def test_120_requests_a_minute_then_429_with_the_whole_seconds_to_wait(
    tokens: RelayTokens, clock: Clock
) -> None:
    record = tokens.lookup(make(tokens))
    assert record is not None
    limits = {**LIMITS, "per_minute": 3}
    for _ in range(3):
        assert tokens.admit(record, **limits) is None
        tokens.finish(record)
        clock.now += 10
    refusal = tokens.admit(record, **limits)
    assert refusal is not None and refusal.status == 429
    assert (
        refusal.retry_after == 30
    )  # the first of the three is 30 s old: it leaves the minute in 30 s
    clock.now += 30
    assert tokens.admit(record, **limits) is None


def test_5000_requests_for_a_run_then_403_for_good(tokens: RelayTokens, clock: Clock) -> None:
    record = tokens.lookup(make(tokens))
    assert record is not None
    limits = {**LIMITS, "per_run": 2}
    for _ in range(2):
        assert tokens.admit(record, **limits) is None
        tokens.finish(record)
        clock.now += 120  # the minute is no obstacle
    refusal = tokens.admit(record, **limits)
    assert refusal is not None
    assert (refusal.status, refusal.retry_after) == (403, None)
    assert "request count" in refusal.reason
    assert record.counters.requests == 2


def test_a_refused_admission_takes_no_place_and_counts_no_request(tokens: RelayTokens) -> None:
    record = tokens.lookup(make(tokens))
    assert record is not None
    limits = {**LIMITS, "per_token_in_flight": 1}
    assert tokens.admit(record, **limits) is None
    assert tokens.admit(record, **limits) is not None
    tokens.finish(record)
    assert record.in_flight == 0
    assert record.counters.requests == 1


def test_the_response_bytes_of_a_run_are_summed(tokens: RelayTokens) -> None:
    record = tokens.lookup(make(tokens))
    assert record is not None
    assert tokens.count_out(record, 100) == 100
    assert tokens.count_out(record, 50) == 150


def test_guessing_tokens_is_limited_for_the_relay_as_a_whole(
    tokens: RelayTokens, clock: Clock
) -> None:
    for _ in range(3):
        assert tokens.unknown_attempt(per_minute=3) is None
        clock.now += 1
    refusal = tokens.unknown_attempt(per_minute=3)
    assert refusal is not None and refusal.status == 429
    assert refusal.retry_after == 57  # the first of the three is 3 s old
    clock.now += 57
    assert tokens.unknown_attempt(per_minute=3) is None


# ── an end ends the requests that are on their way ───────────────────


async def test_closing_a_token_cancels_the_requests_that_are_on_its_way(
    tokens: RelayTokens,
) -> None:
    token = make(tokens)
    record = tokens.lookup(token)
    assert record is not None
    admitted = asyncio.Event()

    async def request() -> None:
        assert tokens.admit(record, **LIMITS) is None
        admitted.set()
        await asyncio.sleep(60)

    task = asyncio.create_task(request())
    await asyncio.wait_for(admitted.wait(), 5)
    tokens.close(token)
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 5)
    assert task.cancelled()
    assert record.in_flight == 0  # the count of the relay is given back too


async def test_revoking_cancels_the_requests_of_the_token_and_not_the_one_that_revoked_it(
    tokens: RelayTokens,
) -> None:
    record = tokens.lookup(make(tokens))
    assert record is not None
    admitted = asyncio.Event()

    async def other() -> None:
        assert tokens.admit(record, **LIMITS) is None
        admitted.set()
        await asyncio.sleep(60)

    waiting = asyncio.create_task(other())
    await asyncio.wait_for(admitted.wait(), 5)

    async def refusing() -> bool:
        # this request has been refused before: it is not among the ones on their way
        return tokens.refuse(record, limit=1)

    assert await asyncio.wait_for(refusing(), 5) is True
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(waiting, 5)


def test_close_all_ends_every_token(tokens: RelayTokens) -> None:
    first, second = make(tokens), make(tokens, node_id="other")
    tokens.close_all()
    assert tokens.lookup(first) is None and tokens.lookup(second) is None
    assert len(tokens) == 0
