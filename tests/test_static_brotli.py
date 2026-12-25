"""Fingerprinted static files are precompressed with brotli next to gzip (ADR-188): the encoding follows ``Accept-Encoding``, each
encoding has its own ETag, and the generated files enter the build."""

from __future__ import annotations

import re
from collections.abc import Generator
from pathlib import Path

import brotli
import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.web.generated import GeneratedFiles
from openartifact.web.static_fast import StaticIndex, accepts_encoding

VERSIONED = re.compile(r'(?:src|href)="(/static/v[0-9a-f]{12}/[^"]+)"')


@pytest.fixture
def client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    with TestClient(_create_app(migrated_settings)) as found:
        yield found


def url_of(client: TestClient, suffix: str) -> str:
    found: str = next(u for u in VERSIONED.findall(client.get("/").text) if u.endswith(suffix))
    return found


def raw(client: TestClient, url: str, encoding: str) -> tuple[bytes, dict[str, str]]:
    with client.stream("GET", url, headers={"accept-encoding": encoding}) as response:
        return b"".join(response.iter_raw()), dict(response.headers)


@pytest.mark.parametrize(
    ("header", "coding", "expected"),
    [
        ("br", "br", True),
        ("gzip, deflate, br, zstd", "br", True),
        ("br;q=0", "br", False),
        ("gzip", "br", False),
        ("*", "br", True),
        ("*;q=0, br", "br", True),
        ("", "br", False),
        ("gzip;q=0.5", "gzip", True),
    ],
)
def test_accept_encoding_names_a_coding(header: str, coding: str, expected: bool) -> None:
    assert accepts_encoding(header, coding) is expected


def test_a_br_answer_decompresses_to_the_same_bytes(client: TestClient) -> None:
    url = url_of(client, "/js/tasks/main.js")
    plain = client.get(url, headers={"accept-encoding": "identity"}).content
    body, headers = raw(client, url, "gzip, deflate, br")
    assert headers["content-encoding"] == "br"
    assert brotli.decompress(body) == plain
    assert len(body) < len(raw(client, url, "gzip")[0])  # smaller than the gzip


def test_without_br_the_answer_is_gzip_then_identity(client: TestClient) -> None:
    url = url_of(client, "/css/base.css")
    assert raw(client, url, "gzip")[1]["content-encoding"] == "gzip"
    assert raw(client, url, "gzip, br;q=0")[1]["content-encoding"] == "gzip"
    assert raw(client, url, "br;q=0, gzip;q=0")[1].get("content-encoding") is None
    assert raw(client, url, "identity")[1].get("content-encoding") is None


def test_vary_and_etag_are_per_encoding(client: TestClient) -> None:
    url = url_of(client, "/css/base.css")
    tags = {}
    for encoding in ("br", "gzip", "identity"):
        headers = raw(client, url, encoding)[1]
        assert headers["vary"] == "Accept-Encoding"
        tags[encoding] = headers["etag"]
    assert len(set(tags.values())) == 3
    same = client.get(url, headers={"accept-encoding": "br", "if-none-match": tags["br"]})
    assert same.status_code == 304 and same.headers["etag"] == tags["br"]
    other = client.get(url, headers={"accept-encoding": "br", "if-none-match": tags["gzip"]})
    assert other.status_code == 200


def test_the_dictionary_is_served_with_br(client: TestClient) -> None:
    url = next(u for u in VERSIONED.findall(client.get("/").text) if "/i18n/" in u or u.endswith(".json"))
    plain = client.get(url, headers={"accept-encoding": "identity"}).content
    body, headers = raw(client, url, "br")
    assert headers["content-encoding"] == "br"
    assert brotli.decompress(body) == plain


def test_a_file_is_stored_with_br_only_when_it_pays(tmp_path: Path) -> None:
    (tmp_path / "x.js").write_text("const a = 1;\n" * 200)
    (tmp_path / "small.js").write_text("1")
    (tmp_path / "pic.png").write_bytes(b"\x89PNG" * 400)
    index = StaticIndex([tmp_path], "v0123456789ab")
    big = index.entries["x.js"]
    assert big.brotlied is not None and brotli.decompress(big.brotlied) == big.body
    assert index.entries["small.js"].brotlied is None
    assert index.entries["pic.png"].brotlied is None


def test_generated_files_change_the_build() -> None:
    a, b, c = GeneratedFiles(), GeneratedFiles(), GeneratedFiles()
    a.add("i18n/en.json", b'{"k": "one"}')
    b.add("i18n/en.json", b'{"k": "two"}')
    c.add("i18n/en.json", b'{"k": "one"}')
    assert a.build("v000000000000") != b.build("v000000000000")  # a changed translation is a new build
    assert a.build("v000000000000") == c.build("v000000000000")
    assert GeneratedFiles().build("v000000000000") == "v000000000000"
