"""The relay's ASGI application (ADR-184, section 5.3): the endpoint table, what is forwarded and what comes back.

Each test goes over a real Unix socket (a client library in front, a stand-in provider behind), so the bytes are the ones uvicorn parses.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from openartifact.relay.limits import RelayLimits
from tests.relay_support import (
    KEY,
    MODEL,
    SSE,
    Conn,
    Seen,
    StandInProvider,
    relay_harness,
    sse,
)

WAIT = 5.0


ANSWER = b'{"id": "chatcmpl-1"}'


async def echo(seen: Seen, conn: Conn) -> None:
    await conn.reply(200, {"content-type": "application/json"}, ANSWER)


async def until(condition: Callable[[], bool]) -> None:
    """Wait for a condition, not for a time: fails after WAIT seconds."""

    async def poll() -> None:
        while not condition():
            await asyncio.sleep(0.01)

    await asyncio.wait_for(poll(), WAIT)


# ── OpenAI chat completions ──────────────────────────────────────────


async def test_a_chat_completion_goes_to_the_providers_chat_completions_with_the_providers_key(
    tmp_path: Path,
) -> None:
    async with relay_harness(tmp_path, handler=echo) as h:
        token = h.token()
        payload = b'{"model":  "gpt-x", "messages": [{"role": "user", "content": "hi"}]}'
        got = await h.post("/v1/chat/completions", token, payload)
        assert got.status_code == 200
        assert got.content == ANSWER
        assert got.headers["content-type"] == "application/json"
        [seen] = h.provider.seen
    # the bytes as they came (the double space is the CLI's, not a re-encoding), to the stored base plus a fixed path
    assert (seen.method, seen.target, seen.body) == ("POST", "/v1/chat/completions", payload)
    assert (
        seen.headers["authorization"] == f"Bearer {KEY}"
    )  # the key of the provider, never the token
    assert token not in json.dumps(seen.headers)


async def test_the_key_goes_into_the_header_the_provider_says(tmp_path: Path) -> None:
    async with relay_harness(tmp_path, handler=echo) as h:
        token = h.token(key_header="x-api-key")
        await h.post("/v1/chat/completions", token)
        [seen] = h.provider.seen
    assert seen.headers["x-api-key"] == KEY
    assert (
        "authorization" not in seen.headers
    )  # the CLI's credential is dropped, none put in its place


async def test_a_provider_without_a_key_is_sent_no_credential_at_all(tmp_path: Path) -> None:
    async with relay_harness(tmp_path, handler=echo) as h:
        await h.post("/v1/chat/completions", h.token(key=""))
        [seen] = h.provider.seen
    assert "authorization" not in seen.headers and "x-api-key" not in seen.headers


async def test_the_models_list_is_answered_by_the_relay_with_the_one_model_of_the_run(
    tmp_path: Path,
) -> None:
    async with relay_harness(tmp_path, handler=echo) as h:
        got = await h.get("/v1/models", h.token())
        assert got.status_code == 200
        assert got.headers["content-type"] == "application/json"
        body = got.json()
        assert h.provider.seen == []  # the provider's own list is never shown, nor asked for
    assert body["object"] == "list"
    assert [entry["id"] for entry in body["data"]] == [MODEL]


async def test_a_stream_is_passed_on_chunk_by_chunk_with_nothing_buffered(tmp_path: Path) -> None:
    second_may_follow = asyncio.Event()

    async def stream(seen: Seen, conn: Conn) -> None:
        await conn.start(200, {"content-type": SSE})
        await conn.chunk(sse('{"n": 1}'))
        await second_may_follow.wait()  # sent only when the test already holds the first chunk
        await conn.chunk(sse("[DONE]"))
        await conn.end()

    async with relay_harness(tmp_path, handler=stream) as h:
        token = h.token()
        async with h.client.stream(
            "POST",
            "/v1/chat/completions",
            content=json.dumps({"model": MODEL, "stream": True}).encode(),
            headers={"authorization": f"Bearer {token}"},
        ) as got:
            assert got.status_code == 200
            assert got.headers["content-type"] == SSE
            chunks = got.aiter_bytes()
            assert await asyncio.wait_for(anext(chunks), WAIT) == sse('{"n": 1}')
            second_may_follow.set()
            rest = [c async for c in chunks]
        assert b"".join(rest) == sse("[DONE]")


async def test_the_providers_status_and_retry_headers_are_passed_and_nothing_else(
    tmp_path: Path,
) -> None:
    async def busy(seen: Seen, conn: Conn) -> None:
        await conn.reply(
            429,
            {
                "content-type": "application/json",
                "retry-after": "7",
                "x-should-retry": "true",
                "request-id": "req_123",
                "anthropic-ratelimit-requests-remaining": "0",
                "set-cookie": "session=abc",
                "server": "litellm",
                "x-litellm-version": "1.2.3",
                "location": "http://169.254.169.254/",
            },
            b'{"error": {"message": "slow down"}}',
        )

    async with relay_harness(tmp_path, handler=busy) as h:
        got = await h.post("/v1/chat/completions", h.token())
    assert got.status_code == 429
    assert got.content == b'{"error": {"message": "slow down"}}'  # an error body as it came
    passed = {k: v for k, v in got.headers.items() if k not in ("content-length", "date")}
    assert passed == {
        "content-type": "application/json",
        "retry-after": "7",
        "x-should-retry": "true",
        "request-id": "req_123",
        "anthropic-ratelimit-requests-remaining": "0",
    }


@pytest.mark.parametrize("form", ["plain", "json_escaped"])
async def test_the_providers_key_is_masked_in_an_error_body(tmp_path: Path, form: str) -> None:
    key = 'sk-"quoted"-secret-0123456789'
    shown = key if form == "plain" else json.dumps(key)[1:-1]

    async def leaks(seen: Seen, conn: Conn) -> None:
        body = f'{{"error": {{"message": "Incorrect API key provided: {shown}"}}}}'.encode()
        await conn.reply(401, {"content-type": "application/json"}, body)

    async with relay_harness(tmp_path, handler=leaks) as h:
        got = await h.post("/v1/chat/completions", h.token(key=key))
    assert got.status_code == 401
    assert got.content == b'{"error": {"message": "Incorrect API key provided: ***"}}'
    assert key not in got.text and shown not in got.text


async def test_an_error_body_that_is_too_large_to_be_checked_is_not_passed_on(
    tmp_path: Path,
) -> None:
    async def huge(seen: Seen, conn: Conn) -> None:
        await conn.reply(500, {"content-type": "text/html"}, b"x" * (2 * 1024 * 1024))

    async with relay_harness(tmp_path, handler=huge) as h:
        got = await h.post("/v1/chat/completions", h.token())
    assert got.status_code == 502
    assert got.json()["error"]["message"] == "The provider's error answer is too large to pass on"


# ── Anthropic messages ───────────────────────────────────────────────


async def test_a_message_goes_to_v1_messages_with_beta_kept_and_no_other_query(
    tmp_path: Path,
) -> None:
    async with relay_harness(tmp_path, handler=echo) as h:
        token = h.token("anthropic_messages")
        await h.post("/v1/messages?beta=true&evil=1&beta=false", token)
        await h.post("/v1/messages?evil=1", token)
        await h.post("/v1/messages?beta=false", token)
        await h.post("/v1/messages", token)
        targets = [seen.target for seen in h.provider.seen]
    assert targets == ["/v1/messages?beta=true", "/v1/messages", "/v1/messages", "/v1/messages"]


async def test_count_tokens_is_forwarded_without_a_query(tmp_path: Path) -> None:
    async with relay_harness(tmp_path, handler=echo) as h:
        await h.post("/v1/messages/count_tokens?beta=true", h.token("anthropic_messages"))
        [seen] = h.provider.seen
    assert (seen.method, seen.target) == ("POST", "/v1/messages/count_tokens")


async def test_the_anthropic_headers_are_forwarded_verbatim_and_the_key_is_set(
    tmp_path: Path,
) -> None:
    async with relay_harness(tmp_path, handler=echo) as h:
        await h.post(
            "/v1/messages",
            h.token("anthropic_messages"),
            headers={
                "anthropic-version": "2023-06-01",
                "anthropic-beta": "claude-code-20250219,interleaved-thinking-2025-05-14",
                "x-claude-code-session-id": "session-1",
                "x-opencode-session": "session-2",
                "accept": "text/event-stream",
            },
        )
        [seen] = h.provider.seen
    assert seen.headers["anthropic-version"] == "2023-06-01"
    assert seen.headers["anthropic-beta"] == "claude-code-20250219,interleaved-thinking-2025-05-14"
    assert seen.headers["x-claude-code-session-id"] == "session-1"
    assert seen.headers["x-opencode-session"] == "session-2"
    assert seen.headers["accept"] == "text/event-stream"
    assert seen.headers["x-api-key"] == KEY


#: The headers Claude Code 2.1.346 sent to a stand-in of the Messages API with ``ANTHROPIC_AUTH_TOKEN`` (tried 2026-12-14; the values are shortened).
CLAUDE_CODE_HEADERS = {
    "accept": "application/json",
    "content-type": "application/json",
    "user-agent": "claude-cli/2.1.346 (external, sdk-cli)",
    "x-claude-code-session-id": "6e940aed-a428-4eb3-bad0-acd1d3516230",
    "x-stainless-arch": "x64",
    "x-stainless-lang": "js",
    "x-stainless-os": "Linux",
    "x-stainless-package-version": "0.128.0",
    "x-stainless-retry-count": "0",
    "x-stainless-runtime": "node",
    "x-stainless-runtime-version": "v26.12.1",
    "x-stainless-timeout": "600",
    "anthropic-beta": "claude-code-20250219,interleaved-thinking-2025-05-14,context-management-2025-06-27,effort-2025-11-24",
    "anthropic-dangerous-direct-browser-access": "true",
    "anthropic-version": "2023-06-01",
    "x-app": "cli",
}


async def test_a_request_as_claude_code_sends_it_goes_upstream_with_the_providers_key_and_only_what_the_gateway_pages_ask_for(
    tmp_path: Path,
) -> None:
    async with relay_harness(tmp_path, handler=echo) as h:
        token = h.token("anthropic_messages")
        body = {"stream": True, "max_tokens": 64, "messages": [{"role": "user", "content": "hi"}]}
        got = await h.post("/v1/messages?beta=true", token, body, headers=CLAUDE_CODE_HEADERS)
        assert got.status_code == 200
        [seen] = h.provider.seen
    assert (seen.method, seen.target) == ("POST", "/v1/messages?beta=true")
    # forwarded as they came: the two headers a gateway must pass unchanged, and the id a gateway aggregates a session by
    for name in ("anthropic-version", "anthropic-beta", "x-claude-code-session-id", "accept"):
        assert seen.headers[name] == CLAUDE_CODE_HEADERS[name]
    # the provider's key in the header its record says, and the token the CLI held nowhere
    assert seen.headers["x-api-key"] == KEY and "authorization" not in seen.headers
    assert token not in json.dumps(seen.headers)
    # nothing else of the CLI's own goes on: not its client library's fingerprint, not its name
    assert not [name for name in seen.headers if name.startswith(("x-stainless", "x-app"))]
    assert "anthropic-dangerous-direct-browser-access" not in seen.headers
    assert not seen.headers["user-agent"].startswith("claude-cli")
    # and the body is the CLI's bytes with the stream it asked for
    assert json.loads(seen.body)["stream"] is True


async def test_a_message_stream_is_passed_event_by_event_with_the_headers_claude_code_reads_on_a_good_answer(
    tmp_path: Path,
) -> None:
    ping_held = asyncio.Event()

    async def stream(seen: Seen, conn: Conn) -> None:
        await conn.start(
            200,
            {
                "content-type": SSE,
                "request-id": "req_011",
                "anthropic-ratelimit-unified-5h-utilization": "0.25",
                "anthropic-ratelimit-unified-status": "allowed",
                "x-should-retry": "false",
                "set-cookie": "a=b",
                "x-litellm-call-id": "abc",
            },
        )
        await conn.chunk(sse('{"type": "message_start"}', "message_start"))
        await (
            ping_held.wait()
        )  # sent only when the test holds the first event: a way that buffers would stall here
        await conn.chunk(sse('{"type": "ping"}', "ping"))
        await conn.chunk(sse('{"type": "message_stop"}', "message_stop"))
        await conn.end()

    async with relay_harness(tmp_path, handler=stream) as h:
        token = h.token("anthropic_messages")
        async with h.client.stream(
            "POST",
            "/v1/messages?beta=true",
            content=json.dumps({"model": MODEL, "stream": True}).encode(),
            headers={"authorization": f"Bearer {token}"},
        ) as got:
            assert got.status_code == 200
            passed = {
                k: v for k, v in got.headers.items() if k not in ("transfer-encoding", "date")
            }
            events = got.aiter_bytes()
            assert await asyncio.wait_for(anext(events), WAIT) == sse(
                '{"type": "message_start"}', "message_start"
            )
            ping_held.set()
            rest = b"".join([c async for c in events])
    assert rest == sse('{"type": "ping"}', "ping") + sse('{"type": "message_stop"}', "message_stop")
    assert passed == {
        "content-type": SSE,
        "request-id": "req_011",
        "anthropic-ratelimit-unified-5h-utilization": "0.25",
        "anthropic-ratelimit-unified-status": "allowed",
        "x-should-retry": "false",
    }  # (the provider's cookie and its own headers stay with the relay)


async def test_a_rejection_of_a_capability_is_passed_with_its_status_and_its_own_words_for_claude_code_to_recognize(
    tmp_path: Path,
) -> None:
    """Claude Code retries a request without the part a provider rejected by matching the wording of the 400 (llm-gateway-protocol, "Automatic retry and error
    forwarding"), so the relay passes an error body as it came: only a key in it would be masked."""
    words = b'{"type":"error","error":{"type":"invalid_request_error","message":"context_management: Extra inputs are not permitted"}}'

    async def reject(seen: Seen, conn: Conn) -> None:
        await conn.reply(400, {"content-type": "application/json", "request-id": "req_9"}, words)

    async with relay_harness(tmp_path, handler=reject) as h:
        got = await h.post("/v1/messages?beta=true", h.token("anthropic_messages"))
    assert (got.status_code, got.content) == (400, words)
    assert got.headers["request-id"] == "req_9"


async def test_count_tokens_checks_the_model_sets_the_key_and_passes_the_answer(
    tmp_path: Path,
) -> None:
    async def counted(seen: Seen, conn: Conn) -> None:
        await conn.reply(200, {"content-type": "application/json"}, b'{"input_tokens": 42}')

    async with relay_harness(tmp_path, handler=counted) as h:
        token = h.token("anthropic_messages")
        other = await h.post(
            "/v1/messages/count_tokens?beta=true", token, {"model": "claude-haiku-5-5"}
        )
        assert (
            other.status_code == 400 and h.provider.seen == []
        )  # the model of the run only, here too
        got = await h.post(
            "/v1/messages/count_tokens?beta=true", token, headers=CLAUDE_CODE_HEADERS
        )
        [seen] = h.provider.seen
    assert (got.status_code, got.json()) == (200, {"input_tokens": 42})
    assert (seen.method, seen.target) == ("POST", "/v1/messages/count_tokens")
    assert seen.headers["x-api-key"] == KEY and seen.headers["anthropic-beta"].startswith(
        "claude-code"
    )


async def test_an_anthropic_error_is_shaped_like_an_anthropic_error(tmp_path: Path) -> None:
    async with relay_harness(tmp_path, handler=echo) as h:
        got = await h.post("/v1/messages", h.token("anthropic_messages"), b"not json")
    assert got.status_code == 400
    assert got.json() == {
        "type": "error",
        "error": {"type": "invalid_request_error", "message": "The body is not JSON"},
    }


async def test_an_openai_error_is_shaped_like_an_openai_error(tmp_path: Path) -> None:
    async with relay_harness(tmp_path, handler=echo) as h:
        got = await h.post("/v1/chat/completions", h.token(), b"not json")
    assert got.status_code == 400
    assert got.json() == {
        "error": {
            "message": "The body is not JSON",
            "type": "invalid_request_error",
            "param": None,
            "code": None,
        }
    }


# ── the paths ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("interface", "method", "path", "status"),
    [
        # the other interface's paths: 403
        ("openai_chat", "POST", "/v1/messages", 403),
        ("openai_chat", "POST", "/v1/messages/count_tokens", 403),
        ("anthropic_messages", "POST", "/v1/chat/completions", 403),
        # the Anthropic form of the list of models does not exist here, and neither does anything else: 404
        ("anthropic_messages", "GET", "/v1/models", 404),
        ("anthropic_messages", "HEAD", "/api/hello", 404),
        ("openai_chat", "GET", "/v1/chat/completions", 404),
        ("openai_chat", "PUT", "/v1/chat/completions", 404),
        ("openai_chat", "POST", "/v1/models", 404),
        ("openai_chat", "POST", "/v1/embeddings", 404),
        ("openai_chat", "POST", "/v1/completions", 404),
        ("openai_chat", "POST", "/chat/completions", 404),
        ("openai_chat", "POST", "/v1/chat/completions/", 404),
        ("anthropic_messages", "GET", "/v1/messages", 404),
        ("anthropic_messages", "POST", "/v1/messages/batches", 404),
        ("openai_chat", "POST", "/", 404),
    ],
)
async def test_the_table_has_these_paths_and_methods_and_nothing_else(
    tmp_path: Path, interface: str, method: str, path: str, status: int
) -> None:
    async with relay_harness(tmp_path, handler=echo) as h:
        token = h.token(interface)
        got = await h.client.request(
            method,
            path,
            content=json.dumps({"model": MODEL}).encode() if method in ("POST", "PUT") else None,
            headers={"authorization": f"Bearer {token}"},
        )
        assert h.provider.seen == []
    assert got.status_code == status


