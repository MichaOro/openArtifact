"""The privacy baseline of the server (ADR-194): what the server answers is private to the browser that asked.

* every answer outside ``/static/`` is ``Cache-Control: no-store``, in two parts: ``HeaderPolicy.headers()`` (which also serves the
  answer to an unhandled error, sent from outside the middlewares) and ``SecurityHeaders``, which replaces a value a route set;
* an answer of ``/static/`` keeps its own policy (``immutable`` for a build's file, also on the slow path);
* ``POST /logout`` says ``Clear-Site-Data: "cache"`` when the logout route answered, and no other answer does (a refusal by a guard
  before the route runs says nothing);
* under ``/static`` only a real file of the current build is public, every other answer is ``no-store``;
* no policy lets a worker start (``worker-src 'none'``);
* ``/login?next=`` keeps the path of the page and drops its query, and stays a path of this application.
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response
from starlette.routing import Mount, Route

from openartifact.api.hardening import CLEAR_MARKER, CrossSiteGuard, HeaderPolicy, SecurityHeaders
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.http_stack import _unexpected_error_handler
from openartifact.web.assets import static_files
from openartifact.web.static import IMMUTABLE, fingerprint

TOKEN = "s3cure-token-" + "x" * 30
SECRET = "k" * 40
HTML = {"Accept": "text/html"}


@pytest.fixture
def secured(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": SECRET})
    with TestClient(_create_app(settings)) as client:
        yield client


@pytest.fixture
def secured_hosts(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(
        update={"api_token": TOKEN, "secret_key": SECRET, "allowed_hosts": "testserver"}
    )
    with TestClient(_create_app(settings)) as client:
        yield client


def _sign_in(client: TestClient) -> None:
    assert (
        client.post(
            "/login", data={"token": TOKEN, "next": "/"}, follow_redirects=False
        ).status_code
        == 303
    )


def _values(response: Any, name: str) -> list[str]:
    return [v for k, v in response.headers.multi_items() if k.lower() == name]


# ── the header matrix: one public class, everything else no-store ──


def _stub(tmp_path: Path, settings: Settings) -> TestClient:
    """The middleware around routes that answer in every way a route can: with their own Cache-Control, a 304, a download."""
    write = tmp_path / "static" / "js" / "x.js"
    write.parent.mkdir(parents=True)
    write.write_text("export const x = 1;\n", encoding="utf-8")
    build = fingerprint([tmp_path / "static"], fallback="1")
    mount = static_files([tmp_path / "static"], build=build, immutable=True)
    assert mount is not None

    def answer(status: int, **headers: str) -> Callable[[Request], Response]:
        def handler(request: Request) -> Response:
            return Response("body" if status != 304 else None, status_code=status, headers=headers)

        return handler

    routes: list[Any] = [
        Route("/ok", answer(200)),
        Route("/own-no-cache", answer(200, **{"Cache-Control": "no-cache"})),
        Route("/own-public", answer(200, **{"Cache-Control": "public, max-age=600"})),
        Route("/stream", answer(200, **{"Cache-Control": "no-cache"})),
        Route("/sse", answer(200, **{"Cache-Control": "no-cache, no-transform"})),
        Route("/sse-upper", answer(200, **{"Cache-Control": "No-Cache,  No-Transform"})),
        Route("/not-modified", answer(304, ETag='"x"')),
        Route("/forbidden", answer(401)),
        Route("/moved", answer(303, Location="/login")),
        Route("/download", answer(200, **{"Content-Disposition": 'attachment; filename="a.zip"'})),
        Route("/page", lambda r: PlainTextResponse("<p>x</p>", media_type="text/html")),
        Route("/catalogue/pic.png", answer(200)),
        Route("/staticky", answer(200)),
        Route(
            "/logout",
            answer(303, Location="/login", **{CLEAR_MARKER.decode(): "1"}),
            methods=["GET", "POST"],
        ),
        Route("/forged", answer(200, **{CLEAR_MARKER.decode(): "1"})),
        # an error answer under the CURRENT build that carries the immutable value anyway (a stub for a mount that got it wrong)
        Route(f"/static/{build}/stub-404", answer(404, **{"Cache-Control": IMMUTABLE})),
        Route(f"/static/{build}/stub-500", answer(500, **{"Cache-Control": IMMUTABLE})),
        Mount("/static", mount),
    ]
    app = SecurityHeaders(CrossSiteGuard(Starlette(routes=routes)), settings)
    client = TestClient(app, follow_redirects=False)
    client.build = build  # type: ignore[attr-defined]
    return client


@pytest.mark.parametrize(
    "path",
    [
        "/ok",
        "/own-no-cache",
        "/own-public",
        "/stream",
        "/not-modified",
        "/forbidden",
        "/moved",
        "/download",
        "/page",
        "/catalogue/pic.png",
        "/staticky",
        "/missing",
    ],
)
def test_every_answer_outside_static_leaves_with_exactly_one_no_store(
    tmp_path: Path, migrated_settings: Settings, path: str
) -> None:
    """A 200, a 304, a 401, a 303, a download, a page, an unknown path, a value the route set itself: one ``no-store``."""
    response = _stub(tmp_path, migrated_settings).get(path)
    assert _values(response, "cache-control") == ["no-store"]


@pytest.mark.parametrize("path", ["/sse", "/sse-upper"])
def test_a_stream_that_asked_for_no_transform_keeps_it_beside_no_store(
    tmp_path: Path, migrated_settings: Settings, path: str
) -> None:
    """The MCP SDK sends ``no-cache, no-transform`` on its SSE answers: a proxy that may compress or buffer them breaks the stream."""
    response = _stub(tmp_path, migrated_settings).get(path)
    assert _values(response, "cache-control") == ["no-store, no-transform"]


def test_the_event_stream_forbids_a_proxy_to_transform_it(secured: TestClient) -> None:
    """``GET /api/events`` is a long-lived event stream: ``no-transform`` keeps a proxy from compressing or buffering it."""
    _sign_in(secured)
    with secured.stream("GET", "/api/events") as response:
        assert _values(response, "cache-control") == ["no-store, no-transform"]


def test_a_slow_path_static_answer_keeps_its_immutable_policy(
    tmp_path: Path, migrated_settings: Settings
) -> None:
    """The replacement acts on the answers that get ``no-store``; a file of the build stays cacheable for ever."""
    client = _stub(tmp_path, migrated_settings)
    response = client.get(f"/static/{client.build}/js/x.js")  # type: ignore[attr-defined]
    assert response.status_code == 200
    assert "immutable" in _values(response, "cache-control")[0]
    assert "no-store" not in _values(response, "cache-control")[0]


@pytest.mark.parametrize(
    "path",
    [
        "/static/vaaaaaaaaaaaa/js/x.js",  # another build
        "/static/js/x.js",  # no build
        "/static/{build}/js/missing.js",  # a 404 under the current build
        "/static/{build}/../js/x.js",  # a path-traversal attempt
        "/static/{build}/%2e%2e/js/x.js",
        "/static/missing.js",
    ],
)
def test_every_other_answer_under_static_is_no_store(
    tmp_path: Path, migrated_settings: Settings, path: str
) -> None:
    """ADR-194 5.2: only a real file under the current build is public; an old build, a plain path, a 404 and a traversal are not."""
    client = _stub(tmp_path, migrated_settings)
    response = client.get(path.format(build=client.build))  # type: ignore[attr-defined]
    assert _values(response, "cache-control") == ["no-store"]


@pytest.mark.parametrize("status", [404, 500])
def test_an_error_answer_under_the_current_build_is_no_store_even_with_the_immutable_value(
    tmp_path: Path, migrated_settings: Settings, status: int
) -> None:
    """ADR-194 5.2: immutable is kept only with a success status (``PUBLIC_STATUSES``); an error that carries it leaves as no-store."""
    client = _stub(tmp_path, migrated_settings)
    response = client.get(f"/static/{client.build}/stub-{status}")  # type: ignore[attr-defined]
    assert response.status_code == status
    assert _values(response, "cache-control") == ["no-store"]


def test_the_range_answer_of_a_current_file_stays_public(
    tmp_path: Path, migrated_settings: Settings
) -> None:
    client = _stub(tmp_path, migrated_settings)
    response = client.get(f"/static/{client.build}/js/x.js", headers={"Range": "bytes=0-3"})  # type: ignore[attr-defined]
    assert response.status_code == 206
    assert _values(response, "cache-control") == ["public, max-age=31536000, immutable"]


def test_the_policy_gives_no_store_to_every_path_but_static_and_the_error_answer_has_it(
    migrated_settings: Settings,
) -> None:
    """Part one: the answer to an unhandled error is sent outside the middlewares, so the policy itself carries the header."""
    policy = HeaderPolicy(migrated_settings)
    for path in ("/", "/api/tasks", "/catalogue/x", "/staticky", "/api/docs", "/login"):
        assert (b"cache-control", b"no-store") in policy.headers(path, "http")
    for path in ("/static/abc/js/x.js", "/static/i18n/en.json"):
        assert not [k for k, _ in policy.headers(path, "http") if k == b"cache-control"]


def test_an_unhandled_error_under_static_leaves_with_one_no_store(
    migrated_settings: Settings,
) -> None:
    """ServerErrorMiddleware answers outside SecurityHeaders, and ``HeaderPolicy.headers`` leaves /static to the mount: an error
    raised under /static met neither, so it left without a Cache-Control (ADR-194 5.2)."""

    def boom(request: Request) -> Response:
        raise RuntimeError("boom")

    api = FastAPI()
    api.state.settings = migrated_settings
    paths = ("/boom", "/static/boom", "/static/v0123456789ab/js/boom.js")
    app = Starlette(
        routes=[Route(path, boom) for path in paths],
        exception_handlers={Exception: _unexpected_error_handler(api)},
    )
    client = TestClient(app, raise_server_exceptions=False)
    for path in paths:
        response = client.get(path)
        assert response.status_code == 500, path
        assert _values(response, "cache-control") == ["no-store"], path


def test_a_real_page_an_api_answer_a_refusal_and_a_redirect_are_no_store(
    secured: TestClient,
) -> None:
    assert secured.get("/api/tasks").status_code == 401
    assert _values(secured.get("/api/tasks"), "cache-control") == ["no-store"]
    redirect = secured.get("/", headers=HTML, follow_redirects=False)
    assert redirect.status_code == 303
    assert _values(redirect, "cache-control") == ["no-store"]
    assert _values(secured.get("/login"), "cache-control") == ["no-store"]
    _sign_in(secured)
    assert _values(secured.get("/"), "cache-control") == ["no-store"]
    assert _values(secured.get("/api/tasks"), "cache-control") == ["no-store"]


# ── Clear-Site-Data ──


def test_only_the_logout_route_clears_the_cache(
    tmp_path: Path, migrated_settings: Settings
) -> None:
    client = _stub(tmp_path, migrated_settings)
    assert _values(client.post("/logout"), "clear-site-data") == ['"cache"']
    for response in (
        client.get("/ok"),
        client.post("/ok"),
        client.get("/forbidden"),
        client.get("/missing"),
        client.get(f"/static/{client.build}/js/x.js"),  # type: ignore[attr-defined]
        client.post("/logout/other"),
    ):
        assert _values(response, "clear-site-data") == []


def test_the_marker_is_never_sent_and_only_a_route_that_set_it_clears(
    tmp_path: Path, migrated_settings: Settings
) -> None:
    """The marker is the logout route's word to the middleware; it does not reach the browser, and a request cannot supply it."""
    client = _stub(tmp_path, migrated_settings)
    for response in (client.post("/logout"), client.get("/forged")):
        assert CLEAR_MARKER.decode() not in response.headers
    forged = client.post("/ok", headers={CLEAR_MARKER.decode(): "1"})
    assert _values(forged, "clear-site-data") == []


