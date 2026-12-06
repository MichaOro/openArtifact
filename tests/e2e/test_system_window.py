"""The one window for what the system reports (ADR-106 addendum 3, card #295): the executions the system ended and the findings of the start are two
sections of ONE window, never two windows. The section heads are tinted differently; "Acknowledge" is per row and per section; the close button and
Escape acknowledge the executions only (the old rule of ADR-106) and never the findings, which stay until they are acknowledged on purpose.
The server of this module is started with two misspelled setting names (two findings) and has one execution the system ended."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import _serve
from tests.e2e.test_uncontrolled_overlay import _one_ended


@pytest.fixture(scope="module")
def system_data(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("system")


@pytest.fixture(scope="module")
def system_url(system_data: Path) -> Iterator[str]:
    # the two misspelled names are on purpose: each unknown OPENARTIFACT_* name is a startup finding, and the tests count them
    yield from _serve(system_data, log_levle="info", prot="2911")


@pytest.fixture(scope="module", autouse=True)
def _one_execution(system_url: str, system_data: Path) -> None:
    with httpx.Client(base_url=system_url, timeout=30) as client:
        _one_ended(client, system_data / "openartifact.db", "Lighthouse")


def _reset(system_data: Path, executions: bool = True, findings: bool = True) -> None:
    """Makes the chosen kinds unseen again; the other kind is acknowledged (the server lives for the whole module)."""
    with sqlite3.connect(system_data / "openartifact.db", timeout=20) as conn:
        conn.execute(
            "UPDATE executions SET acknowledged_at = ?, acknowledged_by = ? WHERE end_cause IS NOT NULL",
            (None, None) if executions else ("2026-01-01T00:00:00+00:00", "test"),
        )
        conn.execute(
            "UPDATE startup_findings SET acknowledged_at = ?",
            (None,) if findings else ("2026-01-01T00:00:00+00:00",),
        )


@pytest.fixture
def both(system_url: str, system_data: Path) -> str:
    _reset(system_data)
    return system_url


def _armed(page: Page) -> Any:
    window = page.locator("#system-modal")
    expect(window).to_be_visible()
    expect(window).to_have_attribute("data-armed", "true")
    return window


def _unseen_executions(url: str) -> list[dict[str, Any]]:
    return httpx.get(  # type: ignore[no-any-return]
        f"{url}/api/executions", params={"end_cause": "any", "acknowledged": "false"}
    ).json()["items"]


def _unseen_findings(url: str) -> list[dict[str, Any]]:
    return httpx.get(f"{url}/api/startup-findings").json()  # type: ignore[no-any-return]


def _section(window: Any, name: str) -> Any:
    return window.locator(f"[data-system-section='{name}']")


def test_both_apply_one_window_with_two_sections_that_look_different(page: Page, both: str) -> None:
    page.goto(f"{both}/")
    window = _armed(page)
    assert page.locator("dialog[open]").count() == 1  # one window, not two
    expect(window.locator(".modal__title")).to_have_text("Needs your attention (3)")
    executions, findings = _section(window, "executions"), _section(window, "findings")
    expect(executions.locator("[data-system-heading]")).to_have_text(
        "Executions the system ended (1)"
    )
    expect(findings.locator("[data-system-heading]")).to_have_text("System findings (2)")
    expect(executions.locator(".long-row")).to_have_count(1)
    expect(findings.locator(".long-row")).to_have_count(2)
    # the two heads are told apart by their tint, not by wording alone
    styles = page.evaluate(
        """() => ['executions', 'findings'].map((name) => {
            const head = document.querySelector(`[data-system-section='${name}'] .system__head`);
            const s = getComputedStyle(head);
            return [s.backgroundColor, s.borderLeftColor];
        })"""
    )
    assert styles[0][0] != styles[1][0] and styles[0][1] != styles[1][1], styles
    assert styles[0][1] != "rgba(0, 0, 0, 0)" and styles[1][1] != "rgba(0, 0, 0, 0)"


def test_the_tint_differs_in_the_dark_theme_too(page: Page, both: str) -> None:
    page.add_init_script("localStorage.setItem('openartifact-theme', 'dark')")
    page.goto(f"{both}/")
    _armed(page)
    styles = page.evaluate(
        """() => ['executions', 'findings'].map((name) => getComputedStyle(
            document.querySelector(`[data-system-section='${name}'] .system__head`)).borderLeftColor)"""
    )
    assert styles[0] != styles[1], styles


def test_only_executions_the_window_looks_as_before_without_an_empty_section(
    page: Page, system_url: str, system_data: Path
) -> None:
    _reset(system_data, findings=False)
    page.goto(f"{system_url}/")
    window = _armed(page)
    expect(window.locator(".modal__title")).to_have_text("Executions the system ended (1)")
    expect(_section(window, "findings")).to_be_hidden()
    expect(window.locator("[data-system-heading]:visible")).to_have_count(0)
    expect(window.locator(".long-row")).to_have_count(1)
    expect(window.get_by_role("button", name="Show in the overview")).to_be_visible()


def test_only_findings_the_window_looks_as_before_without_an_empty_section(
    page: Page, system_url: str, system_data: Path
) -> None:
    _reset(system_data, executions=False)
    page.goto(f"{system_url}/")
    window = _armed(page)
    expect(window.locator(".modal__title")).to_have_text("System findings (2)")
    expect(_section(window, "executions")).to_be_hidden()
    expect(window.locator("[data-system-heading]:visible")).to_have_count(0)
    expect(window.get_by_role("button", name="Show in the overview")).to_have_count(0)


def test_the_findings_only_offer_acknowledge_the_executions_keep_their_actions(
    page: Page, both: str
) -> None:
    page.goto(f"{both}/")
    window = _armed(page)
    findings = _section(window, "findings")
    assert (
        findings.locator(
            "[role='button'], a[href], input, select, textarea, [aria-haspopup]"
        ).count()
        == 0
    )
    expect(findings.locator(".long-row button")).to_have_count(2)
    expect(findings.locator(".system__foot button")).to_have_count(1)
    executions = _section(window, "executions")
    executions.get_by_role("button", name=re.compile("Actions of execution")).click()
    for name in ("Open", "Rerun", "Acknowledge"):
        expect(page.get_by_role("menuitem", name=name)).to_be_visible()


def test_acknowledging_one_section_leaves_the_other_and_the_last_one_closes_the_window(
    page: Page, both: str
) -> None:
    page.goto(f"{both}/")
    window = _armed(page)
    _section(window, "executions").get_by_role("button", name="Acknowledge all").click()
    expect(_section(window, "executions")).to_be_hidden()
    expect(_section(window, "findings")).to_be_visible()
    expect(window).to_be_visible()
    expect(window.locator(".modal__title")).to_have_text("System findings (2)")
    assert _unseen_executions(both) == []
    assert len(_unseen_findings(both)) == 2
    _section(window, "findings").get_by_role("button", name="Acknowledge all").click()
    expect(window).to_be_hidden()
    assert _unseen_findings(both) == []
    page.reload()
    page.wait_for_timeout(500)
    expect(page.locator("#system-modal")).to_be_hidden()


def test_acknowledging_the_findings_leaves_the_executions_and_one_row_leaves_the_rest(
    page: Page, both: str
) -> None:
    page.goto(f"{both}/")
    window = _armed(page)
    findings = _section(window, "findings")
    findings.get_by_role(
        "button", name="Acknowledge: Unknown setting OPENARTIFACT_LOG_LEVLE"
    ).click()
    expect(findings.locator(".long-row")).to_have_count(1)
    expect(window.locator(".modal__title")).to_have_text("Needs your attention (2)")
    findings.get_by_role("button", name="Acknowledge all").click()
    expect(findings).to_be_hidden()
    expect(_section(window, "executions")).to_be_visible()
    assert len(_unseen_executions(both)) == 1
    assert _unseen_findings(both) == []


#: Counts the events of the acknowledgement that reach the page: the page's own listener comes after this one, so a count of one says that the page has
#: been told (the window must not come back for it).
COUNT_ACKNOWLEDGED = """
(() => {
  const Native = window.EventSource;
  window.__acknowledged = 0;
  window.EventSource = class extends Native {
    constructor(...args) {
      super(...args);
      this.addEventListener('executions.acknowledged', () => { window.__acknowledged += 1; });
    }
  };
})();
"""


def _acknowledgement(response: Any) -> bool:
    return bool(
        response.request.method == "POST" and response.url.endswith("/executions/acknowledge")
    )


@pytest.mark.parametrize("how", ["escape", "close"])
def test_closing_acknowledges_the_executions_only_and_the_findings_stay(
    page: Page, both: str, how: str
) -> None:
    page.add_init_script(COUNT_ACKNOWLEDGED)
    page.goto(f"{both}/")
    window = _armed(page)
    with page.expect_response(
        _acknowledgement
    ):  # the close sends it, the server stores it before it answers
        if how == "escape":
            page.keyboard.press("Escape")
        else:
            window.get_by_role("button", name="Close").click()
    expect(window).to_be_hidden()
    page.wait_for_function(
        "window.__acknowledged > 0"
    )  # the event of the acknowledgement has arrived
    expect(window).to_be_hidden()
    assert _unseen_executions(both) == []
    assert len(_unseen_findings(both)) == 2
    page.reload()
    window = _armed(page)
    expect(window.locator(".modal__title")).to_have_text("System findings (2)")


@pytest.mark.parametrize("how", ["escape", "close"])
def test_closing_with_only_findings_acknowledges_nothing_and_they_come_back_at_the_next_load(
    page: Page, system_url: str, system_data: Path, how: str
) -> None:
    _reset(system_data, executions=False)
    page.goto(f"{system_url}/")
    window = _armed(page)
    if how == "escape":
        page.keyboard.press("Escape")
    else:
        window.get_by_role("button", name="Close").click()
    expect(window).to_be_hidden()
    assert len(_unseen_findings(system_url)) == 2
    page.reload()
    _armed(page)


def test_the_backdrop_and_the_texts_do_nothing_and_a_click_while_it_pops_up_is_ignored(
    page: Page, both: str
) -> None:
    page.add_init_script(
        """
        new MutationObserver((_, observer) => {
          const dialog = document.querySelector('#system-modal');
          if (!dialog || !dialog.open || window.__clickedWhileUnarmed !== undefined) return;
          window.__clickedWhileUnarmed = dialog.dataset.armed !== 'true';
          for (const button of dialog.querySelectorAll('[data-system-ack-all], [data-finding-ack]')) button.click();
          observer.disconnect();
        }).observe(document, { subtree: true, childList: true, attributes: true });
        """
    )
    page.goto(f"{both}/")
    window = page.locator("#system-modal")
    expect(window).to_be_visible()
    assert page.evaluate("window.__clickedWhileUnarmed") is True
    assert len(_unseen_findings(both)) == 2 and len(_unseen_executions(both)) == 1
    _armed(page)
    window.locator(".uncontrolled__intro").first.click()
    window.evaluate(
        "(dialog) => dialog.dispatchEvent(new MouseEvent('click', { bubbles: true }))"
    )  # the backdrop
    expect(window).to_be_visible()
    assert len(_unseen_findings(both)) == 2 and len(_unseen_executions(both)) == 1


def test_the_focus_lands_on_the_heading(page: Page, both: str) -> None:
    page.goto(f"{both}/")
    window = _armed(page)
    expect(window.locator(".modal__title")).to_be_focused()


def test_the_window_speaks_german(page: Page, both: str) -> None:
    page.context.add_cookies([{"name": "oa_lang", "value": "de", "url": both}])
    page.goto(f"{both}/")
    window = _armed(page)
    expect(window.locator(".modal__title")).to_have_text("Das braucht deine Aufmerksamkeit (3)")
    expect(_section(window, "executions").locator("[data-system-heading]")).to_have_text(
        "Vom System beendete Ausführungen (1)"
    )
    expect(_section(window, "findings").locator("[data-system-heading]")).to_have_text(
        "Befunde des Systems (2)"
    )
    expect(
        _section(window, "findings").get_by_role("button", name="Alle quittieren")
    ).to_be_visible()
    expect(
        _section(window, "executions").get_by_role("button", name="Alle quittieren")
    ).to_be_visible()


def test_an_acknowledgement_in_another_tab_changes_this_one_and_each_tab_has_one_window(
    page: Page, both: str
) -> None:
    page.goto(f"{both}/")
    window = _armed(page)
    other = page.context.new_page()
    other.goto(f"{both}/pipelines")
    other_window = other.locator("#system-modal")
    expect(other_window).to_be_visible()
    assert page.locator("dialog[open]").count() == 1 and other.locator("dialog[open]").count() == 1
    expect(other_window).to_have_attribute("data-armed", "true")
    _section(other_window, "findings").get_by_role("button", name="Acknowledge all").click()
    expect(_section(window, "findings")).to_be_hidden()  # the event of the other tab
    expect(_section(window, "executions")).to_be_visible()
    assert page.locator("dialog[open]").count() == 1
    other.close()
