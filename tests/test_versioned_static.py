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
from openartifact.web.static import ModuleGraph, StaticUrls, fingerprint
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
    assert plain.headers["cache-control"] == "no-store"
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
    assert old.headers["cache-control"] == "no-store"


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
    assert client.get("/static/notes/n.js").headers["cache-control"] == "no-store"


def test_in_development_the_versioned_url_is_revalidated(tmp_path: Path) -> None:
    """A file edited while the server runs must show on a reload: its URL (computed at the start) does not change then."""
    write(tmp_path / "s" / "js" / "x.js", "1")
    client, build = mounted([tmp_path / "s"], immutable=False)
    response = client.get(f"/static/{build}/js/x.js")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"


def test_the_app_serves_the_files_its_pages_name(client: TestClient) -> None:
    html = client.get("/").text
    urls = VERSIONED.findall(html)
    assert any(url.endswith("/js/tasks/main.js") for url in urls)
    assert any(url.endswith("/css/base.css") for url in urls)
    for url in urls:
        response = client.get(url)
        assert response.status_code == 200, url
        assert response.headers["cache-control"] == IMMUTABLE, url
    assert client.get("/static/js/tasks/main.js").headers["cache-control"] == "no-store"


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
        assert dev.get(url).headers["cache-control"] == "no-store"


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
        entry["module"]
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


# ── the hints that let a page fetch its modules as one flat set ──

PRELOAD = re.compile(r'<link rel="modulepreload" href="([^"]+)">')


def graph_of(static: Path, *entries: str, cache: bool = True) -> list[str]:
    return ModuleGraph([static], StaticUrls("v0123456789ab"), cache=cache)(*entries)


def test_the_graph_lists_what_the_entry_imports_level_by_level_each_file_once(
    tmp_path: Path,
) -> None:
    js = tmp_path / "js"
    write(
        js / "main.js",
        'import { a } from "./a.js";\nimport {\n  b,\n  c,\n} from "./sub/b.js";\nimport "./side.js";\nexport * from "./re.js";\n',
    )
    write(js / "a.js", 'import { c } from "./sub/c.js";\nexport const a = c;\n')
    write(
        js / "sub" / "b.js",
        'import { a } from "../a.js";\nimport { c } from "./c.js";\nexport const b = 1, c2 = c, a2 = a;\n',
    )
    write(js / "sub" / "c.js", "export const c = 1;\n")
    write(js / "side.js", "document.title = 'x';\n")
    write(js / "re.js", "export const r = 1;\n")
    found = graph_of(tmp_path, "js/main.js")
    base = "/static/v0123456789ab/js/"
    assert found == [
        base + name for name in ("main.js", "a.js", "sub/b.js", "side.js", "re.js", "sub/c.js")
    ]
    assert (
        graph_of(tmp_path, "/static/js/main.js", "js/a.js") == found
    )  # the URL of a slot and a second entry that is part of the first


def test_the_graph_leaves_out_what_is_not_a_static_import_of_a_file(tmp_path: Path) -> None:
    js = tmp_path / "js"
    write(
        js / "main.js",
        '// import { x } from "./commented.js";\n'
        '/* import { y } from "./block.js"; */\n'
        'import { here } from "./here.js";\n'
        'import { gone } from "./gone.js";\n'  # no such file: a hint for it would cost a request that fails
        'import { away } from "../../outside.js";\n'
        'import { bare } from "some-package";\n'
        'const later = () => import("./later.js");\n'  # only when something happens: not the first screen
        '/** @param {import("./typed.js").Typed} t */\n'
        'const text = "see https://example.org/a//b";\n',
    )
    for name in ("here", "later", "commented", "block", "typed"):
        write(js / f"{name}.js", f"export const {name} = 1;\n")
    write(tmp_path / "outside.js", "export const away = 1;\n")
    assert graph_of(tmp_path, "js/main.js") == [
        "/static/v0123456789ab/js/main.js",
        "/static/v0123456789ab/js/here.js",
    ]
    assert graph_of(tmp_path, "js/nothing.js") == []