async def test_a_wrong_interface_names_the_interface_the_token_is_for(tmp_path: Path) -> None:
    async with relay_harness(tmp_path, handler=echo) as h:
        got = await h.post("/v1/messages", h.token())
    assert got.status_code == 403
    assert got.json()["error"]["message"] == (
        "This token is for the interface openai_chat; the path /v1/messages is of another one"
    )


# ── the body ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("interface", ["openai_chat", "anthropic_messages"])
async def test_another_model_is_a_400_that_names_both(tmp_path: Path, interface: str) -> None:
    path = "/v1/chat/completions" if interface == "openai_chat" else "/v1/messages"
    async with relay_harness(tmp_path, handler=echo) as h:
        got = await h.post(path, h.token(interface), {"model": "claude-haiku-9"})
        assert h.provider.seen == []
    assert got.status_code == 400
    message = got.json()["error"]["message"]
    assert message == 'The model "claude-haiku-9" is not the model of this run ("gpt-x")'


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (b"", "The body is not JSON"),
        (b"{not json", "The body is not JSON"),
        (b'["gpt-x"]', "The body is not a JSON object"),
        (b'{"messages": []}', 'The body names no model (the model of this run is "gpt-x")'),
        (b'{"model": 5}', 'The body names no model (the model of this run is "gpt-x")'),
        (b'{"model": null}', 'The body names no model (the model of this run is "gpt-x")'),
    ],
)
async def test_a_body_that_is_not_a_json_object_with_a_model_is_a_400(
    tmp_path: Path, body: bytes, message: str
) -> None:
    async with relay_harness(tmp_path, handler=echo) as h:
        got = await h.post("/v1/chat/completions", h.token(), body)
        assert h.provider.seen == []
    assert got.status_code == 400
    assert got.json()["error"]["message"] == message


