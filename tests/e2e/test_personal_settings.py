"""The Personal settings page and the setting *Mark resolved references* in the browser: the sidebar has the entry and marks it,
the switch is saved when it is changed, the board's cards and the artifact dialog mark the text a ${card.x} stands for (and the
dialog shows its legend in the rail's foot) while it is on, and both follow the switch live."""

from __future__ import annotations

import re
from collections.abc import Iterator
from urllib.parse import urlparse

import pytest
from playwright.sync_api import ConsoleMessage, Page, Route, expect

from tests.e2e.conftest import BACKEND_DIR, _serve
from tests.e2e.helpers import Board, eventually

URL = "/api/settings/personal"
SWITCH = "Mark resolved references"


@pytest.fixture
def card(board: Board) -> Iterator[Board]:
    """A board with one artifact whose body has a reference; the personal setting is off again afterwards."""
    fields = [{"name": "secret", "label": "Secret", "kind": "text"}]
    board.api.put("/api/artifact-fields", json={"fields": fields}).raise_for_status()
    board.api.post(
        "/api/tasks",
        json={
            "title": "Marked",
            "body": "The word is ${card.secret}.",
            "fields": {"secret": "bye"},
        },
    ).raise_for_status()
    board.api.put(URL, json={"mark_resolved_references": False}).raise_for_status()
    yield board
    board.api.put(URL, json={"mark_resolved_references": False})


def test_the_personal_page_has_its_entry_and_saves_the_switch_when_it_is_changed(
    card: Board, base_url: str
) -> None:
    page = card.page
    page.goto(f"{base_url}/settings/personal")
    entry = page.locator('.nav-link[href="/settings/personal"]')
    expect(entry).to_have_text("Personal")  # its text, not the key
    expect(entry).to_have_attribute("aria-current", "page")
    switch = page.get_by_label(SWITCH)
    expect(switch).not_to_be_checked()
    switch.check()
    eventually(lambda: card.api.get(URL).json()["mark_resolved_references"], True)
    expect(page.locator("[data-status]")).to_have_text("Saved.")
    page.reload()
    expect(page.get_by_label(SWITCH)).to_be_checked()  # kept


def test_resolved_text_is_marked_with_a_legend_only_while_the_setting_is_on_and_follows_it_live(
    card: Board,
) -> None:
    card.open()
    body = card.card("Marked").locator(".task-card__body")
    expect(body).to_have_text("The word is bye.")
    expect(body.locator("mark.resolved-ref")).to_have_count(0)  # off: plain text
    dialog = card.open_card("Marked")
    view = dialog.root.locator("[data-view-body]")
    expect(view.locator("mark.resolved-ref")).to_have_count(0)
    expect(dialog.root.locator(".resolved-legend")).to_be_hidden()
    # on: the server sends the segments, the card and the dialog mark the filled in word, live, with the dialog open
    card.api.put(URL, json={"mark_resolved_references": True}).raise_for_status()
    expect(view.locator("mark.resolved-ref")).to_have_text(["bye"])
    expect(view).to_have_text("The word is bye.")  # the same words, only marked
    # the legend is a small passive line in the foot of the rail, next to its expand button, and only while the rail is expanded
    legend = dialog.root.locator(".card-nav__foot .resolved-legend")
    expect(legend).to_be_hidden()  # the rail is collapsed
    dialog.root.locator("[data-card-nav-toggle]").click()
    expect(legend).to_be_visible()
    expect(legend).to_have_text("Resolved")
    expect(legend).to_have_attribute("title", "Resolved reference")
    expect(legend.locator(".resolved-legend__mark")).to_have_css(
        "background-color", pattern_not_transparent()
    )
    # the dark theme marks with a warm light colour (not purple on purple)
    light = view.locator("mark.resolved-ref").evaluate("e => getComputedStyle(e).backgroundColor")
    dialog.root.page.evaluate("document.documentElement.dataset.theme = 'dark'")
    dark = view.locator("mark.resolved-ref").evaluate("e => getComputedStyle(e).backgroundColor")
    assert dark != light
    red, green, blue = (float(x) for x in re.findall(r"[\d.]+", dark.split("/")[0])[:3])
    assert red > blue and green > blue and red > 0.8, (
        f"a light warm colour in the dark theme: {dark}"
    )
    dialog.root.page.evaluate("document.documentElement.dataset.theme = 'light'")
    expect(body.locator("mark.resolved-ref")).to_have_text(["bye"])
    # off again: marks and legend go
    card.api.put(URL, json={"mark_resolved_references": False}).raise_for_status()
    expect(view.locator("mark.resolved-ref")).to_have_count(0)
    expect(legend).to_be_hidden()
    expect(body.locator("mark.resolved-ref")).to_have_count(0)


