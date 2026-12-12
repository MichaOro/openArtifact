"""The building blocks of the tags of the management pages in the browser (ADR-176 addendum 1, card #634): the tag choice of the Properties
window (a tag made in the management from there, chosen, saved, still there after a reload, taken off again), the management of a page's tags
(rename, delete with a question that names the number), and the list bar and the tags of a row (filter and order in the address, Back and a
reload keep them, a click on a tag filters by exactly that tag)."""

from __future__ import annotations

import os
import re
from pathlib import Path

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.helpers import eventually
from tests.helpers import page_tags, post

SHOTS = Path(os.environ.get("OA_SCREENSHOTS", "")) if os.environ.get("OA_SCREENSHOTS") else None


def _shot(page: Page, name: str) -> None:
    """A picture for the owner when ``OA_SCREENSHOTS`` names a folder (never in the repository)."""
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(SHOTS / name))


def _tags_of(api: httpx.Client, name: str) -> list[str]:
    return next(p["tags"] for p in api.get("/api/pipelines").json() if p["name"] == name)


def _properties(page: Page, name: str):  # type: ignore[no-untyped-def]
    page.locator(".mg-card", has_text=name).click()
    page.locator(".mg__panel").get_by_role("button", name="Properties").click()
    window = page.locator("#graph-modal")
    expect(window).to_be_visible()
    return window