async def test_a_model_name_the_cli_made_up_is_cut_and_cleaned_in_the_answer(
    tmp_path: Path,
) -> None:
    async with relay_harness(tmp_path, handler=echo) as h:
        name = "evil\r\nx-injected: 1\x00" + "z" * 300
        got = await h.post("/v1/chat/completions", h.token(), {"model": name})
    message = got.json()["error"]["message"]
    assert got.status_code == 400
    assert "\r" not in message and "\n" not in message and "\x00" not in message
    assert len(message) < 200
    assert 'is not the model of this run ("gpt-x")' in message


async def test_a_compressed_request_is_refused_with_415(tmp_path: Path) -> None:
    async with relay_harness(tmp_path, handler=echo) as h:
        token = h.token()
        for encoding in ("gzip", "identity", "br"):
            got = await h.post(
                "/v1/chat/completions", token, headers={"content-encoding": encoding}
            )
            assert got.status_code == 415, encoding
            assert got.json()["error"]["message"] == "A request with a Content-Encoding is refused"
        assert h.provider.seen == []


# ── what goes upstream ───────────────────────────────────────────────

ALLOWED_UPSTREAM = {
    "host",
    "accept",
    "accept-encoding",
    "connection",
    "content-length",
    "content-type",
    "authorization",
    "x-api-key",
    "anthropic-version",
    "anthropic-beta",
    "x-opencode-session",
    "x-claude-code-session-id",
    "user-agent",  # the HTTP client's own, as in every call of a provider; the CLI's is not forwarded
}