def pattern_not_transparent() -> re.Pattern[str]:
    import re

    return re.compile(r"^(?!rgba\(0, 0, 0, 0\)$|transparent$).+")


def test_the_decimal_separator_is_a_select_that_is_saved_kept_and_set_back_to_the_point(
    card: Board, base_url: str
) -> None:
    """Card #454: a field with a default (the point), never emptied: choosing the comma stores it, choosing the point stores the default again."""
    page = card.page
    try:
        page.goto(f"{base_url}/settings/personal")
        select = page.get_by_label("Decimal separator")
        expect(select).to_have_value(".")  # nobody set it: the default is shown
        select.select_option(",")
        eventually(lambda: card.api.get(URL).json()["decimal_separator"], ",")
        expect(page.locator("[data-status]")).to_have_text("Saved.")
        page.reload()
        expect(page.get_by_label("Decimal separator")).to_have_value(",")  # kept
        page.get_by_label("Decimal separator").select_option(".")
        eventually(lambda: card.api.get(URL).json()["decimal_separator"], ".")
        page.reload()
        expect(page.get_by_label("Decimal separator")).to_have_value(".")
    finally:
        card.api.put(URL, json={"decimal_separator": "."})


# ── the client slot of the tabs (ADR-131, addendum 20) ───────────────────────────────────────────────────────

EXAMPLE = BACKEND_DIR / "examples" / "notes-distribution"


@pytest.fixture
def with_example(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Iterator[str]:
    """A server that has the example distribution: its source path and a minimal entry-point record are on the server's path."""
    info = tmp_path_factory.mktemp("site") / "openartifact_notes_example-0.1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: openartifact-notes-example\nVersion: 0.1.0\n"
    )
    (info / "entry_points.txt").write_text(
        "[openartifact.distributions]\nnotes = openartifact_notes_example:distribution\n"
    )
    monkeypatch.setenv("PYTHONPATH", f"{info.parent}:{EXAMPLE}")
    yield from _serve(tmp_path_factory.mktemp("data-example"))


def test_the_module_of_the_notes_tab_runs_when_the_page_loads(
    page: Page, with_example: str
) -> None:
    problems: list[str] = []
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.goto(f"{with_example}/settings/personal#notes")
    panel = page.locator("#st-panel-notes")
    expect(panel).to_be_visible()
    expect(panel.locator("[data-notes-line]")).to_have_text("Notes in this installation: 0")
    # the built-in tabs still work next to it
    page.get_by_role("tab", name="Storage").click()
    expect(page.locator("#st-panel-storage")).to_be_visible()
    expect(panel).to_be_hidden()
    assert problems == []


def test_a_page_without_a_foreign_module_has_no_manifest(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}/settings/personal")
    expect(page.locator("#page-modules")).to_have_count(0)
    expect(page.locator("#st-panel-general")).to_be_visible()


def test_a_module_that_cannot_load_is_skipped_and_the_page_still_works(
    page: Page, with_example: str
) -> None:
    """The module file is not found (blocked): the tab stays without its line, the other tabs and the form still work."""
    page.route(
        "**/static/**/notes/settings-tab.js", lambda route: route.fulfill(status=404, body="")
    )
    page.goto(f"{with_example}/settings/personal")
    expect(page.locator("#st-panel-general")).to_be_visible()
    page.get_by_role("tab", name="Notes").click()
    expect(page.locator("#st-panel-notes")).to_be_visible()
    expect(page.locator("[data-notes-line]")).to_have_text("")
    page.get_by_role("tab", name="General").click()
    expect(page.get_by_label("Mark resolved references")).to_be_visible()


