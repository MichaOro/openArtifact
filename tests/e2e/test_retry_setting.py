"""Retry on fail in the node dialog (ADR-073, ADR-074): the setting row, the units of the wait, and a bin that never lies over its control."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import Locator, Page, expect

from tests.e2e.helpers import add_setting, eventually, pick_node, settle
from tests.helpers import graph_url


def _code_node_dialog(
    page: Page, base_url: str, api: httpx.Client, kind: str = "code"
) -> dict[str, Any]:
    definition: dict[str, Any] = api.post("/api/actions", json={"name": "Retry check"}).json()
    page.goto(f"{base_url}/actions/{definition['slug']}")
    expect(page.locator(".ge-node--output")).to_be_visible()
    page.click("[data-add-menu]")
    pick_node(page, kind)
    node = page.locator(f".ge-node--{kind}")
    expect(node).to_have_count(1)
    node.dblclick(position={"x": 30, "y": 5})
    expect(page.locator("#node-modal")).to_be_visible()
    return definition


def _retry(api: httpx.Client, definition: dict[str, Any]) -> Any:
    node = next(n for n in api.get(graph_url(definition)).json()["nodes"] if n["kind"] == "code")
    return node["config"].get("retry")


def _row(page: Page) -> Locator:
    return page.locator('#node-modal .ge-optional[data-setting="retry"]')


def test_an_added_retry_starts_on_with_the_defaults_and_stores_them(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition = _code_node_dialog(page, base_url, api)
    assert _retry(api, definition) is None  # a node that never asked for it does not retry
    add_setting(page, "Retry on fail")
    row = _row(page)
    expect(row.get_by_role("switch")).to_have_attribute("aria-checked", "true")
    expect(row.get_by_label("Max. tries")).to_have_value("3")
    expect(row.locator(".duration-input input")).to_have_value("1")
    expect(row.locator(".duration-input select")).to_have_value("sec")
    eventually(
        lambda: _retry(api, definition), {"enabled": True, "max_tries": 3, "wait_ms": 1000}
    )  # stored at once: a row that says On and holds nothing would lie


def test_the_wait_is_typed_in_a_unit_and_kept_in_milliseconds(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition = _code_node_dialog(page, base_url, api)
    add_setting(page, "Retry on fail")
    row = _row(page)
    number, unit = row.locator(".duration-input input"), row.locator(".duration-input select")
    number.fill("90")
    number.press("Enter")
    eventually(lambda: (_retry(api, definition) or {}).get("wait_ms"), 90000)
    unit.select_option(
        "min"
    )  # the number stays, the unit is what the person means: 90 minutes is too long
    expect(row.get_by_role("alert")).to_contain_text("from 0 to 10 min")
    assert _retry(api, definition)["wait_ms"] == 90000  # refused: nothing was sent
    number.fill("2")
    number.press("Enter")
    eventually(lambda: _retry(api, definition)["wait_ms"], 120000)
    number.fill("3467")
    unit.select_option("ms")
    eventually(lambda: _retry(api, definition)["wait_ms"], 3467)
    page.keyboard.press("Escape")
    page.reload()
    page.locator(".ge-node--code").dblclick(position={"x": 30, "y": 5})
    expect(_row(page).locator(".duration-input input")).to_have_value(
        "3467"
    )  # 3467 ms stays 3467 ms
    expect(_row(page).locator(".duration-input select")).to_have_value("ms")


def test_a_wrong_number_of_tries_says_why_and_is_not_sent(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition = _code_node_dialog(page, base_url, api)
    add_setting(page, "Retry on fail")
    tries = _row(page).get_by_label("Max. tries")
    eventually(lambda: _retry(api, definition) is not None, True)
    tries.fill("1")
    tries.press("Enter")
    expect(_row(page).get_by_role("alert")).to_contain_text("a whole number from 2 to 10")
    assert _retry(api, definition)["max_tries"] == 3
    tries.fill("5")
    tries.press("Enter")
    eventually(lambda: _retry(api, definition)["max_tries"], 5)
    expect(_row(page).get_by_role("alert")).to_be_hidden()


def test_off_hides_the_numbers_keeps_them_and_the_bin_takes_the_setting_away(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition = _code_node_dialog(page, base_url, api)
    add_setting(page, "Retry on fail")
    row = _row(page)
    row.get_by_label("Max. tries").fill("4")
    row.get_by_label("Max. tries").press("Enter")
    eventually(lambda: (_retry(api, definition) or {}).get("max_tries"), 4)
    row.get_by_role("switch").click()
    expect(row.get_by_label("Max. tries")).to_be_hidden()
    eventually(lambda: _retry(api, definition), {"enabled": False, "max_tries": 4, "wait_ms": 1000})
    row.get_by_role("switch").click()
    expect(row.get_by_label("Max. tries")).to_have_value(
        "4"
    )  # the number was kept while it was off
    row.locator(".ge-optional__remove").click()
    eventually(lambda: _retry(api, definition), None)
    expect(_row(page)).to_have_count(0)
    page.locator("#node-modal").get_by_role("button", name="Add setting").click()
    expect(page.get_by_role("menuitem", name="Retry on fail")).to_be_visible()  # offered again


def test_the_bin_of_a_setting_never_lies_over_its_control(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """The overlap the owner saw: the bin of 'Input files' (a text area with a copy button in its corner) and the bin of 'If the node fails'.
    A field with its label above the control has the bin in the label's row, above the control; a switch keeps it after the control."""
    _code_node_dialog(page, base_url, api)
    add_setting(page, "If the node fails")
    add_setting(page, "Retry on fail")
    for key in ("on_failure", "retry"):
        row = page.locator(f'#node-modal .ge-optional[data-setting="{key}"]')
        expect(row).to_be_visible()
        control = row.locator(".field__control, .ge-switch").first.bounding_box()
        bin_ = row.locator(".ge-optional__remove").bounding_box()
        assert control is not None and bin_ is not None, key
        apart_across = control["x"] + control["width"] <= bin_["x"] + 0.5
        apart_down = bin_["y"] + bin_["height"] <= control["y"] + 0.5
        assert apart_across or apart_down, f"{key}: the bin lies over its control"
        if (
            key != "retry"
        ):  # label above the control: the bin is in the label's row, never beside or over the control
            assert apart_down, f"{key}: the bin is not above the control"
            label = row.locator(".field__label").bounding_box()
            assert label is not None
            centre = bin_["y"] + bin_["height"] / 2
            assert label["y"] <= centre <= label["y"] + label["height"] + 8, (
                f"{key}: the bin is not in the label's row"
            )
        else:  # a switch has its label on its own line: the bin closes that line
            assert apart_across, key
            centre = bin_["y"] + bin_["height"] / 2
            assert control["y"] <= centre <= control["y"] + control["height"], key
    select = page.locator('#node-modal .ge-optional[data-setting="on_failure"] select')
    box = select.bounding_box()
    assert box is not None and box["width"] > 80, "the select keeps its width"