async def test_only_a_fixed_list_of_headers_goes_upstream(tmp_path: Path) -> None:
    async with relay_harness(tmp_path, handler=echo) as h:
        token = h.token()
        await h.post(
            "/v1/chat/completions",
            token,
            headers={
                "x-api-key": token,
                "cookie": "session=abc",
                "x-forwarded-for": "10.0.0.9",
                "forwarded": "for=10.0.0.9",
                "x-real-ip": "10.0.0.9",
                "origin": "http://evil.example",
                "referer": "http://evil.example/",
                "user-agent": "evil-agent/1",
                "x-litellm-key": "sk-other",
                "proxy-authorization": "Basic Zm9vOmJhcg==",
                "te": "trailers",
                "x-custom": "1",
                "accept-encoding": "gzip, br",
            },
        )
        [seen] = h.provider.seen
    assert set(seen.headers) <= ALLOWED_UPSTREAM, set(seen.headers) - ALLOWED_UPSTREAM
    assert seen.headers["accept-encoding"] == "identity"
    assert seen.headers["user-agent"].startswith("python-httpx/")  # not "evil-agent/1"
    # the connection goes to the provider's host: the host the CLI addressed (the relay) does not appear
    assert seen.headers["host"] == f"127.0.0.1:{h.provider.port}"
    assert seen.headers["authorization"] == f"Bearer {KEY}"


