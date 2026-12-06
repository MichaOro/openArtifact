"""A page region (ADR-131, addendum 18): the owner of a page declares a slot for a list on it, a distribution that needs the owner adds
parts to it, and the page draws them in order and links their stylesheets on that page only. The proof page is the tabs of the
personal settings (``openartifact.settings.tabs``); its built-in markup is pinned by ``tests/test_assets_golden.py``."""

from __future__ import annotations

import re
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact import i18n
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.distribution import build_core
from openartifact.ui.regions.settings import PAGE, TABS_SLOT
from openartifact_core import (
    Distribution,
    DistributionContext,
    PageComponent,
    Registry,
    contribute_assets,
    format_tree,
    region_styles,
)
from tests.golden_support import without_build

STYLESHEET = "/static/css/extra-tab.css"
TABS = re.compile(r'<button type="button" class="task-tab" role="tab" id="st-tab-(\w+)"')
PANELS = re.compile(r'<section role="tabpanel" id="st-panel-(\w+)"')


@pytest.fixture
def parts(tmp_path: Path) -> Generator[tuple[Path, Path], None, None]:
    """The templates and texts of a foreign distribution: a tab with a panel, its words through ``t()``."""
    templates = tmp_path / "templates"
    (templates / "regions").mkdir(parents=True)
    (templates / "regions" / "extra_tab.html").write_text(
        '<button type="button" class="task-tab" role="tab" id="st-tab-extra" data-tab="extra" '
        'aria-controls="st-panel-extra" aria-selected="false">{{ t(\'extra.tab\') }}</button>\n'
    )
    (templates / "regions" / "extra_panel.html").write_text(
        '<section role="tabpanel" id="st-panel-extra" aria-labelledby="st-tab-extra" class="st-panel" hidden>'
        "{{ t('extra.panel') }}</section>\n"
    )
    locales = tmp_path / "locales"
    locales.mkdir()
    (locales / "en.json").write_text('{"extra.tab": "Extra", "extra.panel": "Extra panel text"}')
    (locales / "de.json").write_text('{"extra.tab": "Zusatz", "extra.panel": "Zusatztext"}')
    yield templates, locales
    i18n.reload()


def extra(
    parts: tuple[Path, Path], *, order: int = 250, component: Any = None, name: str = "extra"
) -> Distribution:
    templates, locales = parts
    part = component or PageComponent(
        "regions/extra_tab.html",
        stylesheet=STYLESHEET,
        config={"panel": "regions/extra_panel.html"},
    )

    def register(ctx: DistributionContext) -> None:
        ctx.contribute(TABS_SLOT, "extra", part, order=order)
        contribute_assets(ctx, templates=templates, locales=locales)

    return Distribution(name, "0.1", register, needs=("openartifact",))


