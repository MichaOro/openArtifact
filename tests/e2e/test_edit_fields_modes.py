"""The Edit Fields node in the browser: the window with two registers (Fields, Settings), the three modes, the live check of the JSON with the line of
the problem, and what Done saves. The pure rules of the JSON check are tested in ``tests/js/edit-fields-model.test.mjs``."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import Locator, Page, expect

from tests.e2e.edit_fields_rows import fill_rows, rows
from tests.e2e.helpers import eventually, pick_node
from tests.helpers import graph_url

WINDOW = "#node-window"
INSPECTOR = "#node-modal"


def _open(page: Page, base_url: str, api: httpx.Client) -> tuple[dict[str, Any], Locator, Locator]:
    """An action with an Edit Fields node, opened by a double click: the definition, the node on the canvas and the window."""
    definition: dict[str, Any] = api.post("/api/actions", json={"name": "Prepare"}).json()
    page.goto(f"{base_url}/actions/{definition['slug']}")
    expect(page.locator(".ge-node--output")).to_be_visible()
    page.click("[data-add-menu]")
    pick_node(page, "set")
    node = page.locator(".ge-node--set")
    expect(node).to_have_count(1)
    node.dblclick(position={"x": 30, "y": 5})
    window = page.locator(WINDOW)
    expect(window).to_be_visible()
    return definition, node, window


def _config(api: httpx.Client, definition: dict[str, Any]) -> dict[str, Any]:
    nodes = api.get(graph_url(definition)).json()["nodes"]
    config: dict[str, Any] = next(n for n in nodes if n["kind"] == "set")["config"] or {}
    return config


def _fields(window: Locator) -> Locator:
    return window.get_by_role("group", name="Fields", exact=True)  # the rows of the Mapping mode


def _json(window: Locator) -> Locator:
    return window.get_by_role("textbox", name="JSON", exact=True)


def test_a_double_click_opens_the_window_with_the_registers_fields_and_settings_on_mapping(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _, node, window = _open(page, base_url, api)
    expect(page.locator(INSPECTOR)).not_to_be_visible()
    name = node.locator(".ge-node__name").inner_text()
    expect(window.locator(".modal__title")).to_have_text(f"Edit Fields \u2013 {name}")
    expect(window.get_by_role("tab")).to_have_text(["Fields", "Settings"])
    expect(window.get_by_label("Mode", exact=True)).to_have_value("mapping")
    expect(_fields(window)).to_be_visible()
    expect(_json(window)).to_be_hidden()
    expect(window.get_by_role("textbox", name="Variable name", exact=True)).to_be_hidden()
    window.get_by_role("tab", name="Settings").click()
    panel = window.get_by_role("tabpanel")
    expect(panel.get_by_label("Value types")).to_be_visible()
    expect(panel.get_by_label("Mode", exact=True)).to_have_count(0)  # the first register holds it
    expect(panel.get_by_label("JSON", exact=True)).to_have_count(0)


def test_a_row_has_a_name_a_type_and_a_value_and_done_saves_the_lines(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, node, window = _open(page, base_url, api)
    expect(rows(window)).to_have_count(1)  # a node without fields starts with one row to type in
    expect(rows(window).locator(".sf__type")).to_have_value(
        "string"
    )  # a new row shows String, which is what a row without a type stores
    expect(rows(window).locator(".sf__type option")).to_have_text(
        ["String", "Number", "Boolean", "JSON"]
    )
    fill_rows(window, "score: number = 3\nname = Ann\nactive: boolean = true")
    expect(rows(window)).to_have_count(3)
    window.get_by_role("button", name="Done").click()
    expect(window).not_to_be_visible()
    eventually(
        lambda: _config(api, definition).get("fields"),
        "score: number = 3\nname = Ann\nactive: boolean = true",
    )
    expect(node.locator(".ge-node__kind")).to_have_text("score, name, active")
    node.dblclick(position={"x": 30, "y": 5})  # opened again, the rows are what was saved
    expect(window).to_be_visible()
    for index, (name, kind, value) in enumerate(
        [("score", "number", "3"), ("name", "string", "Ann"), ("active", "boolean", "true")]
    ):
        row = rows(window).nth(index)
        expect(row.locator(".sf__name")).to_have_value(name)
        expect(row.locator(".sf__type")).to_have_value(kind)
        expect(row.locator(".sf__extra")).to_have_value(value)


def test_a_row_without_a_type_shows_the_type_its_value_gets_and_is_not_rewritten(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, node, window = _open(page, base_url, api)
    window.get_by_role("tab", name="Settings").click()
    window.get_by_role("tabpanel").get_by_label("Value types").select_option("detect")
    window.get_by_role("tab", name="Fields").click()
    fill_rows(window, "a = 3\nb = high\nc: string = 4")
    window.get_by_role("button", name="Done").click()
    expect(window).not_to_be_visible()
    eventually(lambda: _config(api, definition).get("fields"), "a = 3\nb = high\nc: string = 4")
    node.dblclick(position={"x": 30, "y": 5})
    expect(window).to_be_visible()
    for index, kind in enumerate(
        ["number", "string", "string"]
    ):  # as the node stores them: a is detected, c was told
        expect(rows(window).nth(index).locator(".sf__type")).to_have_value(kind)
    rows(window).nth(0).locator(".sf__extra").fill("true")
    expect(rows(window).nth(0).locator(".sf__type")).to_have_value(
        "boolean"
    )  # it follows the value while it is typed
    window.get_by_role("button", name="Done").click()
    expect(window).not_to_be_visible()
    # the rows nobody gave a type are written without one, so the meaning is the node's setting as before
    eventually(lambda: _config(api, definition).get("fields"), "a = true\nb = high\nc: string = 4")


def test_a_row_can_be_removed_and_a_wrong_name_is_told_before_done(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, _, window = _open(page, base_url, api)
    fill_rows(window, "a = 1\nb = 2")
    rows(window).nth(0).get_by_role("button", name="Remove a").click()
    expect(rows(window)).to_have_count(1)
    expect(rows(window).locator(".sf__name")).to_have_value("b")
    rows(window).locator(".sf__name").fill("Bad")
    expect(window.get_by_role("alert").filter(has_text="is not a variable name")).to_have_text(
        "Field 1 is not a variable name: use lowercase letters, digits and underscores, starting with a letter."
    )
    rows(window).locator(".sf__name").fill("good")
    expect(window.get_by_role("alert").filter(has_text="is not a variable name")).to_be_hidden()
    window.get_by_role("button", name="Done").click()
    expect(window).not_to_be_visible()
    eventually(lambda: _config(api, definition).get("fields"), "good = 2")


def _names(window: Locator, expected: list[str]) -> None:
    """The rows stand in this order (by their names)."""
    for index, name in enumerate(expected):
        expect(rows(window).nth(index).locator(".sf__name")).to_have_value(name)


def test_on_a_small_screen_the_rows_have_arrows_that_move_them_and_done_saves_the_new_order(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    page.set_viewport_size({"width": 390, "height": 800})
    definition, _, window = _open(page, base_url, api)
    fill_rows(window, "a = 1\nb = 2\nc = 3")
    first = rows(window).nth(0)
    expect(
        first.get_by_role("button", name="Move a up")
    ).to_be_disabled()  # the first row cannot go up
    expect(rows(window).nth(2).get_by_role("button", name="Move c down")).to_be_disabled()
    first.get_by_role("button", name="Move a down").click()
    _names(window, ["b", "a", "c"])
    expect(
        rows(window).nth(0).get_by_role("button", name="Move b up")
    ).to_be_disabled()  # b is first now
    expect(
        rows(window).nth(1).get_by_role("button", name="Move a down")
    ).to_be_focused()  # the key stays at the moved row
    rows(window).nth(2).get_by_role("button", name="Move c up").click()
    _names(window, ["b", "c", "a"])
    window.get_by_role("button", name="Done").click()
    expect(window).not_to_be_visible()
    eventually(lambda: _config(api, definition).get("fields"), "b = 2\nc = 3\na = 1")


def test_on_a_wide_screen_the_rows_have_only_the_handle_to_reorder_them(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _, _, window = _open(page, base_url, api)
    fill_rows(window, "a = 1\nb = 2")
    expect(rows(window).first.locator(".sf__grip")).to_be_visible()
    for label in (
        "Move a down",
        "Move b up",
    ):  # the buttons are in the row, but not shown (a role query would not find them at all)
        arrow = window.locator(f'button[aria-label="{label}"]')
        expect(arrow).to_have_count(1)
        expect(arrow).to_be_hidden()


def test_the_json_mode_shows_the_line_of_a_problem_while_typing_and_done_saves_it(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, node, window = _open(page, base_url, api)
    window.get_by_label("Mode", exact=True).select_option("json")
    code = _json(window)
    expect(code).to_be_visible()
    expect(_fields(window)).to_be_hidden()
    code.fill('{\n  "priority": "high",\n  "score": }')
    problem = window.get_by_role("alert").filter(has_text="Line 3, column 12")
    expect(problem).to_have_text("Line 3, column 12: a value is expected here")
    code.fill('{\n  "priority": "high",\n  "MyField": 1\n}')
    expect(window.get_by_role("alert").filter(has_text="Line 3, column 3")).to_have_text(
        "Line 3, column 3: the key 'MyField' ($.MyField) is not a variable name: use lowercase letters, "
        "digits and underscores, starting with a letter"
    )
    code.fill('{\n  "priority": "high",\n  "config": {"limit": 7}\n}')
    expect(window.get_by_role("alert").filter(has_text="Line")).to_have_count(0)
    window.get_by_role("button", name="Done").click()
    expect(window).not_to_be_visible()
    eventually(lambda: _config(api, definition).get("mode"), "json")
    assert (
        _config(api, definition)["json"] == '{\n  "priority": "high",\n  "config": {"limit": 7}\n}'
    )
    expect(node.locator(".ge-node__kind")).to_have_text("JSON: priority, config")


def test_the_markdown_mode_has_a_name_and_a_long_text_with_copy_and_done_saves_both(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, node, window = _open(page, base_url, api)
    window.get_by_label("Mode", exact=True).select_option("markdown")
    name, text = (
        window.get_by_role("textbox", name="Variable name", exact=True),
        window.get_by_role("textbox", name="Text", exact=True),
    )
    expect(name).to_be_visible()
    expect(_fields(window)).to_be_hidden()
    name.fill("report")
    text.fill("# Report\n\nFor ${card.title}")
    expect(window.locator("[data-mode='markdown'] .copy-button")).to_be_visible()
    window.get_by_role("button", name="Done").click()
    expect(window).not_to_be_visible()
    eventually(lambda: _config(api, definition).get("markdown_name"), "report")
    config = _config(api, definition)
    assert (config["mode"], config["markdown"]) == ("markdown", "# Report\n\nFor ${card.title}")
    expect(node.locator(".ge-node__kind")).to_have_text("Markdown: report")


def test_the_text_typed_in_one_mode_is_still_there_when_the_user_comes_back_to_it(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _, _, window = _open(page, base_url, api)
    fill_rows(window, "a = 1")
    mode = window.get_by_label("Mode", exact=True)
    mode.select_option("json")
    _json(window).fill('{"b": 2}')
    mode.select_option("markdown")
    window.get_by_role("textbox", name="Text", exact=True).fill("kept")
    mode.select_option("mapping")
    expect(rows(window)).to_have_count(1)
    expect(rows(window).locator(".sf__name")).to_have_value("a")
    expect(rows(window).locator(".sf__extra")).to_have_value("1")
    mode.select_option("json")
    expect(_json(window)).to_have_value('{"b": 2}')
    mode.select_option("markdown")
    expect(window.get_by_role("textbox", name="Text", exact=True)).to_have_value("kept")


def test_a_refusal_of_the_server_stays_at_its_field_and_the_window_stays_open(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, _, window = _open(page, base_url, api)
    window.get_by_label("Mode", exact=True).select_option("markdown")
    window.get_by_role("textbox", name="Variable name", exact=True).fill("Report")
    window.get_by_role("button", name="Done").click()
    expect(window).to_be_visible()
    message = "'Report' is not a variable name"
    expect(window.locator(".field__error").filter(has_text=message)).to_be_visible()  # at the field
    expect(window.locator("[data-form-error]")).to_contain_text(message)  # and in the window
    assert _config(api, definition).get("markdown_name") in (None, "")


def test_cancel_saves_nothing(page: Page, base_url: str, api: httpx.Client) -> None:
    definition, _, window = _open(page, base_url, api)
    window.get_by_label("Mode", exact=True).select_option("json")
    _json(window).fill('{"a": 1}')
    window.get_by_role("button", name="Cancel").click()
    expect(window).not_to_be_visible()
    config = _config(api, definition)
    assert config.get("mode") in (None, "mapping") and not config.get("json")
