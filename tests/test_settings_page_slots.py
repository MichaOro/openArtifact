"""The slots of the settings pages (ADR-131, addendum 23): the blocks inside a tab of the personal settings, the blocks and the row actions
of the providers page, the blocks of the credentials page (additive only, the built-in block locked) and the documents of the handbook.
Distribution 0 alone is pinned by ``tests/test_assets_golden.py``; here a foreign distribution fills each slot and the layout hides."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import sqlite3
import subprocess
from collections.abc import Callable, Generator, Iterator
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.distribution import build_core
from openartifact.handbook import documents, store, sync
from openartifact.handbook.documents import documents_of
from openartifact.handbook.sync import Download, SyncSettings
from openartifact.ui import regions as ui_regions
from openartifact.ui.regions import credentials, providers
from openartifact.ui.regions import settings as personal
from openartifact_core import Distribution, DistributionContext, PageComponent, contribute_assets
from tests.golden_support import without_build
from tests.handbook_sync_support import archive, pages

ROOT = Path(__file__).parent.parent
JS = ROOT / "openartifact" / "static" / "js"
BLOCK = re.compile(r'<script type="application/json" id="page-modules">(.*?)</script>', re.S)


@pytest.fixture
def templates(tmp_path: Path) -> Path:
    """The templates of a foreign distribution: each block says where it is by a data attribute."""
    folder = tmp_path / "templates" / "regions"
    folder.mkdir(parents=True)
    for name in ("extra", "other"):
        (folder / f"{name}.html").write_text(
            f'<div data-block="{name}">{{{{ t("extra.line") }}}}</div>'
        )
    locales = tmp_path / "locales"
    locales.mkdir()
    (locales / "en.json").write_text('{"extra.line": "Extra block"}')
    return tmp_path


def extra(
    templates: Path,
    slot: str,
    *,
    key: str = "extra",
    order: int = 150,
    config: dict[str, object] | None = None,
    module: str = "",
    name: str = "extra",
    template: str = "regions/extra.html",
    adapt: str = "ordered",
) -> Distribution:
    def register(ctx: DistributionContext) -> None:
        ctx.contribute(
            slot,
            key,
            PageComponent(template, module=module, config=config),
            order=order,
            adapt=adapt,
        )
        contribute_assets(ctx, templates=templates / "templates", locales=templates / "locales")

    return Distribution(name, "0.1", register, needs=("openartifact",))


@pytest.fixture
def start(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Generator[Callable[..., TestClient], None, None]:
    def make(*found: Distribution, layout: str = "") -> TestClient:
        monkeypatch.setattr("openartifact.distribution.discover", lambda group: list(found))
        monkeypatch.chdir(migrated_settings.data_dir)
        settings = migrated_settings
        if layout:
            path = tmp_path / "layout.yaml"
            path.write_text(layout)
            settings = migrated_settings.model_copy(update={"layout": str(path)})
        client = TestClient(_create_app(settings))
        client.__enter__()
        started.append(client)
        return client

    started: list[TestClient] = []
    yield make
    for client in reversed(started):
        client.__exit__(None, None, None)


def refused(client: TestClient) -> list[str]:
    rows = client.get("/api/startup-findings").json()
    return sorted(r["subject"] for r in rows if r["code"] == "layout_hide_refused")


# ── the blocks inside a tab of the personal settings ─────────────────────────────────────────────────────────


def panel(page: str, tab: str) -> str:
    """The text of the panel of ``tab``: from its opening tag to the next panel (or the end of the card)."""
    start = page.index(f'id="st-panel-{tab}"')
    rest = page[start + 1 :]
    end = re.search(
        r'<section role="tabpanel"|<p class="form-error" role="alert" hidden data-form-error', rest
    )
    return page[start : start + 1 + (end.start() if end else len(rest))]


def test_a_block_is_drawn_at_the_end_of_the_tab_it_names_and_in_no_other(
    start: Callable[..., TestClient], templates: Path
) -> None:
    client = start(extra(templates, personal.SECTIONS_SLOT, order=300, config={"tab": "assistant"}))
    page = client.get("/settings/personal").text
    assistant = panel(page, "assistant")
    assert assistant.count('data-block="extra"') == 1 and "Extra block" in assistant
    # after the handbook block of the tab (order 100), before the end of the panel
    assert assistant.index("data-handbook-panel") < assistant.index('data-block="extra"')
    for tab in ("general", "storage", "execution", "runtimes"):
        assert 'data-block="extra"' not in panel(page, tab)


def test_the_number_decides_where_in_the_tab_and_a_block_without_a_tab_is_not_drawn(
    start: Callable[..., TestClient], templates: Path
) -> None:
    first = extra(templates, personal.SECTIONS_SLOT, order=50, config={"tab": "storage"})
    lost = extra(templates, personal.SECTIONS_SLOT, key="lost", name="lost", config=None)
    page = start(first, lost).get("/settings/personal").text
    storage = panel(page, "storage")
    assert storage.index('data-block="extra"') < storage.index("data-storage-panel")
    assert page.count('data-block="extra"') == 1  # the other one names no tab: it is nowhere


def test_the_layout_hides_a_built_in_block_and_the_tab_with_the_rest_of_its_page_stays(
    start: Callable[..., TestClient],
) -> None:
    client = start(layout=f"hide:\n  {personal.SECTIONS_SLOT}: [storage-database, handbook]\n")
    page = client.get("/settings/personal").text
    assert "data-storage-panel" not in page and "data-handbook-panel" not in page
    assert 'id="st-panel-storage"' in page and 'data-form="storage"' in page
    assert 'id="st-panel-assistant"' in page and "data-assistant-settings" in page


def test_a_block_with_a_module_is_in_the_manifest_of_the_slot(
    start: Callable[..., TestClient], templates: Path
) -> None:
    part = extra(
        templates,
        personal.SECTIONS_SLOT,
        order=300,
        module="/static/extra/block.js",
        config={"tab": "assistant"},
    )
    page = start(part).get("/settings/personal").text
    found = BLOCK.search(page)
    assert found is not None
    slot = json.loads(found.group(1))["slots"][personal.SECTIONS_SLOT]
    assert [e["key"] for e in slot["entries"]] == ["extra"]
    assert (
        slot["order"] == ["storage-database", "handbook", "extra"] or slot["order"][-1] == "extra"
    )


# ── the providers page ───────────────────────────────────────────────────────────────────────────────────────


def test_a_block_stands_after_the_providers_block_and_before_the_dialogs(
    start: Callable[..., TestClient], templates: Path
) -> None:
    page = start(extra(templates, providers.SECTIONS_SLOT)).get("/settings/providers").text
    assert page.index("data-provider-empty") < page.index('data-block="extra"')
    assert page.index('data-block="extra"') < page.index('id="provider-modal"')
    assert "Extra block" in page


def test_a_row_action_is_a_module_only_part_that_stands_after_the_built_in_ones(
    start: Callable[..., TestClient], templates: Path
) -> None:
    part = extra(
        templates,
        providers.ROW_ACTIONS_SLOT,
        order=500,
        module="/static/extra/row.js",
        template="",
    )
    page = start(part).get("/settings/providers").text
    found = BLOCK.search(page)
    assert found is not None
    slot = json.loads(without_build(found.group(1)))["slots"][providers.ROW_ACTIONS_SLOT]
    assert slot["order"] == ["test", "refresh-models", "edit", "delete", "extra"]
    assert [e["module"] for e in slot["entries"]] == ["/static/extra/row.js"]
    assert "/static/js/agents/providers-page.js" in without_build(page)


def test_the_built_in_row_actions_are_ordered_so_the_layout_cannot_hide_them(
    start: Callable[..., TestClient],
) -> None:
    layout = f"hide:\n  {providers.ROW_ACTIONS_SLOT}: [delete, test]\n  {providers.SECTIONS_SLOT}: [providers]\n"
    client = start(layout=layout)
    assert refused(client) == sorted(
        [
            f"{providers.ROW_ACTIONS_SLOT} delete",
            f"{providers.ROW_ACTIONS_SLOT} test",
            f"{providers.SECTIONS_SLOT} providers",
        ]
    )
    assert "data-provider-list" in client.get("/settings/providers").text


# ── the credentials page: additive only, the built-in block is locked ────────────────────────────────────────


def test_a_block_is_added_to_the_credentials_page_and_the_built_in_block_stays_first(
    start: Callable[..., TestClient], templates: Path
) -> None:
    page = start(extra(templates, credentials.SECTIONS_SLOT)).get("/settings/credentials").text
    assert page.index("data-cred-tabs") < page.index('data-block="extra"')
    assert page.index('data-block="extra"') < page.index('id="token-modal"')


def test_the_built_in_block_of_the_credentials_page_cannot_be_hidden_and_it_is_a_finding(
    start: Callable[..., TestClient],
) -> None:
    client = start(layout=f"hide:\n  {credentials.SECTIONS_SLOT}: [credentials]\n")
    page = client.get("/settings/credentials").text
    assert "data-cred-tabs" in page and 'data-list="external"' in page
    assert refused(client) == [f"{credentials.SECTIONS_SLOT} credentials"]
    core = client.app.state.core  # type: ignore[attr-defined]
    assert [c.adapt for c in core.contributions(credentials.SECTIONS_SLOT)] == ["locked"]


def test_a_layout_may_put_a_block_of_another_distribution_before_the_built_in_one_but_the_page_keeps_its_block(
    start: Callable[..., TestClient], templates: Path
) -> None:
    layout = f"{credentials.SECTIONS_SLOT}: [extra]\n"
    page = (
        start(extra(templates, credentials.SECTIONS_SLOT), layout=layout)
        .get("/settings/credentials")
        .text
    )
    assert page.index('data-block="extra"') < page.index("data-cred-tabs")


def test_credential_types_are_no_slot() -> None:
    names = [s.name for s in build_core().slots()]
    assert not [
        n
        for n in names
        if n.startswith("openartifact.credentials.") and n != credentials.SECTIONS_SLOT
    ]


# ── the registry and the two sides of the client slots ───────────────────────────────────────────────────────


def test_the_registry_lists_the_new_slots_with_their_page() -> None:
    described = {s["name"]: s["description"] for s in build_core().describe()["slots"]}
    for slot, page in (
        (personal.SECTIONS_SLOT, personal.PAGE),
        (providers.SECTIONS_SLOT, providers.PAGE),
        (providers.ROW_ACTIONS_SLOT, providers.PAGE),
        (credentials.SECTIONS_SLOT, credentials.PAGE),
    ):
        assert f"page region of {page}" in described[slot]
    assert documents.SLOT in described
    assert ui_regions  # the package of the page regions


@pytest.mark.skipif(shutil.which("node") is None, reason="node is needed to read the JS side")
def test_the_built_in_keys_of_the_client_slots_are_those_of_the_servers_regions() -> None:
    script = (
        "import * as p from './agents/providers-slots.js'; import * as s from './settings/personal-tabs.js';"
        "console.log(JSON.stringify({ rows: [p.ROW_ACTIONS_SLOT, p.BUILTIN_ROW_ACTIONS], sections: [p.SECTIONS_SLOT, p.BUILTIN_SECTIONS],"
        " personal: [s.SECTIONS_SLOT, s.BUILTIN_SECTIONS] }));"
    )
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=JS,
        capture_output=True,
        text=True,
        check=True,
    )
    js = json.loads(done.stdout)
    core = build_core()

    def keys(slot: str) -> list[str]:
        return [c.key for c in core.contributions(slot)]

    for slot, built_in in (js["rows"], js["sections"], js["personal"]):
        assert built_in == keys(slot)


# ── the handbook documents ───────────────────────────────────────────────────────────────────────────────────


def doc(id: str, body: str = "Text about a quokka.") -> str:
    return f"---\nid: {id}\ntitle: A page\nsummary: One sentence.\norder: 50\nsince: 0.1.0\n---\n\n{body}\n"


def notes(folder: Path, *files: tuple[str, str], name: str = "extra") -> Distribution:
    folder.mkdir(parents=True, exist_ok=True)
    for file, text in files:
        (folder / file).write_text(text)

    def register(ctx: DistributionContext) -> None:
        ctx.contribute(documents.SLOT, "docs", folder)

    return Distribution(name, "0.1", register, needs=("openartifact",))


def test_documents_of_a_distribution_are_read_in_order(tmp_path: Path) -> None:
    folder = tmp_path / "docs"
    core = build_core(
        [notes(folder, ("extra-one.md", doc("extra-one")), ("extra-two.md", doc("extra-two")))]
    )
    assert [p.id for p in documents_of(core)] == ["extra-one", "extra-two"]
    assert documents_of(build_core()) == []


@pytest.mark.parametrize(
    ("files", "reason"),
    [
        ((("one.md", doc("one")),), "its id has to start with 'extra-'"),
        ((("extra-x.md", doc("extra-y")),), "must equal the file name"),
        ((("extra-x.md", "no front matter"),), "no front matter"),
    ],
    ids=["no-prefix", "id-differs-from-file", "no-front-matter"],
)
def test_a_document_that_is_wrong_refuses_its_distribution_as_a_finding(
    start: Callable[..., TestClient],
    tmp_path: Path,
    files: tuple[tuple[str, str], ...],
    reason: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = start(notes(tmp_path / "docs", *files))
    state = client.app.state  # type: ignore[attr-defined]
    assert [r.name for r in state.core.refused] == ["extra"]
    assert (
        reason in caplog.text
    )  # the whole sentence is in the log, the finding keeps the short one
    assert state.handbook_documents == []


def test_a_value_that_is_no_directory_refuses_the_distribution_as_a_finding(
    start: Callable[..., TestClient],
) -> None:
    def register(ctx: DistributionContext) -> None:
        ctx.contribute(documents.SLOT, "docs", "not a path")

    client = start(Distribution("extra", "0.1", register, needs=("openartifact",)))
    assert "are no directory" in client.app.state.core.refused[0].reason  # type: ignore[attr-defined]


@pytest.fixture
def conn(migrated_settings: Settings) -> Iterator[sqlite3.Connection]:
    path = migrated_settings.data_dir / migrated_settings.database_filename
    with closing(sqlite3.connect(path, isolation_level=None, check_same_thread=False)) as c:
        yield c


class Server:
    def __init__(self, body: bytes) -> None:
        self.body = body

    async def __call__(self, url: str, etag: str | None, limit: int) -> Download:
        return Download(304, '"v1"', b"") if etag == '"v1"' else Download(200, '"v1"', self.body)


def run(
    conn: sqlite3.Connection, fetch: Server, extra_pages: list[object], etag: str | None = None
) -> sync.SyncResult:
    return asyncio.run(sync.sync(conn, SyncSettings(etag=etag), fetch, extra_pages))  # type: ignore[arg-type]


def test_the_update_writes_the_pages_of_distributions_with_those_of_the_repository_and_the_tools_find_them(
    conn: sqlite3.Connection, migrated_settings: Settings, tmp_path: Path
) -> None:
    folder = tmp_path / "docs"
    core = build_core([notes(folder, ("extra-quokka.md", doc("extra-quokka")))])
    added = documents_of(core)
    server = Server(archive(pages()))
    result = run(conn, server, list(added))
    assert result.status == "updated" and result.pages == 4
    book = store.DbHandbook(migrated_settings.data_dir / migrated_settings.database_filename)
    assert [p.id for p, _ in book.search("quokka")] == ["extra-quokka"]
    assert [p.id for p, _ in book.search("zebra")] == [
        "getting-started"
    ]  # the repository's pages are there as before
    # the same repository and the same documents: up to date, nothing fetched again
    assert run(conn, server, list(added), etag='"v1"').status == "up_to_date"


def test_a_changed_document_is_written_although_the_repository_did_not_change(
    conn: sqlite3.Connection, migrated_settings: Settings, tmp_path: Path
) -> None:
    folder = tmp_path / "docs"
    first = documents_of(build_core([notes(folder, ("extra-quokka.md", doc("extra-quokka")))]))
    server = Server(archive(pages()))
    assert run(conn, server, list(first)).status == "updated"
    (folder / "extra-quokka.md").write_text(doc("extra-quokka", "Now about a wombat."))
    (folder / "extra-new.md").write_text(doc("extra-new"))
    again = documents_of(build_core([notes(folder)]))
    assert run(conn, server, list(again), etag='"v1"').status == "updated"
    book = store.DbHandbook(migrated_settings.data_dir / migrated_settings.database_filename)
    assert [p.id for p, _ in book.search("wombat")] == ["extra-quokka"]
    assert "extra-new" in book.pages


def test_without_documents_the_update_is_what_it_was(conn: sqlite3.Connection) -> None:
    server = Server(archive(pages()))
    assert run(conn, server, []).pages == 3
    assert run(conn, server, [], etag='"v1"').status == "up_to_date"
