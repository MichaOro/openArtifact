"""Fingerprinted static files are answered before the middleware stack, precompressed (ADR-188), and pages and JSON are gzipped
by a middleware that never touches the event stream."""

from __future__ import annotations

import gzip
import re
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.web.compression import CompressResponses
from openartifact.web.static_fast import (
    StaticFirst,
    StaticIndex,
    accepts_gzip,
    is_compressible,
)

IMMUTABLE = "public, max-age=31536000, immutable"
VERSIONED = re.compile(r'(?:src|href)="(/static/v[0-9a-f]{12}/[^"]+)"')
#: What SecurityHeaders adds to every answer of the stack; a static file must carry the same.
SECURITY = (
    "content-security-policy",
    "x-content-type-options",
    "referrer-policy",
    "x-frame-options",
)


@pytest.fixture
def client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    with TestClient(_create_app(migrated_settings)) as found:
        yield found


def url_of(client: TestClient, suffix: str) -> str:
    found: str = next(u for u in VERSIONED.findall(client.get("/").text) if u.endswith(suffix))
    return found


# ── the files ──


def test_a_fingerprinted_file_is_answered_with_its_headers_and_gzip_on_request(
    client: TestClient,
) -> None:
    url = url_of(client, "/js/tasks/main.js")
    plain = client.get(url, headers={"accept-encoding": "identity"})
    assert plain.status_code == 200
    assert "content-encoding" not in plain.headers
    assert plain.headers["cache-control"] == IMMUTABLE
    assert plain.headers["content-type"].startswith("text/javascript")
    assert plain.headers["vary"] == "Accept-Encoding"
    assert plain.headers["content-length"] == str(len(plain.content))
    packed = client.get(url, headers={"accept-encoding": "gzip"})
    assert packed.headers["content-encoding"] == "gzip"
    assert packed.headers["vary"] == "Accept-Encoding"
    assert int(packed.headers["content-length"]) < len(plain.content) // 2
    assert packed.content == plain.content  # the client decoded the gzip
    assert packed.headers["etag"] != plain.headers["etag"]


def test_the_stored_gzip_is_the_raw_body_on_the_wire(client: TestClient) -> None:
    url = url_of(client, "/css/base.css")
    with client.stream("GET", url, headers={"accept-encoding": "gzip"}) as response:
        raw = b"".join(response.iter_raw())
    plain = client.get(url, headers={"accept-encoding": "identity"}).content
    assert gzip.decompress(raw) == plain


def test_a_client_that_refuses_gzip_gets_the_identity_file(client: TestClient) -> None:
    url = url_of(client, "/js/tasks/main.js")
    for header in ("", "gzip;q=0", "br", "identity"):
        answer = client.get(url, headers={"accept-encoding": header})
        assert "content-encoding" not in answer.headers, header
        assert answer.headers["vary"] == "Accept-Encoding", header


def test_head_and_a_matching_etag(client: TestClient) -> None:
    url = url_of(client, "/js/tasks/main.js")
    first = client.get(url, headers={"accept-encoding": "gzip"})
    head = client.head(url, headers={"accept-encoding": "gzip"})
    assert head.status_code == 200
    assert head.content == b""
    assert head.headers["content-length"] == first.headers["content-length"]
    same = client.get(
        url, headers={"accept-encoding": "gzip", "if-none-match": first.headers["etag"]}
    )
    assert same.status_code == 304
    assert same.content == b""
    assert same.headers["etag"] == first.headers["etag"]
    assert same.headers["cache-control"] == IMMUTABLE
    other = client.get(url, headers={"accept-encoding": "gzip", "if-none-match": '"nope"'})
    assert other.status_code == 200


def test_only_text_is_compressible() -> None:
    for kind in (
        "text/css",
        "text/javascript",
        "application/json",
        "image/svg+xml",
        "application/ld+json",
    ):
        assert is_compressible(kind), kind
    for kind in ("image/png", "font/woff2", "application/zip", "application/octet-stream"):
        assert not is_compressible(kind), kind