# ── the storage status is asked once, and only for the Storage tab (ADR-192) ─────────────────────────────────


def _storage_requests(page: Page) -> list[str]:
    seen: list[str] = []
    page.on(
        "request",
        lambda request: (
            seen.append(request.url)
            if request.method == "GET" and request.url.endswith("/api/settings/storage")
            else None
        ),
    )
    return seen


def test_the_general_tab_is_drawn_without_the_storage_status(page: Page, base_url: str) -> None:
    """The storage status is a scan of the database: the form of General neither asks for it nor waits for it."""
    held: list[object] = []
    page.route("**/api/settings/storage", lambda route: held.append(route))  # never answered
    seen = _storage_requests(page)
    page.goto(f"{base_url}/settings/personal")
    expect(page.get_by_label(SWITCH)).to_be_visible()
    assert seen == [] and held == []  # nothing asked for it, and the form did not need it


def test_the_storage_status_is_asked_once_when_the_storage_tab_is_shown(
    page: Page, base_url: str
) -> None:
    seen = _storage_requests(page)
    page.goto(f"{base_url}/settings/personal")
    expect(page.get_by_label(SWITCH)).to_be_visible()
    assert seen == []
    page.get_by_role("tab", name="Storage").click()
    expect(page.locator("[data-storage-facts]")).to_contain_text("Database file")
    page.get_by_role("tab", name="General").click()
    page.get_by_role("tab", name="Storage").click()
    expect(page.locator("[data-storage-facts]")).to_contain_text("Database file")
    assert len(seen) == 1


def test_a_page_opened_on_the_storage_tab_asks_for_the_storage_status_once(
    page: Page, base_url: str
) -> None:
    seen = _storage_requests(page)
    page.goto(f"{base_url}/settings/personal#storage")
    expect(page.locator("[data-storage-facts]")).to_contain_text("Database file")
    expect(page.locator('input[data-field-key="storage_keep_executions"]')).to_be_visible()
    assert len(seen) == 1


# ── a tab loads its data when it is first shown (ADR-192) ────────────────────────────────────────────────────

TAB_DATA = {
    "Execution": ["/api/settings/run-limits"],
    "Assistant": [
        "/api/settings/assistant",
        "/api/settings/assistant/options",
        "/api/forms/assistant",
        "/api/settings/handbook",
    ],
}


def _tab_requests(page: Page) -> list[str]:
    seen: list[str] = []
    paths = {path for each in TAB_DATA.values() for path in each}
    page.on(
        "request",
        lambda request: (
            seen.append(urlparse(request.url).path)
            if request.method == "GET" and urlparse(request.url).path in paths
            else None
        ),
    )
    return seen


def test_the_general_tab_asks_for_nothing_of_the_other_tabs(page: Page, base_url: str) -> None:
    seen = _tab_requests(page)
    page.goto(f"{base_url}/settings/personal")
    expect(page.get_by_label(SWITCH)).to_be_visible()
    page.wait_for_load_state("networkidle")
    assert seen == []


@pytest.mark.parametrize("tab", list(TAB_DATA))
def test_a_tab_asks_for_its_data_once_when_it_is_first_shown(
    page: Page, base_url: str, tab: str
) -> None:
    seen = _tab_requests(page)
    page.goto(f"{base_url}/settings/personal")
    expect(page.get_by_label(SWITCH)).to_be_visible()
    page.get_by_role("tab", name=tab).click()
    eventually(lambda: sorted(seen), sorted(TAB_DATA[tab]), page=page)
    page.get_by_role("tab", name="General").click()
    page.get_by_role("tab", name=tab).click()
    page.wait_for_load_state("networkidle")
    assert sorted(seen) == sorted(TAB_DATA[tab])


