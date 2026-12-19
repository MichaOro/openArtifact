"""The validators of ``openartifact.cache.http_cache`` (ADR-192, 5.2)."""

from __future__ import annotations

import pytest
from fastapi import FastAPI, Request, Response
from fastapi.testclient import TestClient

from openartifact.cache import etag_of, not_modified

app = FastAPI()
TAG = etag_of("list", 1, 2)


@app.api_route("/data", methods=["GET", "POST"])
async def data(request: Request) -> Response:
    if (answer := not_modified(request, TAG)) is not None:
        return answer
    return Response(b"[]", media_type="application/json", headers={"ETag": TAG})


client = TestClient(app)


def test_the_etag_is_weak_and_depends_on_every_part() -> None:
    assert TAG.startswith('W/"') and etag_of("list", 1, 2) == TAG
    assert (
        len({etag_of("list", 1, 2), etag_of("list", 1, 3), etag_of("lis", "t12"), etag_of(b"x")})
        == 4
    )


@pytest.mark.parametrize("sent", [TAG, TAG.removeprefix("W/"), f'"other", {TAG}', "*"])
def test_a_matching_if_none_match_is_a_304_without_a_body(sent: str) -> None:
    answer = client.get("/data", headers={"If-None-Match": sent})
    assert answer.status_code == 304
    assert answer.content == b""
    assert answer.headers["etag"] == TAG
    assert answer.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("sent", [None, '"other"', 'W/"zzz"'])
def test_a_mismatch_or_no_header_is_a_200_with_the_body(sent: str | None) -> None:
    answer = client.get("/data", headers={"If-None-Match": sent} if sent else {})
    assert (answer.status_code, answer.content) == (200, b"[]")


def test_a_post_ignores_the_header() -> None:
    assert client.post("/data", headers={"If-None-Match": TAG}).status_code == 200