async def test_the_clis_credential_is_never_forwarded_in_either_header(tmp_path: Path) -> None:
    async with relay_harness(tmp_path, handler=echo) as h:
        token = h.token("anthropic_messages")
        await h.client.post(
            "/v1/messages",
            content=json.dumps({"model": MODEL}).encode(),
            headers={"x-api-key": token},  # Claude Code with ANTHROPIC_API_KEY
        )
        await h.post("/v1/messages", token)  # and with ANTHROPIC_AUTH_TOKEN
        assert len(h.provider.seen) == 2
        for seen in h.provider.seen:
            assert token not in json.dumps(seen.headers)
            assert seen.headers["x-api-key"] == KEY
            assert "authorization" not in seen.headers


# ── no provider, a provider that fails, a client that goes ───────────


async def test_a_provider_that_cannot_be_reached_is_a_502_in_the_shape_of_the_interface(
    tmp_path: Path,
) -> None:
    async with StandInProvider() as closed:
        dead = closed.url  # nothing listens on this port any more
    key = "sk-live-key-0123456789"
    async with relay_harness(tmp_path, handler=echo) as h:
        openai = await h.post("/v1/chat/completions", h.token(upstream_base=f"{dead}/v1", key=key))
        anthropic = await h.post(
            "/v1/messages", h.token("anthropic_messages", upstream_base=dead, key=key)
        )
    assert openai.status_code == 502
    assert openai.json()["error"] == {
        "message": "The provider could not be reached (The connection failed (ConnectError))",
        "type": "server_error",
        "param": None,
        "code": None,
    }
    assert key not in openai.text and key not in anthropic.text
    assert anthropic.status_code == 502
    assert anthropic.json() == {
        "type": "error",
        "error": {
            "type": "api_error",
            "message": "The provider could not be reached (The connection failed (ConnectError))",
        },
    }