@pytest.mark.parametrize("tab", list(TAB_DATA))
def test_a_page_opened_on_a_tab_asks_for_that_tab_only(page: Page, base_url: str, tab: str) -> None:
    seen = _tab_requests(page)
    page.goto(f"{base_url}/settings/personal#{tab.lower()}")
    eventually(lambda: sorted(seen), sorted(TAB_DATA[tab]), page=page)
    page.wait_for_load_state("networkidle")
    assert sorted(seen) == sorted(TAB_DATA[tab])


def test_the_assistant_tab_keeps_its_size_while_its_data_is_on_the_way(
    page: Page, base_url: str
) -> None:
    held: list[Route] = []
    for path in TAB_DATA["Assistant"]:
        page.route(f"**{path}", lambda route: held.append(route))
    page.goto(f"{base_url}/settings/personal")
    expect(page.get_by_label(SWITCH)).to_be_visible()
    page.get_by_role("tab", name="Assistant").click()
    eventually(lambda: len(held), len(TAB_DATA["Assistant"]), page=page)

    def below_the_notes() -> float:
        """The height from the top of the form to the foot of the panel: the warning above it is content (it appears when no provider is set), not a loading state."""
        return float(
            page.evaluate(
                "() => document.querySelector('#st-panel-assistant').getBoundingClientRect().bottom"
                " - document.querySelector('[data-assistant-form]').getBoundingClientRect().top"
            )
        )

    waiting = below_the_notes()
    for route in held:
        route.continue_()
    expect(page.locator("[data-assistant-form] [data-field-key]").first).to_be_visible()
    page.wait_for_load_state("networkidle")
    assert abs(below_the_notes() - waiting) <= 1


def test_a_retry_after_a_failed_load_reads_only_the_tabs_that_were_shown(
    page: Page, base_url: str
) -> None:
    seen = _tab_requests(page)
    page.goto(f"{base_url}/settings/personal")
    expect(page.get_by_label(SWITCH)).to_be_visible()
    page.get_by_role("tab", name="Execution").click()
    eventually(lambda: seen, ["/api/settings/run-limits"], page=page)
    page.get_by_role("tab", name="General").click()  # the address names General again
    page.route("**/api/settings/personal", lambda route: route.abort(), times=1)
    page.reload()
    expect(page.get_by_role("alert")).to_be_visible()
    seen.clear()
    page.get_by_role("button", name=re.compile("retry", re.I)).click()
    page.wait_for_load_state("networkidle")
    assert seen == []  # the reload opened General: no other tab was shown, so none is read


# ── a tab the installation hides (ADR-131, addendum 19) ──────────────────────────────────────────────────────


@pytest.fixture
def without_storage_tab(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """A server whose layout file hides the storage tab of the personal settings."""
    layout = tmp_path_factory.mktemp("layout") / "layout.yaml"
    layout.write_text("hide:\n  openartifact.settings.tabs: [storage]\n")
    yield from _serve(tmp_path_factory.mktemp("data-hidden"), layout=str(layout))


def test_a_hidden_tab_leaves_no_console_error_and_the_other_tabs_work(
    page: Page, without_storage_tab: str
) -> None:
    """The factories of the page tolerate a panel that is not there: no error, the form of General loads, the other tabs switch."""
    problems: list[str] = []
    page.on("pageerror", lambda error: problems.append(str(error)))

    def on_console(message: ConsoleMessage) -> None:
        if message.type == "error":
            problems.append(message.text)

    page.on("console", on_console)
    page.goto(
        f"{without_storage_tab}/settings/personal#storage"
    )  # a link to the hidden tab opens General
    expect(page.get_by_role("tab", name="Storage")).to_have_count(0)
    expect(page.locator("#st-panel-storage")).to_have_count(0)
    expect(page.locator("#st-panel-general")).to_be_visible()
    expect(page.get_by_label("Mark resolved references")).to_be_visible()
    page.get_by_role("tab", name="Execution").click()
    expect(page.locator("#st-panel-execution")).to_be_visible()
    page.get_by_role("tab", name="Assistant").click()
    expect(page.locator("#st-panel-assistant")).to_be_visible()
    expect(page.locator("[data-handbook-panel]")).to_be_visible()
    assert problems == []