def test_the_bin_of_input_files_is_above_its_rows_and_clear_of_the_bin_of_a_row(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """'Input files' of the Code node is edited as rows Name | Value (ADR-185 update), each row with a bin of its own at its right end, the side
    where the text area had its copy button: the bin of the setting stays in the label's row, above the rows (ADR-074 addendum)."""
    _code_node_dialog(page, base_url, api, "script")
    add_setting(page, "Input files")
    row = '#node-modal .ge-optional[data-setting="input_files"]'
    expect(page.locator(row).get_by_role("button", name="Remove row 1")).to_be_visible()
    settle(page)  # the boxes are read one after the other: not while the window still moves
    rows = page.locator(f"{row} .ge-fields").bounding_box()
    label = page.locator(f"{row} .field__label").bounding_box()
    row_bin = page.locator(row).get_by_role("button", name="Remove row 1").bounding_box()
    bin_box = page.locator(f"{row} .ge-optional__remove").bounding_box()
    assert rows and label and row_bin and bin_box
    assert bin_box["y"] + bin_box["height"] <= rows["y"] + 0.5, "the bin is not above the rows"
    assert label["y"] <= bin_box["y"] + bin_box["height"] / 2 <= label["y"] + label["height"] + 8, (
        "the bin is not in the label's row"
    )
    assert bin_box["y"] + bin_box["height"] <= row_bin["y"] + 0.5, (
        "the bin lies over the bin of a row"
    )
    page.locator(f"{row} .ge-optional__remove").click()
    expect(page.locator(row)).to_have_count(0)


def test_the_bin_of_a_text_area_is_above_it_and_clear_of_its_copy_button(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """The overlap the owner saw in the Code node: a text area has its copy button in the corner (ADR-074 addendum). 'Input files' was that
    text area until it became rows; 'Description' is a text area of the same kind."""
    _code_node_dialog(page, base_url, api, "script")
    add_setting(page, "Description")
    row = '#node-modal .ge-optional[data-setting="description"]'
    page.locator(f"{row} textarea").fill(
        "Writes the audit report of the run as a file.\n"
    )  # the copy button shows once there is a text
    page.locator(f"{row} textarea").hover()
    area = page.locator(f"{row} textarea").bounding_box()
    label = page.locator(f"{row} .field__label").bounding_box()
    copy_box = page.locator(f"{row} .copy-button").first.bounding_box()
    bin_box = page.locator(f"{row} .ge-optional__remove").bounding_box()
    assert area and label and copy_box and bin_box
    assert bin_box["y"] + bin_box["height"] <= area["y"] + 0.5, "the bin is not above the text area"
    assert label["y"] <= bin_box["y"] + bin_box["height"] / 2 <= label["y"] + label["height"] + 8, (
        "the bin is not in the label's row"
    )
    assert bin_box["y"] + bin_box["height"] <= copy_box["y"] + 0.5, (
        "the bin lies over the copy button"
    )
    page.locator(f"{row} .ge-optional__remove").click()
    expect(page.locator(row)).to_have_count(0)
