"""Tags, filter and order on the four management pages in the browser (card #572 step 3, ADR-176 addendum 2): on the agents, guards,
pipelines and actions page an element is given two tags in its own window, the list bar filters by both (AND) and by the status on the
server, the address carries the state and a reload keeps it, the order by name and by the last change comes from the server, a click on a
tag of a row (the chip and an entry of "+N") filters by exactly that tag, Reset shows everything again, and "Manage tags" opens the window
of the page's tags. The pages differ only in their window and their default order; the test is the same for the four."""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest
from playwright.sync_api import Locator, Page, expect

from tests.e2e.helpers import eventually
from tests.e2e.test_guards import ROUND
from tests.helpers import build_pipeline, graph_url, page_tags, post

SHOTS = Path(os.environ.get("OA_SCREENSHOTS", "")) if os.environ.get("OA_SCREENSHOTS") else None


def _shot(page: Page, name: str) -> None:
    """A picture for the owner when ``OA_SCREENSHOTS`` names a folder (never in the repository)."""
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(SHOTS / name))


# ── the elements of each page: made through the API, one published and two not ──


def _agent(api: httpx.Client, name: str, *, published: bool, tags: list[str]) -> dict[str, Any]:
    agent = post(api, "/api/agents", name=name, tags=tags, draft={"user_prompt": "Say hi."})
    if published:
        api.post(f"/api/agents/{agent['id']}/publish").raise_for_status()
    return agent


def _guard(api: httpx.Client, name: str, *, published: bool, tags: list[str]) -> dict[str, Any]:
    body = {
        "trigger": {"type": "event", "events": ["enter"]},
        "when": ROUND,
        "consequence": "pause",
    }
    guard = post(api, "/api/guards", name=name, tags=tags, **body)
    if published:
        api.post(f"/api/guards/{guard['id']}/publish").raise_for_status()
    return guard


def _pipeline(api: httpx.Client, name: str, *, published: bool, tags: list[str]) -> dict[str, Any]:
    pipeline = build_pipeline(api, stages=1, name=name)
    if tags:
        api.patch(graph_url(pipeline), json={"tags": tags}).raise_for_status()
    if published:
        api.post(f"{graph_url(pipeline)}/publish", json={"acknowledge": True}).raise_for_status()
    return pipeline


def _action(api: httpx.Client, name: str, *, published: bool, tags: list[str]) -> dict[str, Any]:
    action = post(api, "/api/actions", name=name, tags=tags)
    if published:
        api.post(f"{graph_url(action)}/publish", json={"acknowledge": True}).raise_for_status()
    return action


# ── how each page opens the window of an element (where its tags are chosen) ──


def _properties(modal: str) -> Callable[[Page, Locator], Locator]:
    def open_window(page: Page, card: Locator) -> Locator:
        card.click()
        page.locator(".mg__panel").get_by_role("button", name="Properties").click()
        window = page.locator(modal)
        expect(window).to_be_visible()
        return window

    return open_window


def _guard_editor(page: Page, card: Locator) -> Locator:
    card.dblclick()
    window = page.locator("#guard-modal")
    expect(window).to_be_visible()
    return window


@dataclass(frozen=True)
class Kind:
    path: str  # the page and the pool of its tags
    title: str  # the window of the page's tags
    make: Callable[..., dict[str, Any]]
    window: Callable[[Page, Locator], Locator]
    default_sort: str  # the order the page always had, not written in the address


KINDS = [
    Kind("agents", "Agent tags", _agent, _properties("#agent-modal"), "name"),
    Kind("guards", "Guard tags", _guard, _guard_editor, "name"),
    Kind("pipelines", "Pipeline tags", _pipeline, _properties("#graph-modal"), "changed"),
    Kind("actions", "Action tags", _action, _properties("#graph-modal"), "changed"),
]


def _names(page: Page) -> Locator:
    return page.locator(".mg__list .mg-card__name")


def _card(page: Page, name: str) -> Locator:
    return page.locator(
        ".mg-card", has=page.locator(".mg-card__name", has_text=re.compile(f"^{name}$"))
    )


def _query(page: Page) -> str:
    return page.evaluate("window.location.search")