def test_in_the_properties_a_tag_is_made_in_the_management_chosen_saved_and_taken_off_again(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    post(api, "/api/pipelines", name="Alpha")
    page.goto(f"{base_url}/pipelines")
    window = _properties(page, "Alpha")
    tags = window.get_by_role("group", name="Tags")
    tags.get_by_role("button", name="Choose tags").click()
    popover = window.locator(".tag-choice__popover")
    expect(popover).to_be_visible()
    expect(popover).to_contain_text("No tags on this page yet")
    popover.get_by_role("button", name="Manage tags…").click()

    manager = page.locator("#tags-modal")
    expect(manager).to_be_visible()
    expect(manager.locator(".modal__title")).to_have_text("Pipeline tags")
    manager.get_by_label("Name of the new tag").fill("Epic")
    manager.get_by_label("Name of the new tag").press("Enter")
    expect(manager.locator(".tm-row .lb-row__name")).to_have_text(["Epic"])
    expect(manager.locator(".tm-row [data-tag-count]")).to_have_text(["0 pipelines"])
    manager.get_by_role("button", name="Close", exact=True).click()
    expect(manager).to_be_hidden()
    expect(window).to_be_visible()  # the management was over the window, which stays

    tags.get_by_role("button", name="Choose tags").click()
    popover.get_by_role("checkbox", name="Epic", exact=True).check()
    _shot(page, "01-tag-choice-in-properties.png")
    page.keyboard.press("Escape")
    expect(popover).to_be_hidden()
    expect(window).to_be_visible()  # Escape closed the list, not the window
    expect(window.locator(".tag-choice__chip")).to_have_text(["Epic"])
    assert _tags_of(api, "Alpha") == [], "nothing is saved before Save"
    window.locator("[data-submit]").click()
    expect(window).to_be_hidden()
    eventually(lambda: _tags_of(api, "Alpha"), ["Epic"], page=page)

    page.reload()
    window = _properties(page, "Alpha")
    expect(window.locator(".tag-choice__chip")).to_have_text(["Epic"])
    window.get_by_role("button", name="Remove Epic").click()
    expect(window.locator(".tag-choice__chip")).to_have_count(0)
    window.locator("[data-submit]").click()
    expect(window).to_be_hidden()
    eventually(lambda: _tags_of(api, "Alpha"), [], page=page)
    assert [t["name"] for t in api.get("/api/tags/pipelines").json()["tags"]] == ["Epic"], (
        "taking a tag off an element leaves it in the pool"
    )


def test_the_management_renames_and_deletes_after_a_question_with_the_number_and_the_open_window_follows(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    page_tags(api, "pipelines", "review", "mail")
    post(api, "/api/pipelines", name="Alpha", tags=["review"])
    post(api, "/api/pipelines", name="Beta", tags=["review"])
    page.goto(f"{base_url}/pipelines")
    window = _properties(page, "Alpha")
    expect(window.locator(".tag-choice__chip")).to_have_text(["review"])
    window.get_by_role("button", name="Choose tags").click()
    window.get_by_role("button", name="Manage tags…").click()
    manager = page.locator("#tags-modal")
    rows = manager.locator(".tm-row")
    expect(rows.locator(".lb-row__name")).to_have_text(["mail", "review"])
    expect(rows.locator("[data-tag-count]")).to_have_text(["0 pipelines", "2 pipelines"])

    review = rows.nth(
        1
    )  # by place: while it is edited its name is the value of a field, no text to filter by
    review.locator(".lb-row__name").click()
    review.get_by_role("textbox").fill("Review board")
    review.get_by_role("textbox").press("Enter")
    expect(rows.locator(".lb-row__name")).to_have_text(["mail", "Review board"])
    eventually(lambda: _tags_of(api, "Beta"), ["Review board"], page=page)
    expect(window.locator(".tag-choice__chip")).to_have_text(
        ["Review board"]
    )  # the open window follows the rename

    rows.filter(has_text="mail").get_by_role(
        "button", name="Delete mail"
    ).click()  # nobody carries it: it goes at once
    expect(rows.locator(".lb-row__name")).to_have_text(["Review board"])

    board = rows.filter(has_text="Review board")
    board.get_by_role("button", name="Delete Review board").click()
    question = board.locator("[data-tag-confirm]")
    expect(question).to_contain_text(
        "Review board is on 2 pipelines. Delete it and take it off them?"
    )
    _shot(page, "02-manage-tags-delete-question.png")
    assert [t["name"] for t in api.get("/api/tags/pipelines").json()["tags"]] == ["Review board"], (
        "asked first: nothing is deleted without the answer"
    )
    question.get_by_role("button", name="Delete and take off").click()
    expect(rows.filter(has_text="Review board")).to_have_count(0)
    expect(manager).to_contain_text("No tags yet")
    eventually(lambda: (_tags_of(api, "Alpha"), _tags_of(api, "Beta")), ([], []), page=page)
    expect(window.locator(".tag-choice__chip")).to_have_count(
        0
    )  # the deleted tag left the open window's choice too


MOUNT = """
async () => {
  // the modules of the page's own build, so they share its loaded texts (i18n.js) and its pool of tags
  const entry = [...document.querySelectorAll('script[type=module]')].map((s) => s.src).find((s) => s.includes('/js/'));
  const root = entry.slice(0, entry.indexOf('/js/') + 4);
  const bar = await import(`${root}components/list-filter-bar.js`);
  const chips = await import(`${root}components/tag-chips.js`);
  window.__queries = [];
  const host = document.createElement('div');
  host.id = 'probe';
  document.querySelector('[data-management]').before(host);
  const made = bar.managementFilterBar(host, {
    page: 'pipelines', label: 'Filter the pipelines', defaultSort: 'changed',
    extraSorts: [{ value: 'nodes', label: 'Most nodes' }],
    onChange: (state, query) => window.__queries.push(query.toString()),
  });
  host.append(chips.tagChips(['review', 'mail', 'epic'], { onTag: (name) => made.clickValue('tag', name), active: made.values('tag') }));
}
"""


def test_the_list_bar_keeps_filter_and_order_in_the_address_and_a_tag_of_a_row_filters_by_exactly_that_tag(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """The bar is not on the pages yet (card #572 step 3): it is mounted on the pipelines page as a page would mount it."""
    page_tags(api, "pipelines", "review", "mail", "epic")
    page.goto(f"{base_url}/pipelines?keep=1")
    page.locator("[data-management] .mg__toolbar").wait_for()
    page.evaluate(MOUNT)
    bar = page.locator("#probe .lf")
    sort = bar.get_by_label("Order")
    expect(sort).to_have_value("changed")  # the page's own order without a choice
    expect(sort.locator("option")).to_have_text(
        [
            "Name A\u2013Z",  # the labels have an en dash
            "Name Z\u2013A",
            "Created, newest first",
            "Created, oldest first",
            "Changed, newest first",
            "Changed, oldest first",
            "Most nodes",
        ]
    )
    bar.get_by_role("button", name="Filter").click()
    panel = bar.locator("[data-filters-panel]")
    expect(panel).to_be_visible()
    panel.get_by_role("searchbox", name="Search tags").fill("re")
    expect(panel.get_by_role("checkbox")).to_have_count(
        1
    )  # the search of the tags: only review holds "re"
    panel.get_by_role("checkbox", name="review", exact=True).check()
    panel.get_by_role("searchbox", name="Search tags").fill("")
    panel.get_by_role("checkbox", name="mail", exact=True).check()
    panel.get_by_role("button", name="Unpublished").click()
    expect(page).to_have_url(re.compile(r"\?keep=1&tag=review&tag=mail&status=unpublished$"))
    expect(bar.locator("[data-filters-active]")).to_have_text("3")
    _shot(page, "03-list-filter-bar.png")
    assert (
        page.evaluate("window.__queries.at(-1)")
        == "tag=review&tag=mail&status=unpublished&sort=changed"
    )
    page.keyboard.press("Escape")
    sort.select_option("name")
    expect(page).to_have_url(re.compile(r"&sort=name$"))

    page.go_back()  # the order goes back; the filters stay
    expect(sort).to_have_value("changed")
    expect(page).to_have_url(re.compile(r"\?keep=1&tag=review&tag=mail&status=unpublished$"))
    assert (
        page.evaluate("window.__queries.at(-1)")
        == "tag=review&tag=mail&status=unpublished&sort=changed"
    )

    page.reload()  # the address holds it all: a page that mounts the bar again shows it
    page.locator("[data-management] .mg__toolbar").wait_for()
    page.evaluate(MOUNT)
    expect(bar.locator("[data-filters-active]")).to_have_text("3")
    bar.get_by_role("button", name=re.compile("^Filter")).click()
    expect(panel.get_by_role("checkbox", name="review", exact=True)).to_be_checked()
    expect(panel.get_by_role("button", name="Unpublished")).to_have_attribute(
        "aria-pressed", "true"
    )
    page.keyboard.press("Escape")
    expect(
        panel
    ).to_be_hidden()  # the panel fades out: its own Reset is a second "Reset" until it is gone

    # the tags of a row: the first as a chip, the others behind +2; a click filters by exactly that tag, the status stays
    row = page.locator("#probe .tag-chips")
    expect(row.locator(".tag-chips__tag")).to_have_text("review")
    expect(row.locator(".tag-chips__tag")).to_have_attribute("aria-pressed", "true")
    row.get_by_role("button", name="2 more tags: mail, epic").click()
    page.get_by_role("menuitem", name="epic").click()
    expect(page).to_have_url(re.compile(r"\?keep=1&tag=epic&status=unpublished$"))
    row.locator(".tag-chips__tag").click()
    expect(page).to_have_url(re.compile(r"\?keep=1&tag=review&status=unpublished$"))
    row.locator(".tag-chips__tag").click()  # the same tag again: the tag filter is off
    expect(page).to_have_url(re.compile(r"\?keep=1&status=unpublished$"))
    bar.get_by_role("button", name="Reset").click()
    expect(page).to_have_url(f"{base_url}/pipelines?keep=1")
    expect(bar.locator("[data-filters-active]")).to_be_hidden()
