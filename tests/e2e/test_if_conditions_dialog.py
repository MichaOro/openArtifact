"""The Conditions of an If node (cards #451, #456): the tree is edited as groups of rows in the first register of the node window, opened by a double click."""

from __future__ import annotations

import re
from typing import Any

import httpx
from playwright.sync_api import Locator, Page, expect

from tests.e2e.helpers import eventually, pick_node
from tests.helpers import graph_url

DIALOG = "#node-window"


def _open_action(page: Page, base_url: str, api: httpx.Client) -> dict[str, Any]:
    definition: dict[str, Any] = api.post("/api/actions", json={"name": "Triage"}).json()
    page.goto(f"{base_url}/actions/{definition['slug']}")
    expect(page.locator(".ge-node--output")).to_be_visible()
    return definition


def _if_node(page: Page, base_url: str, api: httpx.Client) -> tuple[dict[str, Any], Locator]:
    """An action with an If node on its canvas and the settings of that node open."""
    definition = _open_action(page, base_url, api)
    page.click("[data-add-menu]")
    pick_node(page, "if")
    node = page.locator(".ge-node--if")
    expect(node).to_have_count(1)
    node.dblclick(position={"x": 30, "y": 5})
    return definition, node


def _dialog(
    page: Page, base_url: str, api: httpx.Client
) -> tuple[dict[str, Any], Locator, Locator]:
    """The window of a new If node: a double click opens it directly, on the register Conditions (card #456)."""
    definition, node = _if_node(page, base_url, api)
    dialog = page.locator(DIALOG)
    expect(dialog).to_be_visible()
    return definition, node, dialog


def _config(api: httpx.Client, definition: dict[str, Any]) -> dict[str, Any]:
    nodes = api.get(graph_url(definition)).json()["nodes"]
    config: dict[str, Any] = next(n for n in nodes if n["kind"] == "if")["config"] or {}
    return config


def _stored_lefts(api: httpx.Client, definition: dict[str, Any]) -> list[str]:
    """The values (left texts) of the conditions stored in the draft, in the order of the tree's top group."""
    items = _config(api, definition)["conditions"]["items"]
    return [item["left"] for item in items]


def _rows(dialog: Locator) -> Locator:
    return dialog.locator(".rb-row--expression")


def _pick(row: Locator, label: str, option: str) -> None:
    row.get_by_label(label, exact=True).select_option(label=option)