async def test_an_address_that_is_not_allowed_is_a_502_and_is_never_called(
    tmp_path: Path,
) -> None:
    async with relay_harness(tmp_path, handler=echo) as h:
        got = await h.post(
            "/v1/chat/completions",
            h.token(upstream_base="http://169.254.169.254/v1"),
        )
    assert got.status_code == 502
    assert got.json()["error"]["message"] == (
        "The provider could not be reached (The address is not allowed (cloud metadata address))"
    )


async def test_a_private_address_is_not_called_when_the_provider_is_not_allowed_private(
    tmp_path: Path,
) -> None:
    async with relay_harness(tmp_path, handler=echo) as h:
        got = await h.post("/v1/chat/completions", h.token(allow_private=False))
        assert h.provider.seen == []
    assert got.status_code == 502
    assert "private network address" in got.json()["error"]["message"]


async def test_a_provider_that_does_not_answer_is_a_504(tmp_path: Path) -> None:
    async def silent(seen: Seen, conn: Conn) -> None:
        await conn.gone.wait()

    async with relay_harness(tmp_path, handler=silent, limits=RelayLimits(idle_seconds=0.3)) as h:
        got = await h.post("/v1/messages", h.token("anthropic_messages"))
        assert got.status_code == 504
        assert got.json() == {
            "type": "error",
            "error": {"type": "timeout_error", "message": "The provider did not answer in time"},
        }
        await asyncio.wait_for(h.provider.conns[0].gone.wait(), WAIT)  # and the relay let go