def test_the_static_answer_carries_the_security_headers_of_the_stack(client: TestClient) -> None:
    url = url_of(client, "/js/tasks/main.js")
    static = client.get(url)
    through_stack = client.get("/health")
    for name in SECURITY:
        assert static.headers[name] == through_stack.headers[name], name
    assert static.headers["x-content-type-options"] == "nosniff"
    assert static.headers["x-frame-options"] == "DENY"


def test_the_host_check_still_applies_to_static_files(migrated_settings: Settings) -> None:
    settings = migrated_settings.model_copy(update={"allowed_hosts": "localhost"})
    with TestClient(_create_app(settings), base_url="http://localhost") as good:
        url = url_of(good, "/js/tasks/main.js")
        assert good.get(url).status_code == 200
        assert good.get(url, headers={"host": "evil.example"}).status_code == 400


def test_strict_transport_security_follows_the_scheme(
    client: TestClient, migrated_settings: Settings
) -> None:
    url = url_of(client, "/js/tasks/main.js")
    assert "strict-transport-security" not in client.get(url).headers
    with TestClient(_create_app(migrated_settings), base_url="https://localhost") as secure:
        assert secure.get(url).headers["strict-transport-security"] == "max-age=31536000"


# ── what the fast path leaves to the stack ──


def test_unknown_and_hostile_paths_are_404_as_before(client: TestClient) -> None:
    build = re.match(r"/static/(v[0-9a-f]{12})/", url_of(client, "/js/tasks/main.js"))
    assert build is not None
    prefix = f"/static/{build.group(1)}"
    for path in (
        f"{prefix}/js/nope.js",
        f"{prefix}/../../etc/passwd",
        f"{prefix}/%2e%2e/%2e%2e/etc/passwd",
        f"{prefix}/..%2f..%2fpyproject.toml",
        f"{prefix}//etc/passwd",
        f"{prefix}/js/",
        f"{prefix}/",
        "/static/v000000000000/js/nope.js",
    ):
        assert client.get(path).status_code == 404, path


def test_plain_and_old_build_urls_behave_as_before(client: TestClient) -> None:
    url = url_of(client, "/js/tasks/main.js")
    plain = client.get("/static/js/tasks/main.js")
    assert plain.status_code == 200
    assert plain.headers["cache-control"] == "no-store"
    old = client.get("/static/v000000000000/js/tasks/main.js")
    assert old.status_code == 200
    assert (
        old.headers["cache-control"] == "no-store"
    )  # a build that is not the current one is never stored for ever
    assert old.content == client.get(url, headers={"accept-encoding": "identity"}).content


def test_a_dictionary_under_another_build_is_the_current_file_revalidated(
    client: TestClient,
) -> None:
    """A page of the build before, still open across a deploy, asks for its dictionary under its own build (ADR-190)."""
    current = client.get(url_of(client, "/i18n/en.json"), headers={"accept-encoding": "identity"})
    assert current.status_code == 200 and current.headers["cache-control"] == IMMUTABLE
    old = client.get("/static/v000000000000/i18n/en.json")
    assert old.status_code == 200
    assert old.content == current.content
    # the policy of any file under a build that is not the current one, not a second one
    assert (
        old.headers["cache-control"]
        == client.get("/static/v000000000000/js/i18n.js").headers["cache-control"]
    )
    assert client.get("/static/v000000000000/i18n/xx.json").status_code == 404


def test_a_range_request_and_a_write_go_to_the_stack(client: TestClient) -> None:
    url = url_of(client, "/js/tasks/main.js")
    part = client.get(url, headers={"range": "bytes=0-9"})
    assert part.status_code == 206
    assert len(part.content) == 10
    assert client.post(url).status_code in (404, 405)