def test_lazy_edges_are_listed_apart_and_never_in_the_closure_or_the_links(tmp_path: Path) -> None:
    js = tmp_path / "js"
    write(
        js / "main.js",
        'import "./here.js";\n'
        'const a = () => import("./later.js");\n'
        "const b = () => import('../js/sub/other.js');\n"
        'const c = () => import("./gone.js");\n'  # no such file
        'const d = () => import("node:fs");\n'  # not a relative path
        "const e = (x) => import(x);\n"  # computed
        "const f = (x) => import(`./${x}.js`);\n"
        '// const g = () => import("./commented.js");\n'
        '/** @param {import("./typed.js").Typed} t */\n',
    )
    write(js / "here.js", 'const h = () => import("./deep.js");\n')
    for name in ("later", "sub/other", "deep", "commented", "typed"):
        write(js / f"{name}.js", "export const x = 1;\n")
    graph = ModuleGraph([tmp_path], StaticUrls("v0123456789ab"))
    assert [(e.source, e.specifier, e.target) for e in graph.lazy_edges("js/main.js")] == [
        ("js/main.js", "./later.js", "js/later.js"),
        ("js/main.js", "../js/sub/other.js", "js/sub/other.js"),
        ("js/main.js", "./gone.js", None),
        ("js/main.js", "node:fs", None),
        ("js/main.js", None, None),
        ("js/main.js", None, None),
        ("js/here.js", "./deep.js", "js/deep.js"),
    ]
    base = "/static/v0123456789ab/js/"
    assert graph("js/main.js") == [base + "main.js", base + "here.js"]
    assert PRELOAD.findall(str(graph.links("js/main.js"))) == [base + "main.js", base + "here.js"]
    assert graph.stats("js/main.js").modules == 2


def test_a_chunk_is_the_closure_of_its_root_and_a_page_lists_the_chunks_it_can_load(
    tmp_path: Path,
) -> None:
    js = tmp_path / "js"
    write(js / "main.js", 'import "./shared.js";\nconst a = () => import("./big.js");\n')
    write(js / "shared.js", "export const s = 1;\n")
    write(
        js / "big.js",
        'import "./shared.js";\nimport "./part.js";\nconst b = () => import("./inner.js");\n',
    )
    write(js / "part.js", "export const p = 1;\n")
    write(js / "inner.js", 'import "./part.js";\n')
    graph = ModuleGraph([tmp_path], StaticUrls("v0123456789ab"))
    base = "/static/v0123456789ab/js/"
    assert graph.chunk("js/big.js") == [base + name for name in ("big.js", "shared.js", "part.js")]
    assert graph.chunk("js/nothing.js") == []
    assert graph.chunks_for(
        "/static/js/main.js"
    ) == {  # the chunk of a chunk is a chunk of the page
        "js/big.js": graph.chunk("js/big.js"),
        "js/inner.js": [base + "inner.js", base + "part.js"],
    }
    assert graph.chunks_for("js/shared.js") == {}


def test_a_chunk_root_that_the_page_imports_statically_is_still_listed_as_a_chunk(
    tmp_path: Path,
) -> None:
    js = tmp_path / "js"
    write(js / "main.js", 'import "./x.js";\nconst a = () => import("./x.js");\n')
    write(js / "x.js", "")
    graph = ModuleGraph([tmp_path], StaticUrls("v0123456789ab"))
    assert list(graph.chunks_for("js/main.js")) == ["js/x.js"]
    assert "js/x.js" in graph.paths("js/main.js")


def test_the_graph_reads_the_directories_in_order_and_each_file_by_the_first_that_has_it(
    tmp_path: Path,
) -> None:
    write(tmp_path / "core" / "js" / "main.js", 'import "./x.js";\n')
    write(tmp_path / "core" / "js" / "x.js", 'import "./core-only.js";\n')
    write(tmp_path / "core" / "js" / "core-only.js", "")
    write(
        tmp_path / "dist" / "js" / "x.js", 'import "./dist-only.js";\n'
    )  # the second directory's copy is never served
    write(tmp_path / "dist" / "js" / "dist-only.js", "")
    write(tmp_path / "dist" / "js" / "added.js", 'import "./x.js";\n')
    graph = ModuleGraph([tmp_path / "core", tmp_path / "dist"], StaticUrls("v0123456789ab"))
    assert [u.rsplit("/", 1)[1] for u in graph("js/main.js", "js/added.js")] == [
        "main.js",
        "x.js",
        "core-only.js",
        "added.js",
    ]