@pytest.fixture
def start(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> Generator[Callable[..., TestClient], None, None]:
    def make(*found: Distribution) -> TestClient:
        monkeypatch.setattr("openartifact.distribution.discover", lambda group: list(found))
        monkeypatch.chdir(migrated_settings.data_dir)
        client = TestClient(_create_app(migrated_settings))
        client.__enter__()
        started.append(client)
        return client

    started: list[TestClient] = []
    yield make
    for client in reversed(started):
        client.__exit__(None, None, None)


# ── the component ────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("field", ["stylesheet", "module"])
@pytest.mark.parametrize(
    "url", ["/css/x.css", "https://x.example/x.css", "/static/../x.css", "/static//x"]
)
def test_a_component_links_only_under_static(field: str, url: str) -> None:
    with pytest.raises(ValueError, match="lies under /static/"):
        PageComponent("regions/x.html", **{field: url})  # type: ignore[arg-type]


def test_a_component_names_its_template_and_is_frozen() -> None:
    with pytest.raises(ValueError, match="names the template"):
        PageComponent("")
    part = PageComponent("regions/x.html", "/static/css/x.css", "/static/js/x.js", {"panel": "p"})
    assert (part.stylesheet, part.module, part.config) == (
        "/static/css/x.css",
        "/static/js/x.js",
        {"panel": "p"},
    )
    with pytest.raises(AttributeError):
        part.template = "other"  # type: ignore[misc]


# ── the declaration ──────────────────────────────────────────────────────────────────────────────────────────


def test_distribution_0_declares_the_region_with_its_built_ins_and_the_registry_shows_page_and_contract() -> (
    None
):
    core = build_core()
    keys = [c.key for c in core.contributions(TABS_SLOT)]
    assert keys == ["general", "storage", "execution", "runtimes", "assistant"]
    (slot,) = [s for s in core.describe()["slots"] if s["name"] == TABS_SLOT]
    assert f"page region of {PAGE}" in slot["description"]
    assert "contract:" in slot["description"] and "role=tab" in slot["description"]
    assert f"page region of {PAGE}" in format_tree(core.describe())


def test_the_region_belongs_to_distribution_0_so_a_distribution_has_to_need_it(
    parts: tuple[Path, Path],
) -> None:
    lonely = Distribution("lonely", "0.1", extra(parts).register)  # no needs
    core = build_core([lonely])
    assert [r.name for r in core.refused] == ["lonely"]
    assert "name it in needs" in core.refused[0].reason


def test_a_region_stylesheet_belongs_to_the_page_of_its_region(parts: tuple[Path, Path]) -> None:
    core: Registry = build_core([extra(parts)])
    assert region_styles(core, PAGE) == [STYLESHEET]
    assert region_styles(core, "board") == []
    assert region_styles(build_core(), PAGE) == []


def test_a_part_that_is_only_a_module_has_no_template_and_the_server_draws_nothing_for_it(
    start: Callable[..., TestClient], parts: tuple[Path, Path]
) -> None:
    with pytest.raises(ValueError, match="names the template"):
        PageComponent("", stylesheet="/static/css/x.css")  # a stylesheet alone is no part
    part = PageComponent("", module="/static/extra/tab.js")
    assert part.template == ""
    client = start(extra(parts, component=part))
    page = client.get("/settings/personal").text
    assert TABS.findall(page) == ["general", "storage", "execution", "runtimes", "assistant"]
    assert "/static/extra/tab.js" in without_build(page)  # in the manifest: the client runs it


# ── the page ─────────────────────────────────────────────────────────────────────────────────────────────────


def test_a_part_of_a_foreign_distribution_sits_at_its_number_with_its_words_and_its_stylesheet_on_that_page_only(
    start: Callable[..., TestClient], parts: tuple[Path, Path]
) -> None:
    client = start(extra(parts))
    page = without_build(client.get("/settings/personal").text)
    # 250: after Storage (200), before Execution (300), tab and panel alike
    expected = ["general", "storage", "extra", "execution", "runtimes", "assistant"]
    assert TABS.findall(page) == expected
    assert PANELS.findall(page) == expected
    assert ">Extra</button>" in page and "Extra panel text" in page
    de = client.get("/settings/personal", headers={"Accept-Language": "de"}).text
    assert ">Zusatz</button>" in de and "Zusatztext" in de
    # the stylesheet: after the shell's, before the page's own; only on this page
    links = re.findall(r'<link rel="stylesheet" href="([^"]+)">', page)
    assert links.index(STYLESHEET) < links.index("/static/css/settings.css")
    assert links.index(STYLESHEET) > links.index("/static/css/modal.css")
    for other in ("/", "/pipelines", "/executions", "/settings/providers"):
        assert STYLESHEET not in client.get(other).text


def test_layout_can_put_the_part_first(
    migrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    parts: tuple[Path, Path],
    tmp_path: Path,
) -> None:
    layout = tmp_path / "layout.yaml"
    layout.write_text(f"{TABS_SLOT}:\n  - extra\n")
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [extra(parts)])
    monkeypatch.chdir(migrated_settings.data_dir)
    with TestClient(
        _create_app(migrated_settings.model_copy(update={"layout": str(layout)}))
    ) as client:
        assert TABS.findall(client.get("/settings/personal").text)[0] == "extra"


# ── a malformed part is refused with its distribution ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("component", "reason"),
    [
        ("not a component", "is no PageComponent"),
        (PageComponent("regions/missing.html"), "does not exist"),
    ],
    ids=["wrong-value", "missing-template"],
)
def test_a_malformed_part_of_a_foreign_distribution_refuses_it_whole_as_a_startup_finding(
    start: Callable[..., TestClient], parts: tuple[Path, Path], component: Any, reason: str
) -> None:
    client = start(extra(parts, component=component))
    page = client.get("/settings/personal").text
    assert TABS.findall(page) == ["general", "storage", "execution", "runtimes", "assistant"]
    state = client.app.state  # type: ignore[attr-defined]
    assert [r.name for r in state.core.refused] == ["extra"]
    (found,) = client.get("/api/startup-findings").json()
    assert found["code"] == "distribution_refused"
    assert found["subject"] == "extra"
    assert "fail closed" in found["message"]
    assert reason in state.core.refused[0].reason