def test_in_development_the_mount_serves_from_disk(migrated_settings: Settings) -> None:
    with TestClient(_create_app(migrated_settings.model_copy(update={"debug": True}))) as dev:
        # the files are on disk and the mount serves them; the index holds only what exists nowhere else, the generated files (ADR-190)
        first = dev.app.static_first  # type: ignore[attr-defined]
        assert first is not None and set(first.index.entries) == {
            "i18n/en.json",
            "i18n/de.json",
            "catalogue/node-types.en.json",
            "catalogue/node-types.de.json",
        }
        url = url_of(dev, "/js/tasks/main.js")
        assert dev.get(url).headers["cache-control"] == "no-store"


# ── the index ──


def test_the_index_holds_only_files_and_the_first_directory_wins(tmp_path: Path) -> None:
    (tmp_path / "a" / "js").mkdir(parents=True)
    (tmp_path / "b" / "js").mkdir(parents=True)
    (tmp_path / "a" / "js" / "x.js").write_text("a" * 600)
    (tmp_path / "b" / "js" / "x.js").write_text("b" * 600)
    (tmp_path / "b" / "js" / "small.js").write_text("1")
    outside = tmp_path / "secret.txt"
    outside.write_text("secret")
    (tmp_path / "a" / "link.txt").symlink_to(outside)
    index = StaticIndex([tmp_path / "a", tmp_path / "b"], "v0123456789ab")
    first = index.lookup("/static/v0123456789ab/js/x.js")
    assert first is not None and first.body == b"a" * 600
    assert first.gzipped is not None and len(first.gzipped) < 600
    small = index.lookup("/static/v0123456789ab/js/small.js")
    assert small is not None and small.gzipped is None  # below the size worth compressing
    assert index.lookup("/static/v0123456789ab/link.txt") is None  # a link out of its directory
    assert index.lookup("/static/v0123456789ab/js") is None
    assert index.lookup("/static/v0123456789ab/../secret.txt") is None
    assert index.lookup("/static/vffffffffffff/js/x.js") is None
    assert StaticFirst(index, None).wants({"type": "websocket"}) is False  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("gzip", True),
        ("deflate, gzip;q=0.5", True),
        ("gzip;q=0", False),
        ("*", True),
        ("*;q=0", False),
        ("*;q=0, gzip", True),
        ("br", False),
        ("", False),
        ("gzip;q=1.2.3", False),
    ],
)
def test_accept_encoding_parsing(header: str, expected: bool) -> None:
    assert accepts_gzip(header) is expected


# ── compression of pages and JSON ──


async def drive(
    app: object, headers: list[tuple[bytes, bytes]], method: str = "GET"
) -> list[Message]:
    sent: list[Message] = []
    scope: Scope = {"type": "http", "method": method, "path": "/", "headers": headers}

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Message) -> None:
        sent.append(message)

    await app(scope, receive, send)  # type: ignore[operator]
    return sent


def answering(content_type: bytes, body: bytes, extra: list[tuple[bytes, bytes]] | None = None):  # type: ignore[no-untyped-def]
    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [
                    (b"content-type", content_type),
                    (b"content-length", str(len(body)).encode()),
                    *(extra or []),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})

    return app


GZIP = [(b"accept-encoding", b"gzip")]


def header(sent: list[Message], name: bytes) -> bytes | None:
    return dict(sent[0]["headers"]).get(name)


async def test_html_and_json_of_a_kilobyte_are_compressed() -> None:
    for kind in (b"text/html; charset=utf-8", b"application/json", b"application/problem+json"):
        sent = await drive(CompressResponses(answering(kind, b"<p>x</p>" * 400)), GZIP)
        assert header(sent, b"content-encoding") == b"gzip", kind
        assert gzip.decompress(sent[1]["body"]) == b"<p>x</p>" * 400
        assert header(sent, b"vary") == b"Accept-Encoding"
        assert header(sent, b"content-length") == str(len(sent[1]["body"])).encode()