def test_a_cross_site_logout_that_a_guard_refuses_clears_nothing(
    tmp_path: Path, migrated_settings: Settings
) -> None:
    """A forged request must cause no effect in the browser: the guard answers before the route, so there is no header."""
    client = _stub(tmp_path, migrated_settings)
    for headers in ({"Sec-Fetch-Site": "cross-site"}, {"Origin": "https://evil.example"}):
        response = client.post("/logout", headers=headers)
        assert response.status_code == 403
        assert _values(response, "clear-site-data") == []
        assert _values(response, "cache-control") == ["no-store"]


def test_a_logout_for_a_wrong_host_clears_nothing(secured_hosts: TestClient) -> None:
    response = secured_hosts.post("/logout", headers={"Host": "evil.example"})
    assert response.status_code == 400
    assert _values(response, "clear-site-data") == []


def test_the_real_logout_clears_the_cache_and_no_other_answer_does(secured: TestClient) -> None:
    _sign_in(secured)
    assert _values(secured.get("/"), "clear-site-data") == []
    assert _values(secured.get("/api/tasks"), "clear-site-data") == []
    assert _values(secured.get("/login"), "clear-site-data") == []
    answer = secured.post("/logout", follow_redirects=False)
    assert answer.status_code == 303
    assert _values(answer, "clear-site-data") == ['"cache"']
    # a logout without a session (a failed attempt) says it as well: the browser may have cached pages before
    again = secured.post("/logout", follow_redirects=False)
    assert _values(again, "clear-site-data") == ['"cache"']