def test_the_tree_is_rows_not_a_text_field_and_case_sensitive_is_set_once_in_the_window(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    # card #456: the inspector with its summary line and its "Edit conditions" button is gone for the If; the window is the one place
    _, node, dialog = _dialog(page, base_url, api)
    expect(page.locator("#node-modal")).not_to_be_visible()
    expect(dialog.locator("textarea")).to_have_count(0)  # the JSON of the tree is no input
    expect(page.get_by_role("button", name="Edit conditions")).to_have_count(0)
    expect(dialog.get_by_label("Case sensitive")).to_have_count(1)  # in the first register, once
    page.keyboard.press("Escape")
    expect(dialog).not_to_be_visible()
    expect(node.locator(".ge-node__kind")).to_have_text("no condition yet")


def test_the_dialog_has_the_node_in_the_title_two_columns_and_one_empty_condition(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _, node, dialog = _dialog(page, base_url, api)
    name = node.locator(".ge-node__name").inner_text()
    expect(dialog.locator(".modal__title")).to_have_text(
        f"If \u2013 {name}"
    )  # the kind and the name; no chip says the kind a second time
    expect(dialog.locator("[data-modal-chip]")).to_have_count(0)
    expect(_rows(dialog)).to_have_count(1)
    row = _rows(dialog)
    expect(row.get_by_label("Type", exact=True)).to_have_value("string")
    expect(row.get_by_label("Operator", exact=True)).to_have_value("equals")
    expect(row.get_by_label("Value", exact=True)).to_have_value("")
    expect(dialog.locator(".cd-side")).to_contain_text("1 of 200 conditions")
    first = dialog.locator(".cd-tree").bounding_box()
    side = dialog.locator(".cd-side").bounding_box()
    assert first and side
    assert side["x"] > first["x"] + first["width"] - 1, (
        "the tree and the options stand side by side"
    )
    footer = dialog.locator("[data-window-status]")
    expect(footer).to_have_text("1 condition has a warning")  # the new condition has no value yet
    _rows(dialog).get_by_label("Value", exact=True).fill("${var.priority}")
    expect(footer).to_have_text("Saved with the node")


def test_a_condition_is_edited_and_saved_with_done_and_cancel_leaves_it_as_it_was(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, node, dialog = _dialog(page, base_url, api)
    row = _rows(dialog)
    row.get_by_label("Value", exact=True).fill("${var.amount}")
    _pick(row, "Type", "Number")
    _pick(row, "Operator", "≥")
    row.get_by_label("Compare with", exact=True).fill("100")
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog).not_to_be_visible()
    assert _stored_lefts(api, definition) == [""], "Cancel saved nothing"
    node.dblclick(position={"x": 30, "y": 5})
    expect(_rows(dialog).get_by_label("Value", exact=True)).to_have_value("")

    row = _rows(dialog)
    row.get_by_label("Value", exact=True).fill("${var.amount}")
    _pick(row, "Type", "Number")
    _pick(row, "Operator", "≥")
    row.get_by_label("Compare with", exact=True).fill("100")
    dialog.get_by_role("button", name="Done").click()
    expect(dialog).not_to_be_visible()
    eventually(
        lambda: _config(api, definition).get("conditions"),
        {
            "type": "group",
            "mode": "all",
            "items": [
                {
                    "type": "condition",
                    "value_type": "number",
                    "operator": ">=",
                    "left": "${var.amount}",
                    "right": "100",
                }
            ],
        },
    )
    expect(node.locator(".ge-node__kind")).to_have_text("${var.amount} >= 100")
    expect(node).to_be_focused()  # the focus is back where it came from: the node


def test_changing_the_type_changes_the_operators_and_keeps_an_operator_the_new_type_has(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _, _, dialog = _dialog(page, base_url, api)
    row = _rows(dialog)
    operators = row.get_by_label("Operator", exact=True)
    assert operators.locator("option").all_inner_texts() == [
        "equals",
        "not equals",
        "contains",
        "not contains",
        "starts with",
        "ends with",
        "is empty",
        "is not empty",
    ]
    _pick(row, "Type", "Number")
    assert operators.locator("option").all_inner_texts()[:6] == ["=", "≠", ">", "<", "≥", "≤"]
    expect(operators).to_have_value("=")  # "equals" is no number operator: the first one is taken
    _pick(row, "Type", "Boolean")
    assert operators.locator("option").all_inner_texts() == [
        "is true",
        "is false",
        "is empty",
        "is not empty",
    ]
    _pick(row, "Operator", "is empty")
    _pick(row, "Type", "Date & Time")
    expect(operators).to_have_value("is empty")  # is empty belongs to every type: it stays
    assert operators.locator("option").all_inner_texts()[:2] == ["is equal to", "is before"]


def test_array_and_object_are_offered_with_their_operators_and_saved_with_done(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, _, dialog = _dialog(page, base_url, api)
    row = _rows(dialog)
    types = row.get_by_label("Type", exact=True)
    assert types.locator("option").all_inner_texts() == [
        "String",
        "Number",
        "Boolean",
        "Date & Time",
        "Array",
        "Object",
    ]  # the server's list, no list of the dialog's own
    operators = row.get_by_label("Operator", exact=True)
    _pick(row, "Type", "Array")
    assert operators.locator("option").all_inner_texts() == [
        "contains",
        "not contains",
        "length equals",
        "length greater than",
        "length less than",
        "is empty",
        "is not empty",
    ]
    expect(operators).to_have_value("contains")  # string "equals" is no array operator
    expect(row.locator(".rb-hint")).to_contain_text("JSON text")
    row.get_by_label("Value", exact=True).fill("${node.Fetch.data.items}")
    _pick(row, "Operator", "length greater than")
    row.get_by_label("Compare with", exact=True).fill("2")
    _pick(row, "Operator", "is empty")
    expect(row.get_by_label("Compare with", exact=True)).to_have_count(0)  # needs no value
    _pick(row, "Operator", "length greater than")
    _pick(row, "Type", "Object")
    assert operators.locator("option").all_inner_texts() == [
        "has key",
        "does not have key",
        "is empty",
        "is not empty",
    ]
    expect(row.locator(".rb-hint")).to_contain_text("a.b")
    row.get_by_label("Compare with", exact=True).fill("owner.name")
    dialog.get_by_role("button", name="Done").click()
    expect(dialog).to_be_hidden()
    eventually(
        lambda: _config(api, definition).get("conditions", {}).get("items"),
        [
            {
                "type": "condition",
                "value_type": "object",
                "operator": "has key",
                "left": "${node.Fetch.data.items}",
                "right": "owner.name",
            }
        ],
    )


def test_an_operator_without_a_value_hides_the_value_to_compare_with(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _, _, dialog = _dialog(page, base_url, api)
    row = _rows(dialog)
    row.get_by_label("Compare with", exact=True).fill("kept")
    _pick(row, "Operator", "is empty")
    expect(row.get_by_label("Compare with", exact=True)).to_have_count(0)
    _pick(row, "Operator", "equals")
    expect(row.get_by_label("Compare with", exact=True)).to_have_value("kept")  # the text stays


def test_the_last_condition_cannot_be_removed_and_a_new_one_can_be_added(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _, _, dialog = _dialog(page, base_url, api)

    def bin_of(index: int) -> Locator:
        return _rows(dialog).nth(index).get_by_role("button", name="Remove this condition")

    expect(bin_of(0)).to_be_disabled()
    dialog.get_by_role("button", name="Add condition").click()
    expect(_rows(dialog)).to_have_count(2)
    expect(bin_of(0)).to_be_enabled()
    bin_of(0).click()
    expect(_rows(dialog)).to_have_count(1)
    expect(bin_of(0)).to_be_disabled()


def test_groups_nest_and_the_fourth_level_asks_before_it_is_added(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, _, dialog = _dialog(page, base_url, api)
    add_group = dialog.get_by_role("button", name="Add group")
    add_group.first.click()  # depth 2
    expect(dialog.locator(".rb-group")).to_have_count(2)
    expect(dialog.locator(".rb-group").nth(1)).to_have_attribute("data-mode", "any")
    expect(_rows(dialog)).to_have_count(2)  # a new group holds one condition
    add_group.first.click()  # in the inner group (its buttons come first in the document): depth 3, no question
    expect(dialog.locator(".rb-group")).to_have_count(3)
    expect(page.locator("#confirm-modal")).not_to_be_visible()

    add_group.first.click()  # depth 4: asks
    confirm = page.locator("#confirm-modal")
    expect(confirm).to_be_visible()
    expect(confirm.locator("[data-confirm-message]")).to_contain_text("Are you sure?")
    confirm.get_by_role("button", name="Cancel").click()
    expect(confirm).not_to_be_visible()
    expect(dialog.locator(".rb-group")).to_have_count(3)  # nothing was added

    add_group.first.click()
    confirm.locator("[data-confirm]").click()
    expect(confirm).not_to_be_visible()
    expect(dialog.locator(".rb-group")).to_have_count(4)  # a hint, no ban
    expect(dialog.locator(".rb-group").nth(3).locator(".rb-row--expression")).to_have_count(1)
    expect(dialog.get_by_role("button", name="Add group")).to_have_count(
        4
    )  # the server allows ten levels
    inner = dialog.locator(".rb-group").nth(3).locator(".rb-row--expression .rb-left")
    expect(inner).to_be_focused()  # the new row is where the user goes on

    inner.fill("${var.deep}")
    dialog.get_by_role("button", name="Done").click()
    expect(dialog).not_to_be_visible()

    def depth() -> int:
        tree = _config(api, definition)["conditions"]
        levels = 0
        while tree["items"] and tree["items"][-1]["type"] == "group":
            tree = tree["items"][-1]
            levels += 1
        return levels

    eventually(depth, 3)


def test_an_empty_value_is_a_warning_on_its_row_and_done_stays_possible(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, _, dialog = _dialog(page, base_url, api)
    row = _rows(dialog)
    problem = row.locator(".rb-problem")
    expect(problem).to_contain_text("Warning: The value is empty")
    expect(row).to_have_attribute("data-problem", "warning")
    expect(dialog.locator("[data-window-status]")).to_have_text("1 condition has a warning")
    row.get_by_label("Value", exact=True).fill("${var.priority}")
    expect(problem).to_be_hidden()
    expect(dialog.locator("[data-window-status]")).to_have_text("Saved with the node")
    row.get_by_label("Value", exact=True).fill("")
    expect(problem).to_be_visible()
    dialog.get_by_role(
        "button", name="Done"
    ).click()  # a draft may be saved with it: the check says so before publishing
    expect(dialog).not_to_be_visible()
    findings = api.get(f"{graph_url(definition)}/check").json()["findings"]
    assert [f["code"] for f in findings if f["code"].startswith("condition_")] == [
        "condition_value_empty"
    ]


def test_a_refusal_of_the_server_stays_in_the_dialog_and_is_shown_on_the_row_it_names(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, _, dialog = _dialog(page, base_url, api)
    dialog.get_by_role("button", name="Add condition").click()
    rows = _rows(dialog)
    rows.nth(0).get_by_label("Value", exact=True).fill("${var.a}")
    rows.nth(1).get_by_label("Value", exact=True).fill("${var.b}")
    rows.nth(1).get_by_label("Compare with", exact=True).fill(
        "x" * 501
    )  # more than the server takes
    dialog.get_by_role("button", name="Done").click()
    expect(dialog).to_be_visible()
    expect(rows.nth(1).locator(".rb-problem")).to_contain_text("Error:")
    expect(rows.nth(1).locator(".rb-problem")).to_contain_text("longer than 500")
    expect(rows.nth(1)).to_have_attribute("data-problem", "error")
    expect(rows.nth(0)).not_to_have_attribute("data-problem", "error")
    expect(dialog.locator("[data-form-error]")).to_contain_text("longer than 500")
    expect(dialog.locator("[data-window-status]")).to_have_text("1 condition has an error")
    assert _stored_lefts(api, definition) == [""], (
        "nothing was stored: the tree is the one of a new node"
    )
    rows.nth(1).get_by_label("Compare with", exact=True).fill(
        "fine"
    )  # editing the row takes its error away
    expect(rows.nth(1)).not_to_have_attribute("data-problem", "error")
    dialog.get_by_role("button", name="Done").click()
    expect(dialog).not_to_be_visible()


def test_case_sensitive_is_active_only_while_a_string_condition_exists_and_is_saved_with_done(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, _, dialog = _dialog(page, base_url, api)
    case = dialog.get_by_label("Case sensitive")
    expect(case).to_be_enabled()
    expect(case).to_be_checked()
    expect(dialog.locator("#conditions-case-note")).to_have_text(
        "Applies to String conditions only."
    )
    _pick(_rows(dialog), "Type", "Number")
    expect(case).to_be_disabled()
    expect(dialog.locator("#conditions-case-note")).to_contain_text("no String condition")
    dialog.get_by_role("button", name="Add condition").click()
    expect(case).to_be_enabled()  # the new condition is a string
    case.uncheck()
    _rows(dialog).nth(0).get_by_label("Value", exact=True).fill("${var.n}")
    _rows(dialog).nth(1).get_by_label("Value", exact=True).fill("${var.s}")
    dialog.get_by_role("button", name="Done").click()
    expect(dialog).not_to_be_visible()
    eventually(lambda: _config(api, definition).get("case_sensitive"), False)


def test_the_value_offers_references_and_the_error_kinds_after_an_error_kind(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _, _, dialog = _dialog(page, base_url, api)
    row = _rows(dialog)
    value = row.get_by_label("Value", exact=True)
    value.click()
    value.press_sequentially("${")
    options = page.get_by_role("listbox", name="References").get_by_role("option")
    expect(options.first).to_be_visible()
    texts = options.all_inner_texts()
    assert any("now" in text for text in texts), texts  # ${now}, the time of the check
    value.press("Escape")
    value.fill("${(Work).error_kind}")
    compare = row.get_by_label("Compare with", exact=True)
    compare.focus()
    expect(compare).to_have_attribute("list", "error-kinds-list")
    value.fill("${var.plain}")
    compare.focus()
    expect(compare).not_to_have_attribute("list", "error-kinds-list")


def test_the_date_row_offers_now_as_a_chip_that_fills_the_value_to_compare_with(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _, _, dialog = _dialog(page, base_url, api)
    row = _rows(dialog)
    expect(row.locator(".rb-insert")).to_have_count(0)
    _pick(row, "Type", "Date & Time")
    expect(row.locator(".rb-hint")).to_contain_text("ISO 8601")
    row.get_by_role("button", name="Insert ${now} into the value to compare with").click()
    expect(row.get_by_label("Compare with", exact=True)).to_have_value("${now}")


def test_the_dialog_is_reached_and_left_by_the_keyboard(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _, node, dialog = _dialog(page, base_url, api)
    row = _rows(dialog)
    expect(
        row.get_by_label("Value", exact=True)
    ).to_be_focused()  # the dialog starts at the first text
    order: list[str] = []
    for _ in range(5):
        page.keyboard.press("Tab")
        order.append(
            page.evaluate(
                "document.activeElement.getAttribute('aria-label') || document.activeElement.textContent.trim()"
            )
        )
    # the bin of the only condition is off, so the order goes on to the buttons under the rows
    assert order == ["Type", "Operator", "Compare with", "Add condition", "Add group"], order
    row.get_by_label("Type", exact=True).focus()
    page.keyboard.press("ArrowDown")  # a native select: the arrows choose
    expect(row.get_by_label("Type", exact=True)).to_have_value("number")
    page.keyboard.press("Escape")
    confirm = page.locator(
        "#confirm-modal"
    )  # the Type was changed: Escape asks before it drops that (card #456)
    expect(confirm).to_be_visible()
    expect(dialog).to_be_visible()  # only the top dialog closes
    confirm.get_by_role("button", name="Discard").click()
    expect(dialog).not_to_be_visible()
    expect(
        page.locator("#node-modal")
    ).not_to_be_visible()  # the If has no inspector under its window
    expect(node).to_be_focused()


def test_the_rows_have_names_for_a_screen_reader(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _, _, dialog = _dialog(page, base_url, api)
    dialog.get_by_role("button", name="Add group").first.click()
    expect(dialog.get_by_role("group").first).to_be_visible()
    for name in ("All or any of the conditions", "Value", "Type", "Operator", "Compare with"):
        expect(dialog.get_by_label(name, exact=True)).to_have_count(
            2
        )  # the root and the new group each have theirs
    expect(dialog.get_by_role("button", name="Remove this group")).to_have_count(1)
    expect(dialog.get_by_role("button", name="Remove this condition")).to_have_count(2)
    row = _rows(dialog).first
    expect(row.get_by_label("Value", exact=True)).to_have_attribute(
        "aria-describedby", re.compile(r"-problem-")
    )
    expect(dialog.locator("[data-window-status]")).to_have_attribute("aria-live", "polite")


def test_on_a_narrow_screen_the_dialog_fits_and_a_row_stacks(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    page.set_viewport_size({"width": 390, "height": 800})
    _, _, dialog = _dialog(page, base_url, api)
    dialog.get_by_role("button", name="Add group").first.click()
    panel = dialog.locator(".modal__panel").bounding_box()
    assert panel and panel["x"] >= 0 and panel["x"] + panel["width"] <= 390 + 1
    sideways = dialog.evaluate(
        "d => { const p = d.querySelector('.modal__panel'); return p.scrollWidth > p.clientWidth + 4; }"
    )
    assert not sideways, "the dialog does not scroll sideways"
    row = _rows(dialog).first
    value = row.get_by_label("Value", exact=True).bounding_box()
    kind = row.get_by_label("Type", exact=True).bounding_box()
    operator = row.get_by_label("Operator", exact=True).bounding_box()
    compare = row.get_by_label("Compare with", exact=True).bounding_box()
    assert value and kind and operator and compare
    assert kind["y"] > value["y"] and operator["y"] > kind["y"] and compare["y"] > operator["y"], (
        "one control a line"
    )
    side = dialog.locator(".cd-side").bounding_box()
    tree = dialog.locator(".cd-tree").bounding_box()
    assert side and tree and side["y"] > tree["y"], "the options come under the tree"
    expect(dialog.get_by_role("button", name="Done")).to_be_visible()