def test_the_graph_is_made_once_per_build_and_read_again_in_development(tmp_path: Path) -> None:
    write(tmp_path / "js" / "main.js", 'import "./a.js";\n')
    write(tmp_path / "js" / "a.js", "")
    write(tmp_path / "js" / "b.js", "")
    once = ModuleGraph([tmp_path], StaticUrls("v0123456789ab"))
    again = ModuleGraph([tmp_path], StaticUrls("v0123456789ab"), cache=False)
    assert len(once("js/main.js")) == len(again("js/main.js")) == 2
    write(tmp_path / "js" / "main.js", 'import "./a.js";\nimport "./b.js";\n')
    assert len(once("js/main.js")) == 2
    assert len(again("js/main.js")) == 3


def test_the_board_and_the_editors_name_their_modules_for_the_browser_to_fetch_at_once(
    client: TestClient,
) -> None:
    board = PRELOAD.findall(client.get("/").text)
    assert board[0].endswith("/js/tasks/main.js")  # the page's own module first
    assert any(url.endswith("/js/main.js") for url in board)  # the shell's script
    assert any(url.endswith("/js/tasks/main.js") for url in board)
    assert any(url.endswith("/js/tasks/board.js") for url in board)  # a module far down the imports
    assert len(board) == len(set(board)) > 100
    editor = PRELOAD.findall(client.get("/pipelines").text)  # the list of the pipelines
    assert any(url.endswith("/js/editor/list.js") for url in editor)
    pipeline = client.post("/api/pipelines", json={"name": "Flow"}).json()
    opened = PRELOAD.findall(client.get(f"/pipelines/{pipeline['slug']}").text)
    assert any(url.endswith("/js/editor/editor-main.js") for url in opened)
    assert any(url.endswith("/js/editor/editor.js") for url in opened)


def test_every_hint_of_every_page_names_a_file_the_app_serves_under_the_build_of_the_page(
    client: TestClient,
) -> None:
    named = 0
    for path in page_paths():
        response = client.get(path, follow_redirects=False)
        if response.status_code != 200 or "text/html" not in response.headers["content-type"]:
            continue
        hints = PRELOAD.findall(response.text)
        builds = {re.match(rf"/static/({BUILD})/", url).group(1) for url in hints}  # type: ignore[union-attr]
        assert len(builds) <= 1, path
        for url in hints:
            assert client.get(url).headers["cache-control"] == IMMUTABLE, (path, url)
        entry = re.search(r'<script type="module" src="([^"]+)"', response.text)
        if entry and hints:
            assert entry.group(1) in hints, path  # the page's own script is among the hints
        named += len(hints)
    assert named > 300


# ── the mount alone, without SecurityHeaders ──


def test_a_miss_under_the_current_build_leaves_the_mount_as_no_store_never_immutable(
    tmp_path: Path,
) -> None:
    """ADR-194 5.2, stated by the mount itself: SecurityHeaders would repair any value, so this runs without it. A 404 that is
    raised (no such file) and a 404 that is an answer (the ``404.html`` of the html mode) both leave as ``no-store``; only a real
    file is ``immutable``."""
    write(tmp_path / "static" / "js" / "x.js", "export const x = 1;\n")
    client, build = mounted([tmp_path / "static"])
    assert client.get(f"/static/{build}/js/x.js").headers["cache-control"] == IMMUTABLE
    missing = client.get(f"/static/{build}/js/missing.js")
    assert missing.status_code == 404
    assert missing.headers["cache-control"] == "no-store"

    write(tmp_path / "html" / "404.html", "<p>none</p>")
    build = fingerprint([tmp_path / "html"], fallback="1")
    mount = static_files([tmp_path / "html"], build=build, immutable=True)
    assert mount is not None
    mount.html = True
    app = FastAPI()
    app.mount("/static", mount)
    answered = TestClient(app).get(f"/static/{build}/gone.html")
    assert answered.status_code == 404 and answered.text == "<p>none</p>"
    assert answered.headers["cache-control"] == "no-store"