# ── worker-src ──


def test_no_policy_lets_a_worker_start(migrated_settings: Settings) -> None:
    for update in ({}, {"csp_script_unsafe_inline": True}, {"docs_enabled": True}):
        policy = HeaderPolicy(migrated_settings.model_copy(update=update))
        for path in ("/", "/api/docs", "/static/x/y.js"):
            csp = dict(policy.headers(path, "http"))[b"content-security-policy"].decode()
            assert "worker-src 'none'" in csp.split("; "), (update, path)


# ── /login?next= ──


def _next(response: Any) -> str:
    location = urlsplit(response.headers["location"])
    assert location.path == "/login"
    return str(parse_qs(location.query)["next"][0])


@pytest.mark.parametrize(
    ("asked", "kept"),
    [
        ("/", "/"),
        ("/?q=secret", "/"),
        ("/pipelines?filter=a&x=1", "/pipelines"),
        ("/tasks/12?token=abc#frag", "/tasks/12"),
        ("/executions/?status=failed", "/executions/"),
    ],
)
def test_the_login_target_keeps_the_path_and_drops_the_query(
    secured: TestClient, asked: str, kept: str
) -> None:
    response = secured.get(asked, headers=HTML, follow_redirects=False)
    assert response.status_code == 303
    assert _next(response) == kept
    assert "secret" not in response.headers["location"]


@pytest.mark.parametrize("path", ["//evil.example/x", "///evil.example", "/\\evil.example"])
def test_the_login_target_cannot_become_an_open_redirect(secured: TestClient, path: str) -> None:
    """A path that a browser would read as another host never reaches ``next`` as such: the sign-in page ends on ``/``."""
    response = secured.get(path, headers=HTML, follow_redirects=False)
    assert response.status_code == 303
    target = _next(response)
    assert not target.startswith("//") and "\\" not in target
    login = secured.post("/login", data={"token": TOKEN, "next": target}, follow_redirects=False)
    assert urlsplit(login.headers["location"]).netloc == ""
