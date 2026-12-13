"""What a compromised CLI can try against the relay (ADR-184, section 6.2): one test for each row of that table.

The CLI of a job is the attacker here: it holds the token of its run and nothing else, and it can send any bytes to the socket.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import MutableMapping
from pathlib import Path
from typing import Any

import pytest

from openartifact.relay.limits import RelayLimits
from tests.relay_support import (
    KEY,
    MODEL,
    SSE,
    Conn,
    Seen,
    raw_request,
    relay_harness,
    sse,
)

WAIT = 5.0


async def ok(seen: Seen, conn: Conn) -> None:
    await conn.reply(200, {"content-type": "application/json"}, b'{"ok": true}')


def request_bytes(method: str, target: str, token: str, body: bytes = b"") -> bytes:
    return (
        f"{method} {target} HTTP/1.1\r\nHost: relay\r\nAuthorization: Bearer {token}\r\n"
        f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n"
    ).encode() + body


# ── row 1: another path ──────────────────────────────────────────────


async def test_row_1_another_path_is_a_404_and_never_reaches_the_provider(tmp_path: Path) -> None:
    body = json.dumps({"model": MODEL}).encode()
    async with relay_harness(tmp_path, handler=ok, limits=RelayLimits(max_refusals=1000)) as h:
        token = h.token()
        attempts = [
            ("POST", "/key/generate"),  # LiteLLM's management paths
            ("POST", "/user/new"),
            ("GET", "/key/info"),
            ("POST", "/v1/../key/generate"),
            ("POST", "/v1/chat/completions/.."),
            ("POST", "//v1/chat/completions"),
            ("POST", "/v1//chat/completions"),
            ("POST", "/v1/chat%2Fcompletions"),  # encoded, so not the path the table has
            ("POST", "/v1/chat/%63ompletions"),
            ("POST", "/v1/chat/completions%00"),
            ("POST", "/V1/chat/completions"),
            ("POST", "http://litellm:4000/v1/chat/completions"),  # an absolute URL
            ("POST", "http://127.0.0.1/v1/chat/completions"),
            ("CONNECT", "litellm:4000"),
        ]
        for method, target in attempts:
            status, _, answer = await raw_request(
                h.path, request_bytes(method, target, token, body)
            )
            assert status == 404, (method, target, status)
            assert json.loads(answer)["error"]["message"] == "Not found"
        # the Anthropic form of the list of models does not exist either
        other = h.token("anthropic_messages")
        status, _, _ = await raw_request(h.path, request_bytes("GET", "/v1/models", other))
        assert status == 404
        assert h.provider.seen == []


# ── row 2: another model, the other interface ────────────────────────


async def test_row_2_another_model_is_a_400_and_the_other_interface_a_403(tmp_path: Path) -> None:
    async with relay_harness(tmp_path, handler=ok) as h:
        openai, anthropic = h.token(), h.token("anthropic_messages", node_id="b")
        assert (await h.post("/v1/chat/completions", openai, {"model": "gpt-9"})).status_code == 400
        assert (await h.post("/v1/messages", anthropic, {"model": "claude-9"})).status_code == 400
        assert (await h.post("/v1/messages", openai)).status_code == 403
        assert (await h.post("/v1/messages/count_tokens", openai)).status_code == 403
        assert (await h.post("/v1/chat/completions", anthropic)).status_code == 403
        assert h.provider.seen == []


# ── row 3: a body of 1 GiB, many streams, a slow body ────────────────


async def test_row_3_a_body_of_1_gib_is_a_413_before_it_is_read(tmp_path: Path) -> None:
    async with relay_harness(tmp_path, handler=ok) as h:  # the default limit: 32 MiB
        request = (
            f"POST /v1/chat/completions HTTP/1.1\r\nHost: relay\r\nAuthorization: Bearer {h.token()}\r\n"
            f"Content-Type: application/json\r\nContent-Length: {1024**3}\r\n\r\n"
        ).encode()  # the headers only: the body is never sent, and the answer does not wait for it
        status, headers, answer = await raw_request(h.path, request)
        assert status == 413
        assert headers["connection"] == "close"
        assert (
            json.loads(answer)["error"]["message"]
            == f"The body is larger than {32 * 1024 * 1024} bytes"
        )
        assert h.provider.seen == []


async def test_row_3_many_parallel_streams_run_into_the_in_flight_limit(tmp_path: Path) -> None:
    release = asyncio.Event()

    async def held(seen: Seen, conn: Conn) -> None:
        await conn.start(200, {"content-type": SSE})
        await conn.chunk(sse("first"))
        await release.wait()
        await conn.end()

    async with relay_harness(tmp_path, handler=held) as h:  # the default: 4 for a token
        token = h.token()
        contexts = []
        for _ in range(4):
            context = h.client.stream(
                "POST",
                "/v1/chat/completions",
                content=json.dumps({"model": MODEL}).encode(),
                headers={"authorization": f"Bearer {token}"},
            )
            got = await context.__aenter__()
            chunks = got.aiter_bytes()
            assert await asyncio.wait_for(anext(chunks), WAIT) == sse("first")
            h.kept.append(chunks)
            contexts.append(context)
        fifth = await h.post("/v1/chat/completions", token)
        assert fifth.status_code == 429
        release.set()
        for context in contexts:
            await context.__aexit__(None, None, None)


async def test_row_3_a_slow_body_runs_into_the_idle_limit(tmp_path: Path) -> None:
    async with relay_harness(tmp_path, handler=ok, limits=RelayLimits(idle_seconds=0.3)) as h:
        head = request_bytes("POST", "/v1/chat/completions", h.token(), b"x" * 100)
        status, _, _ = await raw_request(h.path, head[:-90])  # ten bytes of the body, then silence
        assert status == 408
        assert h.provider.seen == []


async def test_row_3_a_token_that_is_refused_20_times_is_revoked(tmp_path: Path) -> None:
    async with relay_harness(tmp_path, handler=ok) as h:  # the default: 20
        token = h.token()
        statuses = [(await h.get("/v1/nothing", token)).status_code for _ in range(21)]
        assert statuses == [404] * 20 + [401]
        assert (await h.post("/v1/chat/completions", token)).status_code == 401
        assert h.provider.seen == []


# ── row 4: guessing a token ──────────────────────────────────────────


async def test_row_4_a_wrong_token_is_a_401_and_guessing_is_limited_for_the_whole_relay(
    tmp_path: Path,
) -> None:
    async with relay_harness(tmp_path, handler=ok) as h:  # the default: 120 unknown tokens a minute
        token = h.token()
        assert len(token) == len("oar_") + 43  # 256 bits
        near = [
            token[:-1],
            token[:-1] + ("A" if token[-1] != "A" else "B"),
            token + "A",
            token.swapcase(),
        ]
        for guess in near:
            got = await h.client.post(
                "/v1/chat/completions",
                content=b"{}",
                headers={"authorization": f"Bearer {guess}"},
            )
            assert got.status_code == 401, guess
        statuses = []
        for number in range(130):
            got = await h.client.post(
                "/v1/chat/completions",
                content=b"{}",
                headers={"authorization": f"Bearer oar_guess{number}"},
            )
            statuses.append(got.status_code)
        # 120 attempts in the minute are answered, the rest are turned away at once
        assert statuses.count(401) == 120 - len(near) and statuses.count(429) == 130 - (
            120 - len(near)
        )
        assert h.provider.seen == []


# ── row 5: smuggling ─────────────────────────────────────────────────


async def test_row_5_a_body_stays_a_body_and_is_never_read_as_a_second_request(
    tmp_path: Path,
) -> None:
    hidden = "POST /key/generate HTTP/1.1\r\nHost: litellm\r\n\r\n"
    body = json.dumps(
        {"model": MODEL, "note": hidden}
    ).encode()  # the line breaks are escaped: JSON
    async with relay_harness(tmp_path, handler=ok) as h:
        got = await h.post("/v1/chat/completions", h.token(), body)
        assert got.status_code == 200
        assert [(seen.method, seen.path) for seen in h.provider.seen] == [
            ("POST", "/v1/chat/completions")
        ]
        assert h.provider.seen[0].body == body


async def test_row_5_two_requests_in_one_write_are_two_requests_of_the_table(
    tmp_path: Path,
) -> None:
    async with relay_harness(tmp_path, handler=ok) as h:
        token = h.token()
        body = json.dumps({"model": MODEL}).encode()
        reader, writer = await asyncio.open_unix_connection(str(h.path))
        writer.write(
            request_bytes("POST", "/v1/chat/completions", token, body)
            + request_bytes("POST", "/key/generate", token, body)
        )
        await writer.drain()
        answers = b""
        while answers.count(b"HTTP/1.1 ") < 2:
            answers += await asyncio.wait_for(reader.read(65536), WAIT)
        writer.close()
        assert answers.index(b"HTTP/1.1 200") < answers.index(b"HTTP/1.1 404")
        assert [seen.path for seen in h.provider.seen] == ["/v1/chat/completions"]


@pytest.mark.parametrize(
    "extra",
    [
        # both a length and a chunked encoding: the classic way to make two parsers disagree where a request ends
        b"Content-Length: 4\r\nTransfer-Encoding: chunked\r\n",
        b"Transfer-Encoding: chunked\r\nTransfer-Encoding: identity\r\n",
        b"Content-Length: 4\r\nContent-Length: 40\r\n",
        b"X-Bad: a\x00b\r\n",  # a NUL in a value
        b"X-Bad: a\rb\r\n",  # a bare carriage return in a value
        b"Bad Name: x\r\n",  # a space in a name
    ],
)
async def test_row_5_a_request_that_two_parsers_could_read_differently_is_refused_by_the_parser(
    tmp_path: Path, extra: bytes
) -> None:
    async with relay_harness(tmp_path, handler=ok) as h:
        request = (
            (
                f"POST /v1/chat/completions HTTP/1.1\r\nHost: relay\r\nAuthorization: Bearer {h.token()}\r\n"
            ).encode()
            + extra
            + b"\r\n4\r\nabcd\r\n0\r\n\r\n"
        )
        status, _, _ = await raw_request(h.path, request)
        assert status == 400
        assert h.provider.seen == []


async def test_row_5_a_header_value_with_a_line_break_is_refused_by_the_relay_itself(
    tmp_path: Path,
) -> None:
    # the parser would refuse such a value before it got here; this is the second line of defence, tried with the application called directly
    async with relay_harness(tmp_path, handler=ok) as h:
        token = h.token("anthropic_messages")
        body = json.dumps({"model": MODEL}).encode()
        sent: list[dict[str, Any]] = []

        async def receive() -> MutableMapping[str, Any]:
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(message: MutableMapping[str, Any]) -> None:
            sent.append(dict(message))

        for name in (b"anthropic-beta", b"anthropic-version", b"x-opencode-session", b"accept"):
            scope = {
                "type": "http",
                "method": "POST",
                "path": "/v1/messages",
                "raw_path": b"/v1/messages",
                "query_string": b"",
                "headers": [
                    (b"authorization", f"Bearer {token}".encode()),
                    (name, b"1\r\nx-evil: injected"),
                ],
            }
            sent.clear()
            await h.app(scope, receive, send)
            assert sent[0]["status"] == 400, name
            message = json.loads(sent[1]["body"])["error"]["message"]
            assert message == f"The header '{name.decode()}' has a control character"
        assert h.provider.seen == []


# ── row 6: use after the run ─────────────────────────────────────────


async def test_row_6_after_the_run_the_token_is_worth_nothing(tmp_path: Path) -> None:
    # that the socket exists in no other container is the deployment's part (increment 3); the token's part is here
    async with relay_harness(tmp_path, handler=ok) as h:
        token = h.token()
        assert (await h.post("/v1/chat/completions", token)).status_code == 200
        h.tokens.close(token)
        for path in ("/v1/chat/completions", "/v1/messages"):
            assert (await h.post(path, token)).status_code == 401
        assert (await h.get("/v1/models", token)).status_code == 401
        assert len(h.provider.seen) == 1


# ── row 7: spending on the model of the run ──────────────────────────


async def test_row_7_spending_on_the_model_of_the_run_is_possible_and_bounded_by_the_run(
    tmp_path: Path,
) -> None:
    async with relay_harness(tmp_path, handler=ok, limits=RelayLimits(per_run=3)) as h:
        token = h.token()
        statuses = [(await h.post("/v1/chat/completions", token)).status_code for _ in range(5)]
        assert statuses == [
            200,
            200,
            200,
            403,
            403,
        ]  # what is allowed is the run's budget, nothing beyond it
        assert [seen.path for seen in h.provider.seen] == ["/v1/chat/completions"] * 3


# ── row 8: the provider's key ────────────────────────────────────────


async def test_row_8_the_providers_key_reaches_the_cli_in_no_answer_and_no_log(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async def echoes_the_request(seen: Seen, conn: Conn) -> None:
        # a provider that answers a request it dislikes with what it was sent, headers included (and a header of its own with the key)
        body = json.dumps({"error": {"message": "bad request", "received": seen.headers}})
        await conn.reply(400, {"content-type": "application/json", "x-echo": KEY}, body.encode())

    async with relay_harness(tmp_path, handler=echoes_the_request) as h:
        with caplog.at_level(
            logging.DEBUG, logger="openartifact"
        ):  # the application's lines, at their most talkative
            token = h.token()
            answers = [
                await h.post("/v1/chat/completions", token),  # the provider's own error
                await h.post("/v1/chat/completions", token, {"model": "other"}),  # the relay's
                await h.post("/v1/messages", token),
                await h.get("/v1/models", token),
                await h.get("/v1/nothing", token),
            ]
            dead = h.token(upstream_base="http://127.0.0.1:9/v1")  # nobody listens: a 502
            answers.append(await h.post("/v1/chat/completions", dead))
    assert (
        answers[0].status_code == 400 and "***" in answers[0].text
    )  # the echo is there, the key is not
    for got in answers:
        assert KEY not in got.text, got.status_code
        assert KEY not in json.dumps(dict(got.headers)), got.status_code
        assert token not in got.text
    assert KEY not in caplog.text and token not in caplog.text


# ── row 9: the application behind it ─────────────────────────────────


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/health",
        "/api/system",
        "/api/agents",
        "/api/providers",
        "/api/v1/executions",
        "/api/docs",
        "/openapi.json",
        "/mcp",
        "/events",
        "/static/js/app.js",
        "/login",
    ],
)
async def test_row_9_the_ui_and_the_api_of_the_application_are_not_on_the_socket(
    tmp_path: Path, path: str
) -> None:
    async with relay_harness(tmp_path, handler=ok) as h:
        token = h.token()
        # without a token: refused as any request without one, no page, no redirect to a sign-in
        without = await h.client.get(path)
        assert without.status_code == 401
        assert (
            without.json()["error"]["message"]
            == "The relay needs the token of a run that is under way"
        )
        # with the token of a run: the path is not in the table
        with_token = await h.get(path, token)
        assert with_token.status_code == 404
        assert with_token.json()["error"]["message"] == "Not found"
        assert "location" not in with_token.headers and "set-cookie" not in with_token.headers
        assert h.provider.seen == []