@pytest.mark.parametrize("kind", KINDS, ids=[k.path for k in KINDS])
def test_a_page_filters_by_tags_and_status_orders_and_keeps_it_in_the_address(
    page: Page, base_url: str, api: httpx.Client, kind: Kind
) -> None:
    page_tags(api, kind.path, "Jira", "GitHub")
    kind.make(api, "Alpha", published=True, tags=[])
    beta = kind.make(api, "Beta", published=False, tags=["Jira"])
    kind.make(api, "Gamma", published=False, tags=[])
    page.goto(f"{base_url}/{kind.path}")
    expect(_names(page)).to_have_count(3)
    assert _query(page) == "", "no filter and the page's own order: the plain address"

    # two tags in the element's own window, chosen from the page's pool (the first given is the one the row shows)
    window = kind.window(page, _card(page, "Alpha"))
    window.get_by_role("button", name="Choose tags").click()
    window.get_by_role("checkbox", name="Jira", exact=True).check()
    window.get_by_role("checkbox", name="GitHub", exact=True).check()
    page.keyboard.press("Escape")  # the list closes, the window stays
    expect(window.locator(".tag-choice__chip")).to_have_text(["Jira", "GitHub"])
    if kind.path == "guards":
        _shot(page, "guards-editor-tags.png")  # the guard's tags stand in the header, beside its mark
    window.locator("[data-submit]").click()
    expect(window).to_be_hidden()
    alpha = _card(page, "Alpha")
    expect(alpha.locator(".tag-chips__tag")).to_have_text("Jira")
    expect(alpha.locator(".tag-chips__more")).to_have_text("+1")
    saved = {e["name"]: e["tags"] for e in api.get(f"/api/{kind.path}").json()}
    assert saved == {"Alpha": ["Jira", "GitHub"], "Beta": ["Jira"], "Gamma": []}

    # both tags in the filter: only the element that carries every one (AND), and the address says so
    bar = page.locator("[data-list-filter]")
    bar.get_by_role("button", name="Filter").click()
    panel = bar.locator("[data-filters-panel]")
    panel.get_by_role("checkbox", name="Jira", exact=True).check()
    expect(_names(page)).to_have_text(["Alpha", "Beta"])
    panel.get_by_role("checkbox", name="GitHub", exact=True).check()
    expect(_names(page)).to_have_text(["Alpha"])
    expect(page.locator(".mg__pager .mg__count")).to_have_text(
        re.compile(r"^1.1 of 1$")
    )  # the count follows the filter
    assert _query(page) == "?tag=Jira&tag=GitHub"
    expect(bar.locator("[data-filters-active]")).to_have_text("2")
    if kind.path == "agents":
        _shot(page, "agents-filter-open.png")
    page.reload()  # the address holds it all
    expect(_names(page)).to_have_text(["Alpha"])
    expect(bar.locator("[data-filters-active]")).to_have_text("2")

    # the status, combined with the tags by AND; giving tags did not change the status of the published element (they are not its draft)
    bar.get_by_role("button", name=re.compile("^Filter")).click()
    panel.get_by_role("checkbox", name="GitHub", exact=True).uncheck()
    panel.get_by_role("button", name="Published", exact=True).click()
    expect(_names(page)).to_have_text(["Alpha"])
    panel.get_by_role("button", name="Unpublished", exact=True).click()
    expect(_names(page)).to_have_text(["Beta"])
    assert _query(page) == "?tag=Jira&status=unpublished"
    page.keyboard.press("Escape")
    bar.locator("[data-list-reset]").click()  # the Reset of the bar (the panel has one too)
    expect(_names(page)).to_have_count(3)
    assert _query(page) == ""

    # the order of the server: by name Z to A, kept by a reload; then the last changed first
    order = bar.get_by_label("Order")
    order.select_option("name_desc")
    expect(_names(page)).to_have_text(["Gamma", "Beta", "Alpha"])
    assert _query(page) == "?sort=name_desc"
    page.reload()
    expect(_names(page)).to_have_text(["Gamma", "Beta", "Alpha"])
    expect(order).to_have_value("name_desc")
    api.patch(
        f"/api/{kind.path}/{beta['id']}", json={"description": "Changed last."}
    ).raise_for_status()
    order.select_option("changed")
    expect(_names(page).first).to_have_text("Beta")
    assert _query(page) == ("" if kind.default_sort == "changed" else "?sort=changed")
    order.select_option("changed_asc")
    expect(_names(page).last).to_have_text("Beta")
    order.select_option("name")
    expect(_names(page)).to_have_text(["Alpha", "Beta", "Gamma"])

    # a tag of a row filters by exactly that tag; the "+N" lists the others, and one of them filters too
    _card(page, "Alpha").locator(".tag-chips__tag").click()
    expect(_names(page)).to_have_text(["Alpha", "Beta"])
    assert re.fullmatch(r"\?tag=Jira(&sort=name)?", _query(page))
    expect(_card(page, "Beta").locator(".tag-chips__tag")).to_have_attribute("aria-pressed", "true")
    _card(page, "Alpha").get_by_role("button", name="1 more tags: GitHub").click()
    page.get_by_role("menuitem", name="GitHub").click()
    expect(_names(page)).to_have_text(["Alpha"])
    assert re.fullmatch(r"\?tag=GitHub(&sort=name)?", _query(page))
    expect(page.locator(".mg__panel h2")).to_have_count(
        0
    )  # a click on a tag does not select the row
    bar.locator("[data-list-reset]").click()  # the Reset of the bar (the panel has one too)
    expect(_names(page)).to_have_count(3)
    if kind.path != "agents":
        _shot(page, f"{kind.path}-tags-in-rows.png")

    # "Manage tags" beside "New …" opens the window of the page's tags, with the number of elements on each
    page.locator(f'[data-manage-tags="{kind.path}"]').click()
    manager = page.locator("#tags-modal")
    expect(manager.locator(".modal__title")).to_have_text(kind.title)
    expect(manager.locator(".tm-row .lb-row__name")).to_have_text(["GitHub", "Jira"])
    expect(manager.locator(".tm-row [data-tag-count]")).to_have_text(
        [re.compile(r"^1 "), re.compile(r"^2 ")]
    )