async def test_when_the_client_goes_the_request_to_the_provider_is_closed(tmp_path: Path) -> None:
    async def endless(seen: Seen, conn: Conn) -> None:
        await conn.start(200, {"content-type": SSE})
        await conn.chunk(sse("first"))
        await conn.gone.wait()

    async with relay_harness(tmp_path, handler=endless) as h:
        token = h.token()
        async with h.client.stream(
            "POST",
            "/v1/chat/completions",
            content=json.dumps({"model": MODEL}).encode(),
            headers={"authorization": f"Bearer {token}"},
        ) as got:
            assert await asyncio.wait_for(anext(got.aiter_bytes()), WAIT) == sse("first")
        await asyncio.wait_for(h.provider.conns[0].gone.wait(), WAIT)
        record = h.tokens.lookup(token)
        assert record is not None
        await until(lambda: record.in_flight == 0)  # the place was given back


async def test_a_stream_that_stalls_in_the_middle_is_a_dropped_connection(tmp_path: Path) -> None:
    async def stalls(seen: Seen, conn: Conn) -> None:
        await conn.start(200, {"content-type": SSE})
        await conn.chunk(sse("first"))
        await conn.gone.wait()

    async with relay_harness(tmp_path, handler=stalls, limits=RelayLimits(idle_seconds=0.3)) as h:
        async with h.client.stream(
            "POST",
            "/v1/chat/completions",
            content=json.dumps({"model": MODEL}).encode(),
            headers={"authorization": f"Bearer {h.token()}"},
        ) as got:
            chunks = got.aiter_bytes()
            assert await asyncio.wait_for(anext(chunks), WAIT) == sse("first")
            with pytest.raises(
                httpx.RemoteProtocolError
            ):  # not a clean end: the CLI must see that it broke
                await asyncio.wait_for(anext(chunks), WAIT)
        await asyncio.wait_for(h.provider.conns[0].gone.wait(), WAIT)


async def test_ending_the_run_ends_the_stream_and_the_request_to_the_provider(
    tmp_path: Path,
) -> None:
    async def endless(seen: Seen, conn: Conn) -> None:
        await conn.start(200, {"content-type": SSE})
        await conn.chunk(sse("first"))
        await conn.gone.wait()

    async with relay_harness(tmp_path, handler=endless) as h:
        token = h.token()
        async with h.client.stream(
            "POST",
            "/v1/chat/completions",
            content=json.dumps({"model": MODEL}).encode(),
            headers={"authorization": f"Bearer {token}"},
        ) as got:
            chunks = got.aiter_bytes()
            assert await asyncio.wait_for(anext(chunks), WAIT) == sse("first")
            counters = h.tokens.close(token)  # the node's finally
            assert counters is not None and counters.bytes_out == len(sse("first"))
            with pytest.raises(httpx.RemoteProtocolError):
                await asyncio.wait_for(anext(chunks), WAIT)
        await asyncio.wait_for(h.provider.conns[0].gone.wait(), WAIT)
        again = await h.post("/v1/chat/completions", token)
        assert again.status_code == 401  # the token is gone


async def test_ending_the_run_before_the_provider_answers_is_a_401_and_closes_the_request_upstream(
    tmp_path: Path,
) -> None:
    async def silent(seen: Seen, conn: Conn) -> None:
        await conn.gone.wait()

    async with relay_harness(tmp_path, handler=silent) as h:
        token = h.token()
        pending = asyncio.create_task(h.post("/v1/chat/completions", token))
        await until(
            lambda: len(h.provider.seen) == 1
        )  # the request is at the provider, which does not answer
        h.tokens.close(token)
        got = await asyncio.wait_for(pending, WAIT)
        assert got.status_code == 401
        assert got.json()["error"]["message"] == "The token of this run has ended"
        await asyncio.wait_for(h.provider.conns[0].gone.wait(), WAIT)