async def test_small_other_encoded_and_foreign_answers_are_left_alone() -> None:
    body = b"x" * 5000
    cases = [
        (answering(b"application/json", b"{}"), GZIP, "below 1 KiB"),
        (answering(b"application/json", body, [(b"content-encoding", b"br")]), GZIP, "encoded"),
        (answering(b"image/png", body), GZIP, "an image"),
        (answering(b"text/plain", body), GZIP, "plain text"),
        (answering(b"text/css", body), GZIP, "a style sheet"),
        (
            answering(b"application/json", body, [(b"cache-control", b"no-transform")]),
            GZIP,
            "no-transform",
        ),
        (answering(b"application/json", body), [], "no Accept-Encoding"),
        (answering(b"application/json", body), [(b"accept-encoding", b"gzip;q=0")], "gzip refused"),
    ]
    for app, headers, why in cases:
        sent = await drive(CompressResponses(app), headers)
        expected = b"br" if why == "encoded" else None
        assert header(sent, b"content-encoding") == expected, why
        if why != "below 1 KiB":
            assert sent[1]["body"] == body, why


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
async def test_a_write_is_never_compressed(method: str) -> None:
    sent = await drive(CompressResponses(answering(b"application/json", b"x" * 5000)), GZIP, method)
    assert header(sent, b"content-encoding") is None


async def test_a_strong_etag_turns_weak_only_when_the_answer_is_compressed() -> None:
    etag = [(b"etag", b'"abc"')]
    sent = await drive(CompressResponses(answering(b"application/json", b"x" * 5000, etag)), GZIP)
    assert header(sent, b"etag") == b'W/"abc"'
    assert header(sent, b"content-encoding") == b"gzip"
    for app, why in (
        (answering(b"image/png", b"x" * 5000, etag), "an image"),
        (answering(b"application/json", b"{}", etag), "below 1 KiB"),
        (answering(b"application/json", b"", etag), "an empty body, as a 304"),
    ):
        left = await drive(CompressResponses(app), GZIP)
        assert header(left, b"etag") == b'"abc"', why
        assert header(left, b"content-encoding") is None, why
        assert header(left, b"vary") is None, why
    # the same answer for a client that does not gzip keeps the strong validator only where it is not compressed
    plain = await drive(CompressResponses(answering(b"application/json", b"{}", etag)), [])
    small = await drive(CompressResponses(answering(b"application/json", b"{}", etag)), GZIP)
    assert header(plain, b"etag") == header(small, b"etag")


async def test_head_of_a_compressed_page_keeps_the_compressed_head() -> None:
    sent = await drive(
        CompressResponses(answering(b"text/html", b"<p>x</p>" * 400, [(b"etag", b'"abc"')])),
        GZIP,
        "HEAD",
    )
    assert header(sent, b"content-encoding") == b"gzip"
    assert header(sent, b"vary") == b"Accept-Encoding"
    assert header(sent, b"etag") == b'W/"abc"'
    assert header(sent, b"content-length") == str(len(sent[1]["body"])).encode()


async def test_the_event_stream_is_not_compressed_and_streams_event_by_event() -> None:
    delivered: list[bytes] = []

    async def stream(scope: Scope, receive: Receive, send: Send) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", b"text/event-stream; charset=utf-8")],
            }
        )
        for number in range(3):
            event = f"event: e{number}\ndata: {'x' * 2000}\n\n".encode()
            delivered.append(event)
            await send({"type": "http.response.body", "body": event, "more_body": True})
        await send({"type": "http.response.body", "body": b"", "more_body": False})

    sent = await drive(CompressResponses(stream), GZIP)
    assert header(sent, b"content-encoding") is None
    assert [m["body"] for m in sent[1:4]] == delivered  # each event is its own message, unchanged


