"""The settings of the Artifact node follow the catalog (card #183, ADR-111 add. 1): the pickers of the changes are the shared combobox
(never a native datalist, whose dark popup is not the app's), "Add change" is the shared ghost button with the action menu like "Add
criterion" of the sorting editor, and the number of a card shows the title of that card under it, so the user sees that the mapping worked."""

from __future__ import annotations

import re
from typing import Any

import httpx
from playwright.sync_api import Locator, Page, expect

from tests.e2e.helpers import eventually, pick_node
from tests.helpers import graph_url


def _open_node(page: Page, base_url: str, api: httpx.Client, operation: str) -> tuple[Any, Locator]:
    """An action definition with an Artifact node of the first shape (it has an operation: a node that is added now has the second shape), its
    dialog open, Resource Artifact and this operation chosen."""
    definition = api.post("/api/actions", json={"name": "Artifact UI"}).json()
    made = api.post(
        f"{graph_url(definition)}/nodes",
        json={"kind": "artifact", "config": {"operation": "Get comments"}},
    )
    made.raise_for_status()
    page.goto(f"{base_url}/actions/{definition['slug']}")
    expect(page.locator(".ge-node--output")).to_be_visible()
    page.locator(".ge-node--artifact").dblclick(position={"x": 30, "y": 5})
    dialog = page.locator("#node-modal")
    expect(dialog).to_be_visible()
    dialog.get_by_label("Resource", exact=True).select_option("Artifact")
    dialog.get_by_label("Operation", exact=True).select_option(label=operation)
    return definition, dialog


def _open_new_node(page: Page, base_url: str, api: httpx.Client) -> tuple[Any, Locator]:
    """An action definition with an Artifact node added from the menu, its dialog open: the second shape (Operator, Resource)."""
    definition = api.post("/api/actions", json={"name": "Artifact UI"}).json()
    page.goto(f"{base_url}/actions/{definition['slug']}")
    expect(page.locator(".ge-node--output")).to_be_visible()
    page.click("[data-add-menu]")
    pick_node(page, "artifact")
    page.locator(".ge-node--artifact").dblclick(position={"x": 30, "y": 5})
    dialog = page.locator("#node-modal")
    expect(dialog).to_be_visible()
    return definition, dialog


def _config(api: httpx.Client, definition: Any) -> dict[str, Any]:
    nodes = api.get(graph_url(definition)).json()["nodes"]
    return next(n["config"] for n in nodes if n["kind"] == "artifact")


def _add_change(page: Page, dialog: Locator, name: str) -> None:
    dialog.get_by_role("button", name="Add change").click()
    page.get_by_role("menuitem", name=name, exact=True).click()


