"""Static files are cached for ever under a URL that carries the build: ``/static/<build>/js/main.js``. The build changes when a
served file changes, so a browser never keeps a stale file, and it stops asking for each of the files on every page view."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.templating import Jinja2Templates

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.distribution import build_core
from openartifact.ui.modules import manifest
from openartifact.web.assets import install_assets, static_files
from openartifact.web.static import StaticUrls, fingerprint
from openartifact_core import (
    Distribution,
    DistributionContext,
    PageComponent,
    contribute_assets,
)
from tests.test_shell_golden import page_paths

PACKAGE = Path(__file__).parent.parent / "openartifact"
TOKEN = "s3cure-token-" + "x" * 30
IMMUTABLE = "public, max-age=31536000, immutable"
BUILD = r"v[0-9a-f]{12}"
#: A static reference of a rendered page that carries no build.
UNVERSIONED = re.compile(rf'(?:src|href)="/static/(?!{BUILD}/)[^"]*"')
VERSIONED = re.compile(rf'(?:src|href)="(/static/{BUILD}/[^"]+)"')


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def mounted(static: list[Path], *, immutable: bool = True) -> tuple[TestClient, str]:
    """A client over ``static`` mounted as the application does, and the build of the files."""
    build = fingerprint(static, fallback="1")
    mount = static_files(static, build=build, immutable=immutable)
    assert mount is not None
    app = FastAPI()
    app.mount("/static", mount)
    return TestClient(app), build


# ── the build ──


def test_the_build_is_the_same_for_the_same_files_and_another_when_a_file_changes(
    tmp_path: Path,
) -> None:
    write(tmp_path / "a" / "js" / "x.js", "export const x = 1;\n")
    first = fingerprint([tmp_path / "a"], fallback="1")
    assert re.fullmatch(BUILD, first)
    assert fingerprint([tmp_path / "a"], fallback="1") == first
    write(tmp_path / "a" / "js" / "x.js", "export const x = 2;\n")
    changed = fingerprint([tmp_path / "a"], fallback="1")
    assert changed != first
    write(tmp_path / "a" / "css" / "y.css", "b {}\n")
    assert fingerprint([tmp_path / "a"], fallback="1") not in (first, changed)


def test_the_build_covers_the_files_of_every_directory(tmp_path: Path) -> None:
    write(tmp_path / "core" / "js" / "x.js", "1")
    own = fingerprint([tmp_path / "core"], fallback="1")
    write(tmp_path / "notes" / "notes" / "n.js", "1")
    assert fingerprint([tmp_path / "core", tmp_path / "notes"], fallback="1") != own


def test_a_tree_that_cannot_be_read_gives_the_build_of_the_version(tmp_path: Path) -> None:
    missing = [tmp_path / "gone"]
    assert fingerprint(missing, fallback="0.5.0") == fingerprint(missing, fallback="0.5.0")
    assert fingerprint(missing, fallback="0.5.0") != fingerprint(missing, fallback="0.6.0")
    assert re.fullmatch(BUILD, fingerprint(missing, fallback="0.5.0"))


def test_the_url_of_a_file_names_the_build() -> None:
    urls = StaticUrls("v0123456789ab")
    assert urls("js/main.js") == "/static/v0123456789ab/js/main.js"
    assert urls("/static/js/main.js") == "/static/v0123456789ab/js/main.js"  # as the slots name it
    assert urls("/static/v0123456789ab/js/main.js") == "/static/v0123456789ab/js/main.js"
    assert StaticUrls("")("js/main.js") == "/static/js/main.js"  # no build: the plain URL


# ── the serving ──


def test_a_versioned_url_is_cached_for_ever_and_the_plain_url_is_revalidated(
    tmp_path: Path,
) -> None:
    write(tmp_path / "s" / "js" / "x.js", "export const x = 1;\n")
    client, build = mounted([tmp_path / "s"])
    versioned = client.get(f"/static/{build}/js/x.js")
    assert versioned.status_code == 200 and versioned.text == "export const x = 1;\n"
    assert versioned.headers["cache-control"] == IMMUTABLE
    plain = client.get("/static/js/x.js")
    assert plain.status_code == 200 and plain.text == versioned.text
    assert plain.headers["cache-control"] == "no-cache"
    again = client.get(
        f"/static/{build}/js/x.js", headers={"If-None-Match": versioned.headers["etag"]}
    )
    assert again.status_code == 304
    assert again.headers["cache-control"] == IMMUTABLE


def test_another_build_in_the_url_serves_the_current_file_but_is_not_cached(
    tmp_path: Path,
) -> None:
    """The build is a cache key only: a page of an older build still gets working files, never stored for ever."""
    write(tmp_path / "s" / "js" / "x.js", "export const x = 1;\n")
    client, _ = mounted([tmp_path / "s"])
    old = client.get("/static/v000000000000/js/x.js")
    assert old.status_code == 200 and old.text == "export const x = 1;\n"
    assert old.headers["cache-control"] == "no-cache"


def test_a_build_in_the_url_cannot_leave_the_static_directories(tmp_path: Path) -> None:
    write(tmp_path / "s" / "js" / "x.js", "1")
    write(tmp_path / "templates" / "secret.html", "secret")
    client, build = mounted([tmp_path / "s"])
    for path in (
        f"/static/{build}/../templates/secret.html",
        f"/static/{build}/%2e%2e/templates/secret.html",
        f"/static/{build}/..%2ftemplates%2fsecret.html",
        f"/static/{build}//etc/passwd",
        "/static/v000000000000/../../templates/secret.html",
        f"/static/{build}/",
        f"/static/{build}",
    ):
        response = client.get(path)
        assert response.status_code == 404, path
        assert "secret" not in response.text


def test_a_file_of_a_distribution_is_served_versioned_too(tmp_path: Path) -> None:
    write(tmp_path / "core" / "js" / "x.js", "1")
    write(tmp_path / "notes" / "notes" / "n.js", "export const n = 1;\n")
    client, build = mounted([tmp_path / "core", tmp_path / "notes"])
    own = client.get(f"/static/{build}/notes/n.js")
    assert own.status_code == 200 and own.text == "export const n = 1;\n"
    assert own.headers["cache-control"] == IMMUTABLE
    assert client.get("/static/notes/n.js").headers["cache-control"] == "no-cache"


def test_in_development_the_versioned_url_is_revalidated(tmp_path: Path) -> None:
    """A file edited while the server runs must show on a reload: its URL (computed at the start) does not change then."""
    write(tmp_path / "s" / "js" / "x.js", "1")
    client, build = mounted([tmp_path / "s"], immutable=False)
    response = client.get(f"/static/{build}/js/x.js")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"


def test_the_app_serves_the_files_its_pages_name(client: TestClient) -> None:
    html = client.get("/").text
    urls = VERSIONED.findall(html)
    assert any(url.endswith("/js/tasks/main.js") for url in urls)
    assert any(url.endswith("/css/base.css") for url in urls)
    for url in urls:
        response = client.get(url)
        assert response.status_code == 200, url
        assert response.headers["cache-control"] == IMMUTABLE, url
    assert client.get("/static/js/tasks/main.js").headers["cache-control"] == "no-cache"


def test_the_versioned_files_stay_open_without_a_session_and_in_development_are_revalidated(
    migrated_settings: Settings,
) -> None:
    secured = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(secured)) as guarded:
        page = guarded.get("/login").text  # the sign-in page links the styles with the build
        url = VERSIONED.findall(page)[0]
        assert guarded.get("/api/tasks").status_code == 401
        assert guarded.get(url).status_code == 200  # no token, no session
        assert guarded.get(url).headers["cache-control"] == IMMUTABLE
    with TestClient(_create_app(migrated_settings.model_copy(update={"debug": True}))) as dev:
        assert dev.get(url).headers["cache-control"] == "no-cache"


# ── the pages ──


def test_no_page_names_a_static_file_without_the_build(client: TestClient) -> None:
    named = 0
    for path in page_paths():
        response = client.get(path, follow_redirects=False)
        if response.status_code != 200 or "text/html" not in response.headers["content-type"]:
            continue
        assert UNVERSIONED.findall(response.text) == [], path
        named += len(VERSIONED.findall(response.text))
    assert named > 20


def test_a_page_names_one_build_in_every_url(client: TestClient) -> None:
    html = client.get("/pipelines").text
    builds = set(re.findall(rf"/static/({BUILD})/", html))
    assert len(builds) == 1


def test_the_urls_of_the_slots_and_the_manifest_carry_the_build(
    client: TestClient, tmp_path: Path
) -> None:
    """A stylesheet or module a distribution names as ``/static/...`` is linked and imported under the build, so a module of the
    core that it imports relatively is the one instance the page's own scripts use."""
    write(tmp_path / "s" / "notes" / "n.js", "export default () => {};\n")

    def register(ctx: DistributionContext) -> None:
        contribute_assets(ctx, static=tmp_path / "s", order=1000)
        ctx.contribute(
            "openartifact.board.toolbar",
            "notes",
            PageComponent("", module="/static/notes/n.js"),
            order=1000,
        )

    core = build_core(
        [Distribution(name="notes", version="1", register=register, needs=("openartifact",))]
    )
    urls = StaticUrls("v0123456789ab")
    found = manifest(core, "board", url=urls)
    assert found is not None
    modules = [
        entry["module"]  # type: ignore[index]
        for slot in found["slots"].values()  # type: ignore[attr-defined]
        for entry in slot["entries"]
    ]
    assert modules == ["/static/v0123456789ab/notes/n.js"]


def test_the_directories_of_an_installed_distribution_are_covered_by_the_build(
    tmp_path: Path,
) -> None:
    write(tmp_path / "s" / "notes" / "n.js", "1")

    def register(ctx: DistributionContext) -> None:
        contribute_assets(ctx, static=tmp_path / "s", order=1000)

    core = build_core([Distribution(name="notes", version="1", register=register)])
    with_notes = install_assets(core, Jinja2Templates(directory=str(PACKAGE / "templates")))
    without = install_assets(build_core(), Jinja2Templates(directory=str(PACKAGE / "templates")))
    assert fingerprint(with_notes, fallback="1") != fingerprint(without, fallback="1")