async def test_a_304_has_no_body_no_encoding_and_keeps_its_strong_etag() -> None:
    async def not_modified(scope: Scope, receive: Receive, send: Send) -> None:
        headers = [
            (b"etag", b'"abc"'),
            (b"cache-control", b"no-store"),
            (b"content-type", b"text/html; charset=utf-8"),
            (b"content-length", b"5000"),  # as the 200 it stands for would have carried
        ]
        await send({"type": "http.response.start", "status": 304, "headers": headers})
        await send({"type": "http.response.body", "body": b""})

    for method in ("GET", "HEAD"):
        sent = await drive(CompressResponses(not_modified), GZIP, method)
        assert sent[0]["status"] == 304
        assert header(sent, b"content-encoding") is None
        assert header(sent, b"etag") == b'"abc"'
        assert all(not message.get("body") for message in sent[1:])


def test_the_decoded_body_of_the_real_app_equals_the_plain_body(client: TestClient) -> None:
    for path in ("/pipelines", "/api/node-types"):
        packed = client.get(path, headers={"accept-encoding": "gzip"})
        plain = client.get(path, headers={"accept-encoding": "identity"})
        assert packed.headers["content-encoding"] == "gzip", path
        assert "content-encoding" not in plain.headers, path
        assert packed.content == plain.content, path  # httpx has decoded the first
        assert int(packed.headers["content-length"]) < int(plain.headers["content-length"]), path


def test_the_real_app_compresses_big_json_and_leaves_small_json(client: TestClient) -> None:
    gzip_only = {"accept-encoding": "gzip"}
    big = client.get("/api/node-types", headers=gzip_only)
    small = client.get("/api/board/labels", headers=gzip_only)
    assert big.headers["content-encoding"] == "gzip"
    assert big.headers["vary"] == "Accept-Encoding"
    assert "content-encoding" not in small.headers
    assert int(small.headers["content-length"]) < 1024


def test_a_304_of_a_static_file_has_no_body_and_no_encoding(client: TestClient) -> None:
    url = url_of(client, "/js/tasks/main.js")
    first = client.get(url, headers={"accept-encoding": "gzip"})
    same = client.get(
        url, headers={"accept-encoding": "gzip", "if-none-match": first.headers["etag"]}
    )
    assert same.status_code == 304
    assert same.content == b""
    assert "content-encoding" not in same.headers


def test_the_real_app_compresses_its_pages_and_leaves_the_event_stream(client: TestClient) -> None:
    with client.stream("GET", "/", headers={"accept-encoding": "gzip"}) as response:
        raw = b"".join(response.iter_raw())
        assert response.headers["content-encoding"] == "gzip"
        assert response.headers["vary"] == "Accept-Encoding"
    assert b"<html" in gzip.decompress(raw)
    identity = client.get("/", headers={"accept-encoding": "identity"})
    assert "content-encoding" not in identity.headers
    assert b"<html" in identity.content
    with client.stream("GET", "/api/events", headers={"accept-encoding": "gzip"}) as events:
        assert events.headers["content-type"].startswith("text/event-stream")
        assert "content-encoding" not in events.headers


def test_a_304_for_a_gzip_entry_carries_vary(client: TestClient) -> None:
    url = url_of(client, "/js/tasks/main.js")
    first = client.get(url, headers={"accept-encoding": "gzip"})
    same = client.get(
        url, headers={"accept-encoding": "gzip", "if-none-match": first.headers["etag"]}
    )
    assert same.status_code == 304
    assert same.headers["vary"] == "Accept-Encoding"


def test_a_static_path_without_a_fingerprint_keeps_its_old_headers(client: TestClient) -> None:
    url = url_of(client, "/css/base.css")
    plain_url = "/static/" + url.split("/static/", 1)[1].split("/", 1)[1]
    answer = client.get(plain_url, headers={"accept-encoding": "gzip"})
    assert answer.status_code == 200
    assert "content-encoding" not in answer.headers
    assert answer.headers["cache-control"] == "no-store"
    assert "immutable" not in answer.headers["cache-control"]
    assert answer.headers.get("etag")
    assert answer.headers.get("last-modified")