def test_a_renamed_tag_shows_in_the_rows_and_in_the_filter_of_the_address(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """The management changes the pool; the rows that carry the tag and the filter in the address follow at once (ADR-176 addendum 1, 3)."""
    page_tags(api, "agents", "Jira")
    _agent(api, "Alpha", published=False, tags=["Jira"])
    _agent(api, "Beta", published=False, tags=[])
    page.goto(f"{base_url}/agents?tag=Jira")
    expect(_names(page)).to_have_text(["Alpha"])
    page.locator('[data-manage-tags="agents"]').click()
    manager = page.locator("#tags-modal")
    row = manager.locator(".tm-row").first
    row.locator(".lb-row__name").click()
    row.get_by_role("textbox").fill("Atlassian")
    row.get_by_role("textbox").press("Enter")
    expect(manager.locator(".tm-row .lb-row__name")).to_have_text(["Atlassian"])
    expect(_card(page, "Alpha").locator(".tag-chips__tag")).to_have_text("Atlassian")
    expect(page).to_have_url(re.compile(r"/agents\?tag=Atlassian$"))
    expect(_names(page)).to_have_text(["Alpha"])
    eventually(lambda: api.get("/api/agents?tag=Atlassian").json()[0]["name"], "Alpha", page=page)


def test_a_guard_opened_by_its_link_keeps_the_filter_of_the_address(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """``?open=<id>`` (the way back from a guard's action) opens the guard and leaves only that parameter: the filter stays, and a guard
    outside the filter still opens."""
    page_tags(api, "guards", "Jira")
    _guard(api, "Tagged", published=False, tags=["Jira"])
    other = _guard(api, "Plain", published=False, tags=[])
    page.goto(f"{base_url}/guards?tag=Jira&open={other['id']}")
    window = page.locator("#guard-modal")
    expect(window).to_be_visible()
    expect(window.locator("[data-guard-name]")).to_have_text("Plain")
    expect(page).to_have_url(re.compile(r"/guards\?tag=Jira$"))
    expect(_names(page)).to_have_text(["Tagged"])
