"""In the browser: the mapping explorer, the window that lists every value a mapping can take (static/js/editor/explorer.js).

One window for the whole editor, the node only what it opens at: it is opened (here from the symbol under the "+"; the other ways are tested below),
undocked, kept open while node windows are closed and opened, and it switches from node to node. A click on a value puts the reference in the mapping
field that has the focus; the node windows are modal dialogs, so the explorer lives inside the topmost one while it is open and is operable there.
Nothing of it is stored; leaving the view closes it.
"""

from __future__ import annotations

import re
from typing import Any

import httpx
from playwright.sync_api import Locator, Page, expect

from tests.e2e.helpers import centre
from tests.e2e.test_agent_node_mapping import DIALOG, _action
from tests.e2e.test_agents import agents_url, api, llm, signed_in
from tests.helpers import connect, graph_url, kind_of, node, post

__all__ = [
    "agents_url",
    "api",
    "llm",
    "signed_in",
]  # the fixtures of the agent browser tests, used by name

EXPLORER = "[data-mapping-explorer]"
OPEN = "[data-explorer-open]"


def _editor(page: Page, agents_url: str, api: httpx.Client, kind: str = "http") -> dict[str, Any]:
    """An action with a Trigger, an Artifact node "Get comments", an HTTP node "Fetch" and the node under test "Ask"."""
    action = _action(api, kind)
    # the helper puts the cards on top of each other: lay them out so that each one can be reached
    for index, each in enumerate(api.get(graph_url(action)).json()["nodes"]):
        api.patch(
            f"{graph_url(action)}/nodes/{each['id']}",
            json={"x": 40 + (index % 3) * 280, "y": 40 + (index // 3) * 160},
        ).raise_for_status()
    page.goto(f"{agents_url}/actions/{action['slug']}")
    expect(page.locator(".ge-node").first).to_be_visible()
    return action


def _width(locator: Locator) -> float:
    box = locator.bounding_box()
    assert box is not None
    return box["width"]


def _root(explorer: Locator, name: str) -> Locator:
    return explorer.get_by_role("treeitem", name=re.compile(rf"^{re.escape(name)}(,|$)"), level=1)


def _row(explorer: Locator, name: str) -> Locator:
    return explorer.get_by_role("treeitem", name=re.compile(rf"^{re.escape(name)}(,|$)"))


def _open_window(page: Page, name: str = "Ask") -> Locator:
    node = page.locator(f'.ge-node[aria-label$=": {name}"]')
    node.focus()
    node.press("Enter")  # opens the node's window
    dialog = page.locator(DIALOG)
    expect(dialog).to_be_visible()
    return dialog


def test_the_symbol_under_the_plus_opens_it_with_nothing_preselected_and_the_values_have_texts(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _editor(page, agents_url, api)
    button = page.locator(OPEN)
    expect(button).to_have_attribute("aria-expanded", "false")
    expect(button).to_have_accessible_name("Mapping explorer: what can be mapped")
    explorer = page.locator(EXPLORER)
    expect(explorer).to_be_hidden()
    button.click()
    expect(explorer).to_be_visible()
    expect(button).to_have_attribute("aria-expanded", "true")
    expect(explorer.get_by_role("tree", name="Values that can be mapped")).to_be_visible()
    # the card, the time and the nodes that leave a result; the Trigger leaves none; nothing is selected
    for name in ("Card of this run", "now", "Get comments", "Fetch", "Ask"):
        expect(_root(explorer, name)).to_be_visible()
    expect(_root(explorer, "Trigger")).to_have_count(0)
    expect(explorer.locator("[aria-selected=true]")).to_have_count(0)
    expect(explorer.get_by_label("Search nodes, values and texts")).to_be_focused()
    # a node opens into its values, each with its text; data opens into its keys
    _root(explorer, "Fetch").click()
    expect(_root(explorer, "Fetch")).to_have_attribute("aria-expanded", "true")
    expect(_row(explorer, "output")).to_contain_text("The body of the response as text")
    _row(explorer, "data").click()
    status = _row(explorer, "status")
    expect(status).to_contain_text("The HTTP status code of the response.")
    expect(status).to_contain_text("number")
    expect(status).to_have_attribute("title", "${node:Fetch.data.status}")
    # a second click folds it up again
    _root(explorer, "Fetch").click()
    expect(status).to_have_count(0)
    # the symbol closes it
    button.click()
    expect(explorer).to_be_hidden()
    expect(button).to_have_attribute("aria-expanded", "false")


def test_the_search_finds_a_node_by_name_and_a_value_by_its_path_or_text(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _editor(page, agents_url, api)
    page.locator(OPEN).click()
    explorer = page.locator(EXPLORER)
    search = explorer.get_by_label("Search nodes, values and texts")
    search.fill("fetch")
    expect(_root(explorer, "Fetch")).to_be_visible()
    expect(_root(explorer, "Get comments")).to_have_count(0)
    search.fill("fetch content type")
    expect(_row(explorer, "content_type")).to_be_visible()
    expect(explorer).to_contain_text("1 value found")
    assert _root(explorer, "Fetch").get_attribute("aria-expanded") == "true"
    search.fill("get comments count")
    expect(
        _row(explorer, "count").first
    ).to_be_visible()  # the node's own value comes first; the kind it is of (listed after the nodes) has one too
    expect(_root(explorer, "Fetch")).to_have_count(0)
    search.fill("no such value anywhere")
    expect(explorer).to_contain_text("Nothing found.")
    expect(explorer.get_by_role("treeitem")).to_have_count(0)
    search.press("Escape")  # a search is cleared first, then the window closes
    expect(search).to_have_value("")
    expect(explorer).to_be_visible()
    expect(_root(explorer, "Fetch")).to_be_visible()


def test_the_tree_is_a_wai_aria_tree_the_keyboard_walks(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _editor(page, agents_url, api)
    page.locator(OPEN).click()
    explorer = page.locator(EXPLORER)
    search = explorer.get_by_label("Search nodes, values and texts")
    search.press("ArrowDown")
    first = explorer.get_by_role("treeitem").first
    expect(first).to_be_focused()
    assert first.get_attribute("aria-level") == "1"
    # walk to "Fetch" and open it with the arrow, then walk into it
    while "Fetch" not in (page.evaluate("document.activeElement.getAttribute('aria-label')") or ""):
        page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowRight")
    expect(_root(explorer, "Fetch")).to_have_attribute("aria-expanded", "true")
    page.keyboard.press("ArrowRight")  # an open node: its first child
    expect(_row(explorer, "output")).to_be_focused()
    assert _row(explorer, "output").get_attribute("aria-level") == "2"
    page.keyboard.press("ArrowLeft")  # a value: its node
    expect(_root(explorer, "Fetch")).to_be_focused()
    page.keyboard.press("ArrowLeft")  # an open node: it closes
    expect(_root(explorer, "Fetch")).to_have_attribute("aria-expanded", "false")
    page.keyboard.press("Enter")  # Enter opens again
    expect(_root(explorer, "Fetch")).to_have_attribute("aria-expanded", "true")
    page.keyboard.press("End")
    expect(explorer.get_by_role("treeitem").last).to_be_focused()
    page.keyboard.press("Home")
    expect(explorer.get_by_role("treeitem").first).to_be_focused()
    page.keyboard.press("Escape")
    expect(explorer).to_be_hidden()
    expect(page.locator(OPEN)).to_be_focused()


def test_a_click_puts_the_reference_in_the_focused_field_and_else_copies_it(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _editor(page, agents_url, api)
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.locator(OPEN).click()
    explorer = page.locator(EXPLORER)
    _root(explorer, "Fetch").click()
    _row(explorer, "data").click()
    # no field has the focus: copied
    _row(explorer, "status").click()
    expect(explorer).to_contain_text("Copied ${node:Fetch.data.status}")
    assert page.evaluate("navigator.clipboard.readText()") == "${node:Fetch.data.status}"
    # a field of an open node window has the focus: the reference goes in at the caret, in the form the suggestions write
    dialog = _open_window(page)
    field = dialog.get_by_label("URL", exact=True)
    field.fill("http://x.test/")
    field.focus()
    _row(explorer, "status").click()
    expect(field).to_have_value("http://x.test/${node:Fetch.data.status}")
    expect(field).to_be_focused()
    expect(explorer).to_contain_text("Put ${node:Fetch.data.status} in the field")
    # what the suggestions offer for the same value is the same text
    field.fill("${node:Fetch.data.sta")
    option = page.locator(".popover--suggest [role=option]", has_text="(Fetch).data.status")
    expect(option).to_be_visible()
    option.click()
    expect(field).to_have_value("${node:Fetch.data.status}")
    # a keyboard user finds the value in the explorer and takes it with Enter: it goes to the field the focus came from
    field.fill("A: ")
    field.focus()
    explorer.get_by_label(
        "Search nodes, values and texts"
    ).focus()  # the keyboard has moved on into the explorer
    _row(explorer, "status").focus()
    page.keyboard.press("Enter")
    expect(field).to_have_value("A: ${node:Fetch.data.status}")


def test_it_is_operable_above_an_open_node_window_and_stays_open_across_windows(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """The node windows are modal dialogs and make the rest of the page inert: the explorer moves into the topmost one while it is open, keeps the
    place it had and goes back when the window closes; undocked it stays where it is and open while one window is closed and another opened."""
    page = signed_in
    _editor(page, agents_url, api)
    page.locator(OPEN).click()
    explorer = page.locator(EXPLORER)
    expect(explorer).to_be_visible()
    docked = explorer.bounding_box()
    assert docked is not None
    expect(page.locator(".ge-main")).to_have_attribute("data-explorer", "docked")
    dialog = _open_window(page)
    # inside the window now, at the same place on the screen, and operable (a click reaches it)
    expect(dialog.locator(EXPLORER)).to_have_count(1)
    over = explorer.bounding_box()
    assert over is not None
    assert (
        abs(over["x"] - docked["x"]) < 2
        and abs(over["y"] - docked["y"]) < 2
        and abs(over["width"] - docked["width"]) < 2
    )
    _root(explorer, "Get comments").click()
    expect(_root(explorer, "Get comments")).to_have_attribute("aria-expanded", "true")
    expect(page.locator("#node-modal")).to_be_visible()  # the click did not close the window below
    # Escape in the explorer closes the explorer, not the window
    explorer.get_by_label("Search nodes, values and texts").focus()
    page.keyboard.press("Escape")
    expect(explorer).to_be_hidden()
    expect(dialog).to_be_visible()
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    # open again, undock, close and open windows: it stays
    page.locator(OPEN).click()
    explorer.get_by_role("button", name="Undock the mapping explorer").click()
    expect(explorer).to_have_attribute("data-mode", "floating")
    expect(page.locator(".ge-main")).not_to_have_attribute("data-explorer", "docked")
    _root(explorer, "Fetch").click()
    first = _open_window(page)
    expect(first.locator(EXPLORER)).to_have_count(1)
    expect(_root(explorer, "Fetch")).to_have_attribute(
        "aria-expanded", "true"
    )  # what was opened is still open
    page.keyboard.press("Escape")  # the window (Cancel)
    expect(first).to_be_hidden()
    expect(page.locator("body > " + EXPLORER)).to_have_count(1)  # back in the page
    expect(explorer).to_be_visible()
    second = _open_window(page, "Fetch")
    expect(second.locator(EXPLORER)).to_have_count(1)
    expect(_root(explorer, "Fetch")).to_be_visible()


def test_opened_from_the_symbol_in_a_node_window_it_stands_where_it_docks_and_is_in_front_of_the_window(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """Opened while a node window is open (the explorer was not open before), it is placed where it docks beside the canvas, inside the viewport, in
    front of the window, and a real click reaches its entries; the window stays open behind it."""
    page = signed_in
    _editor(page, agents_url, api)
    dialog = _open_window(page, "Ask")
    dialog.locator("[data-explorer-node]").click()
    explorer = page.locator(EXPLORER)
    expect(explorer).to_be_visible()
    expect(dialog.locator(EXPLORER)).to_have_count(1)
    over = explorer.bounding_box()
    viewport = page.viewport_size
    assert over is not None and viewport is not None
    assert over["x"] >= 0 and over["x"] + over["width"] <= viewport["width"] + 1, over
    assert over["y"] >= 0 and over["y"] + over["height"] <= viewport["height"] + 1, over
    assert over["height"] > 200, over  # a window, not the line the empty element had
    # what is at its middle is the explorer, not the window below it
    assert page.evaluate(
        "([x, y]) => Boolean(document.elementFromPoint(x, y)?.closest('[data-mapping-explorer]'))",
        [over["x"] + over["width"] / 2, over["y"] + over["height"] / 2],
    )
    _root(explorer, "Fetch").click()  # a real click: it fails when anything else is in front
    expect(_root(explorer, "Fetch")).to_have_attribute("aria-expanded", "true")
    expect(dialog).to_be_visible()
    # the window closes: the explorer goes back beside the canvas, to the place it stood at over the window
    dialog.get_by_role("button", name="Close dialog").click()
    expect(dialog).to_be_hidden()
    expect(page.locator(".ge-main")).to_have_attribute("data-explorer", "docked")
    expect(page.locator(".ge-main " + EXPLORER)).to_have_count(1)
    docked = explorer.bounding_box()
    assert docked is not None
    assert (
        abs(over["x"] - docked["x"]) < 2
        and abs(over["y"] - docked["y"]) < 2
        and abs(over["width"] - docked["width"]) < 2
    ), (over, docked)


def test_it_undocks_moves_and_docks_again_and_the_splitter_changes_the_width(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _editor(page, agents_url, api)
    page.locator(OPEN).click()
    explorer = page.locator(EXPLORER)
    splitter = page.get_by_role("separator", name="Width of the mapping explorer: arrow keys")
    width = _width(explorer)
    splitter.focus()
    page.keyboard.press("ArrowLeft")
    wider = _width(explorer)
    assert wider == width + 16, (width, wider)
    expect(splitter).to_have_attribute("aria-valuenow", str(int(wider)))
    page.keyboard.press("ArrowRight")
    page.keyboard.press("ArrowRight")
    assert _width(explorer) == width - 16
    # undock: a window of a fixed size inside the page, moved by the title bar
    explorer.get_by_role("button", name="Undock the mapping explorer").click()
    expect(explorer).to_have_attribute("data-mode", "floating")
    handle = explorer.get_by_role(
        "group", name="Move the mapping explorer: arrow keys, Shift for bigger steps"
    )
    expect(handle).to_be_visible()
    start = explorer.bounding_box()
    assert start is not None
    handle.focus()
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("Shift+ArrowDown")
    moved = explorer.bounding_box()
    assert moved is not None
    assert moved["x"] == start["x"] - 16 and moved["y"] == start["y"] + 64, (start, moved)
    box = handle.bounding_box()
    assert box is not None
    page.mouse.move(box["x"] + 20, box["y"] + 10)
    page.mouse.down()
    page.mouse.move(box["x"] - 180, box["y"] + 110, steps=5)
    page.mouse.up()
    dragged = explorer.bounding_box()
    assert dragged is not None
    assert dragged["x"] < moved["x"] - 100 and dragged["y"] > moved["y"], (
        moved,
        dragged,
    )  # (the height is held inside the viewport)
    size = page.viewport_size or {"width": 0, "height": 0}
    assert dragged["x"] >= 0 and dragged["x"] + dragged["width"] <= size["width"]
    # docked again
    explorer.get_by_role("button", name="Dock the mapping explorer to the editor").click()
    expect(explorer).to_have_attribute("data-mode", "docked")
    expect(page.locator(".ge-main")).to_have_attribute("data-explorer", "docked")


def test_nothing_is_stored_and_leaving_the_view_closes_it(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """No entry in sessionStorage or localStorage for the explorer (its place, its width, its choice), and a page that is left has it closed: coming
    back it is closed, and opens docked."""
    page = signed_in
    action = _editor(page, agents_url, api)

    def entries() -> list[str]:
        return page.evaluate("[...Object.keys(sessionStorage), ...Object.keys(localStorage)]")  # type: ignore[no-any-return]

    before = set(entries())
    page.locator(OPEN).click()
    explorer = page.locator(EXPLORER)
    _root(explorer, "Fetch").click()
    explorer.get_by_label("Search nodes, values and texts").fill("status")
    explorer.get_by_role("button", name="Undock the mapping explorer").click()
    explorer.get_by_role(
        "group", name="Move the mapping explorer: arrow keys, Shift for bigger steps"
    ).focus()
    page.keyboard.press("ArrowLeft")
    after = set(entries())
    assert after - before == set(), f"the explorer stored {sorted(after - before)}"
    assert not [
        e for e in after if "explorer" in e.lower() or "mapping" in e.lower() or e.startswith("mx")
    ]
    page.goto(f"{agents_url}/actions")  # the view is left
    page.go_back()
    expect(page.locator(".ge-node").first).to_be_visible()
    expect(page.locator(EXPLORER)).to_be_hidden()
    expect(page.locator(OPEN)).to_have_attribute("aria-expanded", "false")
    page.goto(f"{agents_url}/actions/{action['slug']}")
    # the editor binds its controls when it is built: a click before that does nothing
    expect(page.locator(".ge-node").first).to_be_visible()
    page.locator(OPEN).click()
    expect(page.locator(EXPLORER)).to_have_attribute("data-mode", "docked")
    expect(page.locator(EXPLORER).get_by_label("Search nodes, values and texts")).to_have_value("")
    expect(page.locator(EXPLORER).locator("[aria-selected=true]")).to_have_count(0)
    assert set(entries()) - before == set()


def test_below_640_px_it_is_a_sheet_over_the_editor_and_does_not_undock(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    page.set_viewport_size({"width": 480, "height": 800})
    _editor(page, agents_url, api)
    page.locator(OPEN).click()
    explorer = page.locator(EXPLORER)
    expect(explorer).to_have_attribute("data-mode", "sheet")
    expect(explorer.get_by_role("button", name="Undock the mapping explorer")).to_be_hidden()
    box = explorer.bounding_box()
    assert box is not None
    assert box["x"] == 0 and box["width"] == 480 and box["y"] + box["height"] == 800
    _root(explorer, "Fetch").click()
    expect(_row(explorer, "output")).to_be_visible()
    page.set_viewport_size({"width": 900, "height": 800})
    expect(explorer).to_have_attribute("data-mode", "docked")


def _selected(explorer: Locator) -> Locator:
    return explorer.locator("[aria-selected=true]")


def test_the_node_bar_symbol_opens_it_at_that_node_with_the_node_preselected(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _editor(page, agents_url, api)
    node = page.locator('.ge-node[aria-label$=": Fetch"]')
    node.click(position={"x": 30, "y": 5})  # picks the node: its bar shows
    button = node.locator("[data-node-action=explore]")
    expect(button).to_have_accessible_name("Mapping explorer: the values of this node")
    expect(button).to_have_attribute("title", "Mapping explorer: the values of this node")
    button.click()
    explorer = page.locator(EXPLORER)
    expect(explorer).to_be_visible()
    expect(_selected(explorer)).to_have_count(1)
    expect(_root(explorer, "Fetch")).to_have_attribute("aria-selected", "true")
    expect(_root(explorer, "Fetch")).to_have_attribute("aria-expanded", "true")
    expect(_root(explorer, "Fetch")).to_be_focused()
    # at another node: the open explorer goes there
    other = page.locator('.ge-node[aria-label$=": Ask"]')
    other.click(position={"x": 30, "y": 5})
    other.locator("[data-node-action=explore]").click()
    expect(_root(explorer, "Ask")).to_have_attribute("aria-selected", "true")
    expect(_root(explorer, "Fetch")).not_to_have_attribute("aria-selected", "true")
    # the trigger, the output and a node without values have no symbol
    expect(page.locator(".ge-node--trigger [data-node-action=explore]")).to_have_count(0)
    expect(page.locator(".ge-node--output [data-node-action=explore]")).to_have_count(0)


def test_the_symbol_in_a_node_window_opens_it_at_that_node_and_it_stays_operable_over_the_window(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _editor(page, agents_url, api)
    dialog = _open_window(page, "Ask")
    button = dialog.locator("[data-explorer-node]")
    expect(button).to_have_accessible_name("Mapping explorer: the values of this node")
    button.click()
    explorer = page.locator(EXPLORER)
    expect(explorer).to_be_visible()
    expect(dialog.locator(EXPLORER)).to_have_count(1)  # over the open window, inside it
    expect(_root(explorer, "Ask")).to_have_attribute("aria-selected", "true")
    expect(
        _root(explorer, "Ask")
    ).to_be_focused()  # the focus goes to the preselected row; the user's own field comes after that
    field = dialog.get_by_label("URL", exact=True)
    field.focus()
    _root(explorer, "Fetch").click()
    _row(explorer, "output").click()
    expect(field).to_have_value("${node:Fetch.output}")


def test_the_context_menu_of_a_node_has_the_entry_and_opens_it_at_that_node(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _editor(page, agents_url, api)
    page.locator('.ge-node[aria-label$=": Fetch"]').click(
        button="right", position={"x": 30, "y": 5}
    )
    page.get_by_role("menuitem", name="Mapping explorer").click()
    explorer = page.locator(EXPLORER)
    expect(explorer).to_be_visible()
    expect(_root(explorer, "Fetch")).to_have_attribute("aria-selected", "true")
    page.locator(".ge-node--trigger").click(button="right")
    expect(page.get_by_role("menuitem", name="Mapping explorer")).to_have_count(0)


def _offered(api: httpx.Client, scope: str, purpose: str | None = None) -> list[dict[str, Any]]:
    """The kinds the "+" menu offers in an editor (what `addableIn` of the editor computes from the node types)."""
    return [
        kind
        for kind in api.get("/api/node-types").json()
        if kind["addable"]
        and scope in kind["scopes"]
        and (
            scope != "action"
            or purpose is None
            or purpose in (kind["purposes"] or ["pipeline", "guard"])
        )
    ]


def _kind_root(explorer: Locator, label: str) -> Locator:
    return explorer.get_by_role(
        "treeitem", name=re.compile(rf"^{re.escape(label)}, Node kind$"), level=1
    )


def test_opened_from_the_symbol_under_the_plus_it_lists_every_kind_the_menu_offers_to_browse(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _editor(
        page, agents_url, api
    )  # an action of the purpose "pipeline": the kinds that are only for guards are not offered
    offered = _offered(api, "action", "pipeline")
    assert (
        len(offered) > 20
    )  # the menu offers many kinds; the explorer lists them all, not only the ones in the graph
    page.locator(OPEN).click()
    explorer = page.locator(EXPLORER)
    expect(explorer).to_be_visible()
    for kind in offered:
        expect(_kind_root(explorer, kind["label"]), kind["kind"]).to_have_count(1)
    expect(explorer.locator("[role=treeitem][aria-label$=', Node kind']")).to_have_count(
        len(offered)
    )  # and no other
    # the nodes of the graph are still there, first
    expect(_root(explorer, "Fetch")).to_be_visible()
    # a kind opens into the values a node of it leaves, each with its text and type, so the user can look through them
    http = next(kind["label"] for kind in offered if kind["kind"] == "http")
    _kind_root(explorer, http).click()
    expect(_kind_root(explorer, http)).to_have_attribute("aria-expanded", "true")
    _row(explorer, "data").click()  # only the kind is open: this is its data
    status = _row(explorer, "status")
    expect(status).to_contain_text("The HTTP status code of the response.")
    # there is no node to refer to: a click on a value of a kind puts nothing in a field and copies nothing
    assert status.get_attribute("title") is None
    # a kind that leaves nothing says so
    silent = next(kind["label"] for kind in offered if kind["kind"] == "http_tool")
    expect(_kind_root(explorer, silent)).to_contain_text("This node leaves nothing to map.")
    # the search reaches the kinds as it reaches the nodes
    explorer.get_by_label("Search nodes, values and texts").fill("Hand Over")
    expect(_kind_root(explorer, "Hand Over Tool")).to_be_visible()
    expect(_kind_root(explorer, http)).to_have_count(0)


def test_opened_at_a_node_it_lists_only_what_the_graph_has_and_no_kinds(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """The preselected opening (a node's symbol, its window, its menu) is not a catalogue: the kinds are listed only by the symbol under the "+"."""
    page = signed_in
    _editor(page, agents_url, api)
    node = page.locator('.ge-node[aria-label$=": Fetch"]')
    node.click(position={"x": 30, "y": 5})
    node.locator("[data-node-action=explore]").click()
    explorer = page.locator(EXPLORER)
    expect(_root(explorer, "Fetch")).to_have_attribute("aria-selected", "true")
    expect(explorer.locator("[role=treeitem][aria-label$=', Node kind']")).to_have_count(0)
    expect(_root(explorer, "Get comments")).to_be_visible()
    # closed and opened again with no node, it is the catalogue
    explorer.get_by_role("button", name="Close the mapping explorer").click()
    page.locator(OPEN).click()
    expect(explorer.locator("[role=treeitem][aria-label$=', Node kind']").first).to_be_visible()


def test_in_the_pipeline_editor_the_symbol_under_the_plus_lists_the_kinds_of_the_pipeline_menu(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    pipeline = post(api, "/api/pipelines", name="Flow kinds")
    page.goto(f"{agents_url}/pipelines/{pipeline['slug']}")
    expect(page.locator(".ge-node").first).to_be_visible()
    offered = _offered(api, "pipeline")
    assert {"stage", "pipeline"} <= {kind["kind"] for kind in offered}
    page.locator(OPEN).click()
    explorer = page.locator(EXPLORER)
    expect(explorer).to_be_visible()
    for kind in offered:
        expect(_kind_root(explorer, kind["label"]), kind["kind"]).to_have_count(1)
    linked = next(kind["label"] for kind in offered if kind["kind"] == "pipeline")
    expect(_kind_root(explorer, linked)).to_contain_text("depends on the definition")


def _definition(api: httpx.Client, name: str, outputs: list[dict[str, str]]) -> dict[str, Any]:
    """An action definition whose Output declares `outputs` (an action without any declares no value a later node could map)."""
    definition = post(api, "/api/actions", name=name)
    if outputs:
        api.patch(
            f"{graph_url(definition)}/nodes/{kind_of(api, definition, 'output')['id']}",
            json={"config": {"outputs": outputs}},
        ).raise_for_status()
    return definition


def test_in_the_pipeline_editor_the_actions_that_declare_outputs_are_listed_and_the_others_are_absent(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    writer = _definition(
        api,
        "Writer",
        [
            {
                "name": "greeting",
                "type": "text",
                "value": "Hello",
                "description": "What the writer says.",
            }
        ],
    )
    silent = _definition(api, "Silent", [])
    pipeline = post(api, "/api/pipelines", name="Flow explorer")
    stage = node(api, pipeline, "stage", name="Stage")
    connect(api, pipeline, kind_of(api, pipeline, "trigger"), "out", stage, "start")
    for index, definition in enumerate((writer, silent, writer)):
        placed = node(api, pipeline, "action", stage_id=stage["id"], x=24, y=48 + index * 90)
        api.patch(
            f"{graph_url(pipeline)}/nodes/{placed['id']}", json={"definition_id": definition["id"]}
        ).raise_for_status()
    page.goto(f"{agents_url}/pipelines/{pipeline['slug']}")
    expect(page.locator(".ge-node").first).to_be_visible()
    page.locator(OPEN).click()
    explorer = page.locator(EXPLORER)
    expect(explorer).to_be_visible()
    # the two placements of one definition are numbered as their cards are; the action that declares nothing is not there (ADR-083)
    expect(_root(explorer, "Writer #1")).to_be_visible()
    expect(_root(explorer, "Writer #2")).to_be_visible()
    expect(_root(explorer, "Silent")).to_have_count(0)
    expect(explorer.get_by_role("treeitem", name=re.compile(r"^Silent"))).to_have_count(0)
    _root(explorer, "Writer #1").click()
    # an action leaves its outputs as the data of the node, each with the text its definition gives
    _row(explorer, "data").click()
    greeting = _row(explorer, "greeting")
    expect(greeting).to_contain_text("What the writer says.")
    expect(greeting).to_have_attribute("title", "${node:Writer #1.data.greeting}")
    expect(explorer.get_by_role("treeitem", name=re.compile(r"^output(,|$)"))).to_have_count(
        0
    )  # no text of its own
    # asked for at an action that declares nothing, the explorer has nothing to preselect and says so
    node_el = page.locator(".ge-node--action").nth(1)
    node_el.click(button="right", position={"x": 30, "y": 5})
    page.get_by_role("menuitem", name="Mapping explorer").click()
    expect(explorer.locator("[aria-selected=true]")).to_have_count(
        0
    )  # an action that declares nothing: nothing to preselect
    expect(explorer).to_contain_text("This node leaves nothing to map.")


def _branching(api: httpx.Client) -> dict[str, Any]:
    """Trigger -> If; If "yes" -> "Yes"; If "no" -> "No"; both -> "Join" -> "After" -> Output; a lone node "Loose" that is connected to nothing."""
    action = api.post("/api/actions", json={"name": "Branches"}).json()
    trigger, output = kind_of(api, action, "trigger"), kind_of(api, action, "output")
    for edge in api.get(graph_url(action)).json()["edges"]:
        api.delete(f"{graph_url(action)}/edges/{edge['id']}")
    check = node(api, action, "if", name="Check", x=40, y=40)
    yes = node(api, action, "http", name="Yes", config={"url": "http://example.test/y"}, x=320, y=0)
    no = node(api, action, "http", name="No", config={"url": "http://example.test/n"}, x=320, y=160)
    join = node(
        api, action, "http", name="Join", config={"url": "http://example.test/j"}, x=600, y=40
    )
    after = node(
        api, action, "http", name="After", config={"url": "http://example.test/a"}, x=880, y=40
    )
    node(api, action, "http", name="Loose", config={"url": "http://example.test/l"}, x=600, y=240)
    connect(api, action, trigger, "out", check, "in")
    connect(api, action, check, "pass", yes, "in")
    connect(api, action, check, "not_pass", no, "in")
    connect(api, action, yes, "pass", join, "in")
    connect(api, action, no, "pass", join, "in")
    connect(api, action, join, "pass", after, "in")
    connect(api, action, after, "pass", output, "pass")
    return dict(action)


def _says(row: Locator, word: str) -> None:
    expect(row.locator(".mx__avail")).to_have_text(word)


def test_opened_at_a_node_each_value_says_whether_it_is_there_for_that_node(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """The availability is seen from the node the explorer is at: in front on every way, on some way only, not yet, or not decided by the graph."""
    page = signed_in
    action = _branching(api)
    page.goto(f"{agents_url}/actions/{action['slug']}")
    expect(page.locator(".ge-node").first).to_be_visible()
    node = page.locator('.ge-node[aria-label$=": Join"]')
    node.click(position={"x": 30, "y": 5})
    node.locator("[data-node-action=explore]").click()
    explorer = page.locator(EXPLORER)
    expect(explorer).to_contain_text("Availability as seen from: Join")
    _says(_root(explorer, "Check"), "available")
    _says(_root(explorer, "Yes"), "conditional")
    _says(_root(explorer, "No"), "conditional")
    _says(_root(explorer, "After"), "not yet")
    _says(_root(explorer, "Loose"), "unknown")
    expect(_root(explorer, "Join").locator(".mx__avail")).to_have_count(
        0
    )  # it does not read itself
    # the words are not the only help: a tooltip says why, and the row's name carries the word
    expect(_root(explorer, "Yes").locator(".mx__avail")).to_have_attribute(
        "title", re.compile(r"some ways only.*behind one branch of a condition")
    )
    expect(_root(explorer, "Yes")).to_have_accessible_name(re.compile(r", conditional: "))
    # the values below a node say the same, and a click still puts the same reference in the field
    _root(explorer, "Yes").click()
    _root(explorer, "Join").click()  # another node that reads: the answer changes with it
    expect(explorer).to_contain_text("Availability as seen from: Join")
    _root(explorer, "Yes").click()
    _row(explorer, "output").click()
    expect(explorer.locator(".mx__status")).to_contain_text("${node:Yes.output}")
    # seen from the first branch the other one is not there, and the node after the join is not yet
    page.locator('.ge-node[aria-label$=": Yes"]').click(position={"x": 30, "y": 5})
    page.locator('.ge-node[aria-label$=": Yes"] [data-node-action=explore]').click()
    expect(explorer).to_contain_text("Availability as seen from: Yes")
    _says(_root(explorer, "Check"), "available")
    _says(_root(explorer, "No"), "not yet")
    _says(_root(explorer, "Join"), "not yet")


def test_opened_from_the_symbol_under_the_plus_there_is_no_reader_and_no_availability(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action = _branching(api)
    page.goto(f"{agents_url}/actions/{action['slug']}")
    expect(page.locator(".ge-node").first).to_be_visible()
    page.locator(OPEN).click()
    explorer = page.locator(EXPLORER)
    expect(_root(explorer, "Yes")).to_be_visible()
    expect(explorer.locator(".mx__avail")).to_have_count(0)
    expect(explorer).not_to_contain_text("Availability as seen from")


def test_a_node_in_a_loop_branch_offers_the_loop_values_and_is_conditional_after_the_loop(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action = api.post("/api/actions", json={"name": "Looping"}).json()
    trigger, output = kind_of(api, action, "trigger"), kind_of(api, action, "output")
    for edge in api.get(graph_url(action)).json()["edges"]:
        api.delete(f"{graph_url(action)}/edges/{edge['id']}")
    each = node(api, action, "for_each", name="Each", config={"list": "${var.items}"}, x=40, y=40)
    body = node(
        api, action, "http", name="Body", config={"url": "http://example.test/b"}, x=320, y=0
    )
    after = node(
        api, action, "http", name="Done", config={"url": "http://example.test/d"}, x=320, y=200
    )
    connect(api, action, trigger, "out", each, "in")
    connect(api, action, each, "each", body, "in")
    connect(api, action, body, "pass", each, "next")
    connect(api, action, each, "done", after, "in")
    connect(api, action, after, "pass", output, "pass")
    page.goto(f"{agents_url}/actions/{action['slug']}")
    expect(page.locator(".ge-node").first).to_be_visible()
    explorer = page.locator(EXPLORER)
    for name, loop_values, word in (("Body", True, "available"), ("Done", False, "conditional")):
        page.locator(f'.ge-node[aria-label$=": {name}"]').click(position={"x": 30, "y": 5})
        page.locator(f'.ge-node[aria-label$=": {name}"] [data-node-action=explore]').click()
        expect(_root(explorer, name)).to_have_attribute("aria-selected", "true")
        expect(_root(explorer, "The loop around this node")).to_have_count(1 if loop_values else 0)
        _says(_root(explorer, "Each"), "available")
        if not loop_values:
            _says(_root(explorer, "Body"), word)


def test_a_line_released_on_the_canvas_has_the_entry_that_opens_the_explorer_at_its_source_node_and_adds_nothing(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action = api.post("/api/actions", json={"name": "Wires"}).json()
    node(api, action, "code", name="Compute", x=120, y=40)
    page.set_viewport_size({"width": 1400, "height": 1100})
    page.goto(f"{agents_url}/actions/{action['slug']}")
    expect(page.locator(".ge-node").first).to_be_visible()
    before = api.get(graph_url(action)).json()
    port = page.locator('.ge-node[aria-label$=": Compute"] .ge-port--pass')
    x, y = centre(port)
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 60, y + 220, steps=10)
    page.mouse.up()
    menu = page.locator(".ge-add__menu.is-anchored")
    expect(menu).to_be_visible()
    # the node menu keeps working: the kinds are there and still filtered by the port
    expect(menu.locator(".ge-add__group").first).to_be_visible()
    entry = menu.get_by_role("button", name=re.compile(r"^Mapping explorer"))
    expect(entry).to_have_count(1)
    expect(entry).to_have_attribute(
        "title", "Look up what Compute leaves to map, without adding a node."
    )
    expect(menu.locator("[data-add-extra]")).to_have_count(1)
    entry.click()
    explorer = page.locator(EXPLORER)
    expect(explorer).to_be_visible()
    expect(menu).to_be_hidden()
    expect(_root(explorer, "Compute")).to_have_attribute("aria-selected", "true")
    after = api.get(graph_url(action)).json()
    assert [n["id"] for n in after["nodes"]] == [n["id"] for n in before["nodes"]]
    assert after["edges"] == before["edges"]
    # a line released from the trigger (nothing to map there) has no such entry
    trigger_port = page.locator(".ge-node--trigger .ge-port").first
    tx, ty = centre(trigger_port)
    page.mouse.move(tx, ty)
    page.mouse.down()
    page.mouse.move(tx + 60, ty + 260, steps=10)
    page.mouse.up()
    expect(menu).to_be_visible()
    expect(menu.locator("[data-add-extra]")).to_have_count(0)


def test_an_action_for_guards_lists_the_guard_values_and_its_trigger_opens_them_and_a_pipeline_action_has_none(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """ADR-177 §5.5: the values a guard gives its own action are a root of their own, before the variables, each with its type and text, those that
    exist only sometimes saying when, and one per lane with its title; the note of the Trigger opens the explorer at them. An action for pipelines
    lists none and its Trigger has no note."""
    page = signed_in
    judge = post(api, "/api/actions", name="Judge", purpose="guard")
    # an Edit Fields node, so the run variables have a root the guard values must come before
    node(api, judge, "set", name="Keep", x=400, y=200, config={"fields": "note = 1"})
    lane = api.get("/api/lanes").json()[0]
    page.goto(f"{agents_url}/actions/{judge['slug']}")
    trigger = page.locator(".ge-node--trigger")
    expect(trigger).to_be_visible()
    trigger.focus()
    trigger.press("Enter")  # the Trigger's window
    dialog = page.locator(DIALOG)
    expect(dialog).to_be_visible()
    note = dialog.locator("[data-guard-values-note]")
    expect(note).to_contain_text("When a guard runs this action, it gives it the guard values")
    note.get_by_role("button", name="Show guard values").click()
    explorer = page.locator(EXPLORER)
    expect(explorer).to_be_visible()
    root = _root(explorer, "Guard values")
    expect(root).to_have_attribute("aria-selected", "true")
    expect(root).to_have_attribute("aria-expanded", "true")
    roots = explorer.get_by_role("treeitem", level=1).evaluate_all(
        "rows => rows.map(r => r.getAttribute('aria-label'))"
    )
    assert roots.index("Guard values") < roots.index("Run variables"), roots
    expect(_row(explorer, "note")).to_have_count(0)  # the variables are not mixed into it
    runs = _row(explorer, "runs")
    expect(runs).to_contain_text("Rounds of the scope")
    expect(runs).to_contain_text("number")
    expect(runs).to_have_attribute("title", "${var.guard_runs}")
    expect(_row(explorer, "elapsed")).to_contain_text("Time in the scope, in seconds")
    expect(_row(explorer, "agent_turns")).to_contain_text("only once an agent did something")
    lane_row = _row(explorer, "lane_" + lane["id"].replace("-", "_"))
    expect(lane_row).to_contain_text(f"Artifacts in lane {lane['title']}")
    expect(lane_row).to_contain_text("only when the condition names a lane")
    expect(lane_row).to_have_attribute(
        "title", "${var.guard_lane_" + lane["id"].replace("-", "_") + "}"
    )
    page.keyboard.press("Escape")  # the explorer closes; the window stays
    expect(explorer).to_be_hidden()
    # an action for pipelines: no guard values in the explorer, no note in its Trigger's window
    _editor(page, agents_url, api)
    page.locator(OPEN).click()
    expect(explorer).to_be_visible()
    expect(_root(explorer, "now")).to_be_visible()
    expect(_root(explorer, "Guard values")).to_have_count(0)
    page.locator(OPEN).click()
    trigger = page.locator(".ge-node--trigger")
    trigger.focus()
    trigger.press("Enter")
    expect(dialog).to_be_visible()
    expect(dialog.locator("[data-guard-values-note]")).to_have_count(0)


def test_a_hand_over_tool_offers_each_field_it_defines_as_its_data(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """The fields of the document a Hand Over Tool accepts are its data (ADR-080): the editor reads them from the setting its manifest names
    (``data_fields``), with the type and the description of each, and offers nothing else of the field."""
    page = signed_in
    action = _action(api, "agent")
    ask = next(n for n in api.get(graph_url(action)).json()["nodes"] if n["name"] == "Ask")
    review = node(
        api,
        action,
        "handover_tool",
        name="Review",
        config={
            "tool_name": "report",
            "fields": [
                {
                    "name": "passed",
                    "type": "boolean",
                    "required": True,
                    "description": "Whether the change passed the review.",
                },
                {"name": "reasons", "type": "list"},
            ],
        },
    )
    connect(api, action, review, "tool", ask, "tools")
    for index, each in enumerate(api.get(graph_url(action)).json()["nodes"]):
        api.patch(
            f"{graph_url(action)}/nodes/{each['id']}",
            json={"x": 40 + (index % 3) * 280, "y": 40 + (index // 3) * 160},
        ).raise_for_status()
    page.goto(f"{agents_url}/actions/{action['slug']}")
    expect(page.locator(".ge-node").first).to_be_visible()
    page.locator(OPEN).click()
    explorer = page.locator(EXPLORER)
    _root(explorer, "Review").click()
    _row(explorer, "data").click()
    passed = _row(explorer, "passed")
    expect(passed).to_contain_text("Whether the change passed the review.")
    expect(passed).to_have_accessible_name(
        "passed, true or false"
    )  # the type of the field (boolean) in the explorer's words
    expect(passed).to_contain_text("from settings")
    expect(passed).to_have_attribute("title", "${node:Review.data.passed}")
    # a field of the type list is offered as a list (card #237)
    expect(_row(explorer, "reasons")).to_have_accessible_name(re.compile(r"^reasons, list"))