# ── the token ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("path", "anthropic"),
    [
        ("/v1/chat/completions", False),
        ("/v1/messages", True),
        ("/v1/messages/count_tokens", True),
        ("/v1/models", False),
        ("/nothing", False),
    ],
)
async def test_a_request_without_a_known_token_is_a_401_and_the_provider_is_not_asked(
    tmp_path: Path, path: str, anthropic: bool
) -> None:
    async with relay_harness(tmp_path, handler=echo) as h:
        for headers in (
            {},
            {"authorization": "Bearer oar_not-a-token"},
            {"authorization": "Basic Zm9vOmJhcg=="},
            {"x-api-key": "oar_not-a-token"},
            {"authorization": f"Bearer {KEY}"},
        ):
            got = await h.client.request("POST", path, content=b"{}", headers=headers)
            assert got.status_code == 401, headers
            assert got.json()["error"]["message"] == (
                "The relay needs the token of a run that is under way"
            )
            # no token says which interface: the shape follows the path
            assert (got.json().get("type") == "error") is anthropic
        assert h.provider.seen == []


async def test_a_token_after_its_deadline_is_a_401(tmp_path: Path) -> None:
    async with relay_harness(tmp_path, handler=echo) as h:
        token = h.token(lifetime_seconds=600)
        assert (await h.post("/v1/chat/completions", token)).status_code == 200
        h.clock.now += 600
        got = await h.post("/v1/chat/completions", token)
        assert got.status_code == 401
        assert got.json()["error"]["message"] == "The token of this run has expired"
        assert len(h.provider.seen) == 1


# ── what is logged and counted ───────────────────────────────────────


async def test_one_info_line_for_a_request_without_body_header_key_or_token(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    payload = json.dumps(
        {"model": MODEL, "messages": [{"role": "user", "content": "PROMPT-TEXT-MARK"}]}
    ).encode()
    async with relay_harness(tmp_path, handler=echo) as h:
        token = h.token()
        with caplog.at_level(logging.DEBUG):
            await h.post(
                "/v1/chat/completions",
                token,
                payload,
                headers={"cookie": "COOKIE-MARK", "x-custom": "HEADER-MARK"},
            )
            await until(lambda: any(r.name == "openartifact.relay" for r in caplog.records))
    lines = [r for r in caplog.records if r.name == "openartifact.relay"]
    assert [r.levelno for r in lines] == [logging.INFO]
    text = lines[0].getMessage()
    assert text.startswith("relay exec=11111111 node=22222222 provider=LiteLLM ")
    assert " interface=openai_chat model=gpt-x status=200 ms=" in text
    assert text.endswith(f" in={len(payload)} out={len(ANSWER)}")
    everything = "\n".join(r.getMessage() for r in caplog.records)
    for secret in (KEY, token, "PROMPT-TEXT-MARK", "COOKIE-MARK", "HEADER-MARK", "authorization"):
        assert secret not in everything, secret
    # uvicorn's own access line is off: the line above is the only one of the request
    assert not [r for r in caplog.records if r.name == "uvicorn.access"]


async def test_a_refused_request_has_its_line_too_with_the_status(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async with relay_harness(tmp_path, handler=echo) as h:
        with caplog.at_level(logging.INFO):
            await h.post("/v1/chat/completions", h.token(), {"model": "other"})
            await until(lambda: any(r.name == "openartifact.relay" for r in caplog.records))
    [line] = [r.getMessage() for r in caplog.records if r.name == "openartifact.relay"]
    assert (
        "status=400" in line and "model=gpt-x" in line
    )  # the run's model, not the name the CLI made up
    assert "other" not in line


async def test_the_counters_say_what_the_run_used(tmp_path: Path) -> None:
    payload = json.dumps(
        {"model": MODEL, "messages": [{"role": "user", "content": "x" * 50}]}
    ).encode()
    async with relay_harness(tmp_path, handler=echo) as h:
        token = h.token()
        for _ in range(3):
            await h.post("/v1/chat/completions", token, payload)
        await h.post("/v1/chat/completions", token, {"model": "other"})  # refused for its model
        models = await h.get("/v1/models", token)
        counters = h.tokens.counters(token)
    assert counters is not None
    assert counters.as_detail() == {
        "requests": 5,  # the three, the one refused after it was let in, and the list
        "refused": 1,
        "bytes_in": 3 * len(payload),  # the bodies that were forwarded
        "bytes_out": 3 * len(ANSWER)
        + len(models.content),  # the answers passed on, the list included
    }