def test_add_change_is_the_ghost_button_with_the_action_menu_and_a_used_kind_is_not_offered_again(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _, dialog = _open_node(page, base_url, api, "Update")
    add = dialog.get_by_role("button", name="Add change")
    expect(add).to_have_class(
        re.compile(r"\bbutton--ghost\b")
    )  # the add button of the sorting editor, not a native select
    expect(dialog.locator("select.ge-sources__add")).to_have_count(0)
    add.click()
    menu = page.get_by_role("menu")
    expect(menu).to_be_visible()
    items = menu.get_by_role("menuitem")
    assert "Set title" in items.all_inner_texts()
    assert "Archive" in items.all_inner_texts()
    page.get_by_role("menuitem", name="Set title", exact=True).click()
    expect(dialog.locator(".ge-change")).to_have_count(1)
    add.click()
    # Set title can be there once: it is not offered again (a field, a label are repeatable and stay)
    assert "Set title" not in page.get_by_role("menu").get_by_role("menuitem").all_inner_texts()
    assert "Set field" in page.get_by_role("menu").get_by_role("menuitem").all_inner_texts()


def test_the_pickers_of_the_changes_are_the_shared_combobox_and_no_native_datalist(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    api.put(
        "/api/artifact-fields",
        json={"fields": [{"name": "repository", "label": "Repository", "kind": "text"}]},
    ).raise_for_status()
    api.post("/api/board/states", json={"name": "Reviewing", "tone": "blue"}).raise_for_status()
    definition, dialog = _open_node(page, base_url, api, "Update")
    _add_change(page, dialog, "Set field")
    _add_change(page, dialog, "Set state")
    expect(dialog.locator("datalist")).to_have_count(
        0
    )  # the dark native popup of the owner's screenshot
    assert dialog.locator("input[list]").count() == 0
    field_picker = dialog.get_by_role("combobox", name=re.compile("Field name"))
    expect(field_picker).to_have_count(1)
    field_picker.click()
    field_picker.press("ArrowDown")
    listbox = page.get_by_role("listbox")
    expect(listbox).to_be_visible()
    expect(listbox).to_have_class(re.compile(r"\bcombobox__list\b"))  # the shared popup of the app
    expect(listbox.get_by_role("option", name="repository")).to_be_visible()
    # the look is the shared one: the same background as the other popups of the app (a menu), not the browser's dark popup
    page.keyboard.press("Escape")
    expect(dialog).to_be_visible()  # Escape closed only the list
    field_picker.click()
    field_picker.press("ArrowDown")
    page.get_by_role("option", name="repository").click()
    expect(field_picker).to_have_value("repository")
    eventually(lambda: _config(api, definition)["changes"][0].get("field"), "repository")
    # a text that is no choice (a reference) is kept as typed, and saved when the field is confirmed
    value = dialog.get_by_label(re.compile("Value: Set field"))
    value.fill("${node.Create.data.number}")
    value.press("Enter")
    eventually(
        lambda: _config(api, definition)["changes"][0].get("value"), "${node.Create.data.number}"
    )
    # a name that is not defined is kept as typed too: the combobox of a state takes text that is no choice
    state_text = dialog.get_by_role("combobox", name=re.compile("Value: Set state"))
    state_text.fill("${var.state}")
    state_text.press("Enter")
    eventually(lambda: _config(api, definition)["changes"][1].get("value"), "${var.state}")
    # a state is chosen from the defined ones
    state = dialog.get_by_role("combobox", name=re.compile("Value: Set state"))
    state.click()
    state.press("ArrowDown")
    page.get_by_role("option", name="Reviewing").click()
    eventually(lambda: _config(api, definition)["changes"][1].get("value"), "Reviewing")


def test_the_card_number_shows_the_title_of_the_card_under_it(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    card = api.post("/api/tasks", json={"title": "Write the release notes", "status": "backlog"})
    card.raise_for_status()
    number = card.json()["number"]
    _, dialog = _open_node(page, base_url, api, "Update")
    dialog.get_by_label("Artifact", exact=True).select_option("Another artifact")
    field = dialog.get_by_label("Card number", exact=True)
    note = dialog.locator(".card-ref")
    expect(note).to_be_hidden()  # nothing typed: no line
    field.fill(str(number))
    expect(note).to_have_text(f"#{number} · Write the release notes")
    expect(note).not_to_have_class(re.compile("is-error"))
    field.fill("987654")
    expect(note).to_have_text("No card with the number 987654")
    expect(note).to_have_class(re.compile("is-error"))
    field.fill("${node.Create.data.number}")
    expect(note).to_have_text("Resolved when the pipeline runs")
    expect(note).not_to_have_class(re.compile("is-error"))
    assert "-" not in note.inner_text().split("·")[0]  # no id of a card is ever shown


def test_an_archived_card_is_marked_and_the_parent_of_a_change_shows_the_same_line(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    card = api.post("/api/tasks", json={"title": "Old epic", "status": "backlog"}).json()
    api.post(f"/api/tasks/{card['id']}/archive").raise_for_status()
    _, dialog = _open_node(page, base_url, api, "Update")
    dialog.get_by_label("Artifact", exact=True).select_option("Another artifact")
    dialog.get_by_label("Card number", exact=True).fill(str(card["number"]))
    note = dialog.locator("[data-state=found]").first
    expect(note).to_contain_text(f"#{card['number']} · Old epic")
    expect(note.locator(".mg-chip")).to_have_text("Archived")
    _add_change(page, dialog, "Set parent")
    parent = dialog.get_by_label(re.compile("Value: Set parent"))
    parent.fill(str(card["number"]))
    expect(dialog.locator(".ge-change .card-ref")).to_contain_text("Old epic")
    parent.fill("4242424")
    expect(dialog.locator(".ge-change .card-ref")).to_have_text("No card with the number 4242424")


def test_a_node_that_is_added_has_operator_and_resource_and_shows_what_the_pair_needs(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    card = api.post("/api/tasks", json={"title": "Plan the week", "status": "backlog"}).json()
    definition, dialog = _open_new_node(page, base_url, api)
    expect(dialog.get_by_label("Operator", exact=True)).to_have_value("Get")
    expect(dialog.get_by_label("Resource", exact=True)).to_have_value("Comment")
    expect(dialog.get_by_label("Operation", exact=True)).to_have_count(
        0
    )  # the first shape's settings are not drawn
    expect(dialog.get_by_label("Allow deleting")).to_have_count(0)
    expect(dialog.get_by_label("How many", exact=True)).to_be_visible()
    # the options are the resources that Get is offered for
    options = dialog.get_by_label("Resource", exact=True).locator("option").all_inner_texts()
    assert options == [
        "Body",
        "Title",
        "Comment",
        "Label",
        "Status",
        "Lane",
        "Parent",
        "Artifact field",
        "Pin",
        "Children",  # ADR-182 section 2.1
    ]
    assert dialog.get_by_label("Operator", exact=True).locator("option").all_inner_texts() == [
        "Get",
        "Create",
        "Update",
        "Remove",
        "Archive",
        "Delete",
        "Start",  # ADR-182 section 2.1
        "Wake",
    ]
    dialog.get_by_label("Resource", exact=True).select_option(label="Artifact field")
    expect(dialog.get_by_label("Field", exact=True)).to_be_visible()
    expect(dialog.get_by_label("How many", exact=True)).to_have_count(0)
    eventually(lambda: _config(api, definition)["object"], "Artifact field")
    dialog.get_by_label("Resource", exact=True).select_option(label="Body")
    expect(dialog.get_by_label("Field", exact=True)).to_have_count(0)
    # another card: the number is asked for and shows the title of the card, as the number of the first shape does
    dialog.get_by_label("Artifact", exact=True).select_option("Another artifact")
    number = dialog.get_by_label("Card number", exact=True)
    number.fill(str(card["number"]))
    expect(dialog.locator(".card-ref")).to_have_text(f"#{card['number']} · Plan the week")
    number.press("Enter")  # a text is saved when it is confirmed
    eventually(lambda: _config(api, definition)["card_number"], str(card["number"]))
    config = _config(api, definition)
    assert (config["operator"], config["object"], config["which_card"]) == (
        "Get",
        "Body",
        "Another artifact",
    )
    assert config["operation"] is None
    page.keyboard.press("Escape")
    expect(page.locator(".ge-node--artifact")).to_contain_text("Get · Body · another card")


def test_create_and_remove_offer_their_resources_and_show_what_each_needs(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, dialog = _open_new_node(page, base_url, api)
    operator, resource = (
        dialog.get_by_label("Operator", exact=True),
        dialog.get_by_label("Resource", exact=True),
    )
    operator.select_option(label="Create")
    eventually(lambda: _config(api, definition)["operator"], "Create")
    expect(resource.locator("option")).to_have_text(["Comment", "Label", "Card"])
    expect(resource).to_have_value("Comment")
    # a comment: what it is written as, and the text; a question says so on the card
    expect(dialog.get_by_label("Write as", exact=True)).to_have_value("Comment")
    text = dialog.get_by_label("Value", exact=True)
    text.fill("Looked at ${card.title}")
    text.press("Tab")
    eventually(lambda: _config(api, definition)["value"], "Looked at ${card.title}")
    dialog.get_by_label("Write as", exact=True).select_option(label="Yes or no")
    eventually(lambda: _config(api, definition)["write_as"], "Yes or no")
    expect(dialog.get_by_label("Artifact", exact=True)).to_have_count(0)  # it is this card's
    expect(dialog.get_by_label("How many", exact=True)).to_have_count(0)
    # a label: the name only
    resource.select_option(label="Label")
    expect(dialog.get_by_label("Write as", exact=True)).to_have_count(0)
    expect(dialog.get_by_label("Value", exact=True)).to_be_visible()
    # a card: the list of what it gets, and only what a new card can take
    resource.select_option(label="Card")
    expect(dialog.get_by_label("Value", exact=True)).to_have_count(0)
    dialog.get_by_role("button", name="Add change").click()
    items = page.get_by_role("menu").get_by_role("menuitem").all_inner_texts()
    assert "Set title" in items and "Add label" in items
    assert "Archive" not in items and "Remove label" not in items and "Unpin" not in items
    page.get_by_role("menuitem", name="Set title", exact=True).click()
    expect(dialog.locator(".ge-change")).to_have_count(1)
    eventually(
        lambda: [row["change"] for row in _config(api, definition).get("new_card", [])], ["title"]
    )
    # Remove: a label of this card or of another one (the row of the list is left first: its field saves when it loses the focus)
    resource.focus()
    page.wait_for_timeout(1000)
    operator.select_option(label="Remove")
    expect(resource.locator("option")).to_have_text(["Label"])
    expect(dialog.get_by_label("Artifact", exact=True)).to_be_visible()
    expect(dialog.get_by_label("Value", exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator(".ge-node--artifact")).to_contain_text("Remove · Label")


def test_update_offers_its_resources_and_shows_what_each_needs(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, dialog = _open_new_node(page, base_url, api)
    operator, resource = (
        dialog.get_by_label("Operator", exact=True),
        dialog.get_by_label("Resource", exact=True),
    )
    operator.select_option(label="Update")
    eventually(lambda: _config(api, definition)["operator"], "Update")
    expect(resource.locator("option")).to_have_text(
        ["Body", "Title", "Status", "Lane", "Parent", "Artifact field", "Pin"]
    )
    expect(resource).to_have_value("Body")
    # a text: the value (empty clears the text), and the choice of card
    value = dialog.get_by_label("Value", exact=True)
    expect(value).to_be_visible()
    expect(dialog.get_by_label("Artifact", exact=True)).to_be_visible()
    value.fill("New text of ${card.title}")
    value.press("Tab")
    eventually(lambda: _config(api, definition)["value"], "New text of ${card.title}")
    # a field: its name and the value; a pin: a switch and no value
    resource.select_option(label="Artifact field")
    expect(dialog.get_by_label("Field", exact=True)).to_be_visible()
    expect(dialog.get_by_label("Value", exact=True)).to_be_visible()
    resource.select_option(label="Pin")
    expect(dialog.get_by_label("Pinned", exact=True)).to_be_visible()
    expect(dialog.get_by_label("Value", exact=True)).to_have_count(0)
    expect(dialog.get_by_label("Field", exact=True)).to_have_count(0)
    # another card: the number is asked for
    dialog.get_by_label("Artifact", exact=True).select_option("Another artifact")
    expect(dialog.get_by_label("Card number", exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator(".ge-node--artifact")).to_contain_text("Update · Pin · another card")


def test_archive_and_delete_offer_a_card_and_delete_has_its_own_switch(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, dialog = _open_new_node(page, base_url, api)
    operator, resource = (
        dialog.get_by_label("Operator", exact=True),
        dialog.get_by_label("Resource", exact=True),
    )
    operator.select_option(label="Archive")
    eventually(lambda: _config(api, definition)["operator"], "Archive")
    expect(resource.locator("option")).to_have_text(["Card"])
    expect(resource).to_have_value("Card")
    expect(dialog.get_by_label("Artifact", exact=True)).to_be_visible()
    expect(dialog.get_by_label("Allow deleting")).to_have_count(0)
    # Delete: the switch is off, so the node says so on the canvas until it is turned on
    operator.select_option(label="Delete")
    eventually(lambda: _config(api, definition)["operator"], "Delete")
    expect(resource.locator("option")).to_have_text(["Card"])
    switch = dialog.get_by_label("Allow deleting")
    expect(switch).to_be_visible()
    expect(dialog.get_by_label("Artifact", exact=True)).to_be_visible()
    assert not _config(api, definition).get("allow_deleting")
    switch.click()
    eventually(lambda: _config(api, definition).get("allow_deleting"), True)
    # another card: the number is asked for
    dialog.get_by_label("Artifact", exact=True).select_option("Another artifact")
    expect(dialog.get_by_label("Card number", exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator(".ge-node--artifact")).to_contain_text("Delete · Card · another card")
