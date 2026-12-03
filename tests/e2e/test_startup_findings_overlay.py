"""The window for what the start found (card #295): on every page, at a load, lists the findings not acknowledged yet as long rows; INFORMATION ONLY
(nothing to open, rerun or choose: no menu, no selection, a row is not a button, no link); "Acknowledge" per row and for all is stored on the server and
the finding does not come back; the close button and Escape acknowledge NOTHING (ADR-106 addendum 3: the findings stay until they are acknowledged on purpose), the backdrop does nothing; German words come with
the language cookie. The server of this module is started with two misspelled setting names, so there are two findings."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import _serve


@pytest.fixture(scope="module")
def findings_data(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("findings")


@pytest.fixture(scope="module")
def findings_url(findings_data: Path) -> Iterator[str]:
    # the two misspelled names are on purpose: each unknown OPENARTIFACT_* name is a startup finding, and the tests count them
    yield from _serve(findings_data, log_levle="info", prot="2910")


@pytest.fixture
def make_unseen(findings_data: Path) -> Callable[[], None]:
    """Makes every finding unseen again (the acknowledgement is on the server and the server lives for the whole module)."""

    def reset() -> None:
        with sqlite3.connect(findings_data / "openartifact.db", timeout=20) as conn:
            conn.execute("UPDATE startup_findings SET acknowledged_at = NULL")

    return reset


@pytest.fixture
def unseen(findings_url: str, make_unseen: Callable[[], None]) -> str:
    """The URL of the server of the module with every finding unseen."""
    make_unseen()
    return findings_url


def _armed(page: Page):  # type: ignore[no-untyped-def]
    window = page.locator("#system-modal")
    expect(window).to_be_visible()
    expect(window).to_have_attribute("data-armed", "true")
    return window


def _open_findings(url: str) -> list[dict[str, object]]:
    return httpx.get(f"{url}/api/startup-findings").json()  # type: ignore[no-any-return]


def test_the_findings_are_listed_at_a_load_and_again_after_a_reload_until_they_are_acknowledged(
    page: Page, unseen: str
) -> None:
    page.goto(f"{unseen}/")
    window = page.locator("#system-modal")
    expect(window).to_be_visible()
    expect(window.locator(".modal__title")).to_have_text("System findings (2)")
    rows = window.locator(".long-row")
    expect(rows).to_have_count(2)
    expect(rows.first).to_contain_text("Unknown setting OPENARTIFACT_LOG_LEVLE")
    expect(rows.first).to_contain_text("Did you mean OPENARTIFACT_LOG_LEVEL?")
    expect(rows.first.locator(".mg-chip")).to_have_text("Warning")
    page.reload()
    expect(
        page.locator("#system-modal")
    ).to_be_visible()  # not acknowledged: a reload does not count
    page.goto(f"{unseen}/pipelines")
    expect(page.locator("#system-modal .long-row")).to_have_count(2)  # any page


def test_a_finding_of_the_running_application_leaves_an_open_page_without_a_reload(
    page: Page, unseen: str, findings_data: Path
) -> None:
    """Card #294: a failed cleaning pass is a finding that a later pass that works takes back. The page is open when the pass works and the
    finding goes (the event ``startup_findings.changed``) without a reload. The row is written to the database here, since a real pass
    does not fail on demand; the other direction (a new finding appears) is the same handler and is covered by the unit tests of the
    service and the model, not by a browser."""
    with sqlite3.connect(findings_data / "openartifact.db", timeout=20) as conn:
        conn.execute(
            "INSERT INTO startup_findings (id, fingerprint, code, severity, subject, message, first_seen_at, last_seen_at) "
            "VALUES ('e2e-cleaning', 'e2e-cleaning-fingerprint', 'cleaning_failed', 'warning', 'data cleaning', "
            "'The automatic data cleaning failed: OSError: disk full', datetime('now'), datetime('now'))"
        )
    try:
        page.goto(f"{unseen}/")
        window = _armed(page)
        expect(window.locator(".modal__title")).to_have_text("System findings (3)")
        expect(window.locator("[data-finding='e2e-cleaning']")).to_contain_text(
            "Automatic data cleaning failed"
        )
        expect(window.locator("[data-finding='e2e-cleaning']")).to_contain_text("disk full")
        assert httpx.post(f"{unseen}/api/settings/storage/clean").status_code == 200
        expect(window.locator(".modal__title")).to_have_text("System findings (2)")
        expect(window.locator("[data-finding='e2e-cleaning']")).to_have_count(0)
    finally:
        with sqlite3.connect(findings_data / "openartifact.db", timeout=20) as conn:
            conn.execute("DELETE FROM startup_findings WHERE id = 'e2e-cleaning'")


def test_the_window_is_information_only_nothing_to_open_rerun_or_choose(
    page: Page, unseen: str
) -> None:
    page.goto(f"{unseen}/")
    window = _armed(page)
    assert (
        window.locator("[role='button'], a[href], input, select, textarea, [aria-haspopup]").count()
        == 0
    )
    row_buttons = window.locator(".long-row button")
    expect(row_buttons).to_have_count(2)  # one acknowledge button per row, nothing else
    for index in range(2):
        expect(row_buttons.nth(index)).to_have_attribute(
            "aria-label", re.compile(r"^Acknowledge: Unknown setting OPENARTIFACT_")
        )
    footer = window.locator("[data-system-section='findings'] .modal__footer button")
    expect(footer).to_have_count(1)
    expect(footer).to_have_text("Acknowledge all")
    url = page.url
    window.locator(
        ".long-row .long-row__open"
    ).first.click()  # a click on the row's text does nothing
    window.locator("[data-system-section='findings'] .uncontrolled__intro").click()
    expect(window).to_be_visible()
    assert page.url == url and len(_open_findings(unseen)) == 2
    window.evaluate(
        "(dialog) => dialog.dispatchEvent(new MouseEvent('click', { bubbles: true }))"
    )  # the backdrop is not a close control
    expect(window).to_be_visible()
    assert len(_open_findings(unseen)) == 2


def test_acknowledge_on_a_row_acknowledges_only_that_one_for_good(page: Page, unseen: str) -> None:
    page.goto(f"{unseen}/")
    window = _armed(page)
    window.get_by_role("button", name="Acknowledge: Unknown setting OPENARTIFACT_LOG_LEVLE").click()
    expect(window.locator(".long-row")).to_have_count(1)
    expect(window.locator(".modal__title")).to_have_text("System findings (1)")
    assert [f["subject"] for f in _open_findings(unseen)] == ["OPENARTIFACT_PROT"]
    page.reload()
    expect(page.locator("#system-modal .long-row")).to_have_count(1)
    _armed(page).get_by_role("button", name="Acknowledge all").click()
    expect(
        page.locator("#system-modal")
    ).to_be_hidden()  # nothing unseen is left: it closes by itself
    page.reload()
    page.wait_for_timeout(500)
    expect(page.locator("#system-modal")).to_be_hidden()
    assert _open_findings(unseen) == []


def test_escape_and_the_close_button_acknowledge_nothing_and_the_findings_come_back(
    page: Page, unseen: str
) -> None:
    page.goto(f"{unseen}/")
    window = _armed(page)
    page.keyboard.press("Escape")
    expect(window).to_be_hidden()
    assert len(_open_findings(unseen)) == 2
    page.reload()
    window = _armed(page)
    window.get_by_role("button", name="Close").click()
    expect(window).to_be_hidden()
    assert len(_open_findings(unseen)) == 2
    page.reload()
    _armed(page)


def test_the_window_speaks_german_with_the_language_cookie(page: Page, unseen: str) -> None:
    page.context.add_cookies([{"name": "oa_lang", "value": "de", "url": unseen}])
    page.goto(f"{unseen}/")
    window = page.locator("#system-modal")
    expect(window.locator(".modal__title")).to_have_text("Befunde des Systems (2)")
    expect(window.locator(".long-row").first).to_contain_text(
        "Unbekannte Einstellung OPENARTIFACT_LOG_LEVLE"
    )
    expect(window.locator(".long-row").first).to_contain_text("Meintest du OPENARTIFACT_LOG_LEVEL?")
    expect(window.get_by_role("button", name="Alle quittieren")).to_be_visible()


def test_a_click_that_was_not_meant_for_the_window_is_ignored_while_it_pops_up(
    page: Page, unseen: str
) -> None:
    """The window can appear under the pointer: a click on its buttons in the very first moments does nothing."""
    page.add_init_script(
        """
        new MutationObserver((_, observer) => {
          const dialog = document.querySelector('#system-modal');
          if (!dialog || !dialog.open || window.__clickedWhileUnarmed !== undefined) return;
          window.__clickedWhileUnarmed = dialog.dataset.armed !== 'true';
          dialog.querySelector('[data-finding-ack]').click();
          dialog.querySelector('[data-system-section="findings"] [data-system-ack-all]').click();
          observer.disconnect();
        }).observe(document, { subtree: true, childList: true, attributes: true });
        """
    )
    page.goto(f"{unseen}/")
    window = page.locator("#system-modal")
    expect(window).to_be_visible()
    assert page.evaluate("window.__clickedWhileUnarmed") is True
    expect(window.locator(".long-row")).to_have_count(2)
    assert len(_open_findings(unseen)) == 2
