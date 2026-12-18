"""The values a guard's place gives the inputs of its action, in the Mapping tab (ADR-177 P7): a reference in the place of a guard attached
to a node of an action, to a stage or to an action card of a pipeline is drawn as a line from the node it names to the card the guard watches,
with the same drawing, words and interactions as a reference in a setting of that card (``editor/mapping-lines-model.js`` ``heldTextsOf``); its
row in the details names the guard and the input with the shield; Edit opens the dialog "Guard inputs - NAME" of that place on that input,
and a change made there redraws the line; Remove and Undo go through the place's own save (``PUT /api/guard-attachments/{id}/inputs``). A
guard without an action, or whose action declares no inputs, shows nothing new; a required input without a value has no line (the shield's
row marks it); a reference to a node that is gone is marked at the watched card like a broken reference of a setting."""

from __future__ import annotations

import re
from typing import Any

import httpx
from playwright.sync_api import Locator, Page, expect

from tests.e2e.helpers import centre
from tests.e2e.test_guard_inputs import ATTACHMENTS, _health, _judge, _places
from tests.e2e.test_guards import DASH, _guard, _open
from tests.e2e.test_mapping_tab import LINE, _free_point
from tests.e2e.test_pipeline_mapping_create import _action, _flow
from tests.helpers import build_definition, connect, graph_url, kind_of, node

DETAILS = ".ge-mapline-details"
PICKER = "[data-mapping-picker]"
DIALOG = "#guard-inputs-modal"
UNDO = "[data-mapping-undo]"
GONE = "00000000-0000-4000-8000-000000000099"


def _watched_action(api: httpx.Client) -> tuple[dict[str, Any], dict[str, str]]:
    """Trigger -> Code "Collect" -> Code "Check again" -> Output, and a Code "Other" beside them: three nodes that leave a value. Returns the
    action and the ids by name."""
    action = build_definition(api, "Watched", output=None)
    trigger, output = kind_of(api, action, "trigger"), kind_of(api, action, "output")
    made = {
        name: node(
            api, action, "code", name=name, config={"language": "python", "code": "print('ok')"}
        )
        for name in ("Collect", "Check again", "Other")
    }
    connect(api, action, trigger, "out", made["Collect"], "in")
    connect(api, action, made["Collect"], "pass", made["Check again"], "in")
    connect(api, action, made["Check again"], "pass", output, "pass")
    for name, (x, y) in {
        "Collect": (300, 60),
        "Check again": (640, 60),
        "Other": (300, 320),
    }.items():
        api.patch(
            f"{graph_url(action)}/nodes/{made[name]['id']}", json={"x": x, "y": y}
        ).raise_for_status()
    api.patch(
        f"{graph_url(action)}/nodes/{trigger['id']}", json={"x": 40, "y": 60}
    ).raise_for_status()
    api.patch(
        f"{graph_url(action)}/nodes/{output['id']}", json={"x": 980, "y": 60}
    ).raise_for_status()
    return action, {name: made[name]["id"] for name in made}


def _place(
    api: httpx.Client,
    guard: dict[str, Any],
    graph: dict[str, Any],
    scope: str,
    scope_id: str,
    values: dict[str, str] | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "guard_id": guard["id"],
        "graph_id": graph["id"],
        "scope_type": scope,
        "scope_id": scope_id,
    }
    if values:
        body["input_values"] = values
    response = api.post(ATTACHMENTS, json=body)
    response.raise_for_status()
    place: dict[str, Any] = response.json()
    return place


def _mapping(page: Page) -> None:
    page.get_by_role("tab", name="Mapping").click()
    expect(page.get_by_role("tab", name="Mapping")).to_have_attribute("aria-selected", "true")


def _line(page: Page, source: str, target: str) -> Locator:
    return page.locator(f'{LINE}[data-mapping-from="{source}"][data-mapping-to="{target}"]')


def _select(page: Page, line: Locator) -> Locator:
    """A click on a free stretch of the line: its details."""
    point = _free_point(page, line)
    page.mouse.click(point["x"], point["y"])
    details = page.locator(DETAILS)
    expect(details).to_be_visible()
    return details


def test_in_an_action_a_guards_mapped_input_is_a_line_to_the_node_it_watches_and_its_edit_opens_the_dialog_on_that_input(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action, ids = _watched_action(api)
    health = _health(api)
    _place(
        api,
        health,
        action,
        "node",
        ids["Check again"],
        {"rounds": f"${{node:{ids['Collect']}.output}}"},
    )
    page.set_viewport_size({"width": 1400, "height": 900})
    _open(page, base_url, f"/actions/{action['slug']}")
    _mapping(page)
    line = _line(page, ids["Collect"], ids["Check again"])
    expect(line).to_have_count(1)
    expect(page.locator(LINE)).to_have_count(1)
    expect(line).to_have_attribute("data-mapping-label", "output")
    expect(line.locator("title")).to_contain_text("→ guard “Health”, input rounds")
    # the card the guard watches is mapped: it is not greyed, the one that is on no line is
    expect(page.locator('.ge-node[aria-label$=": Check again"]')).not_to_have_class(
        re.compile(r"\bis-unmapped\b")
    )
    expect(page.locator('.ge-node[aria-label$=": Other"]')).to_have_class(
        re.compile(r"\bis-unmapped\b")
    )
    details = _select(page, line)
    row = details.locator("li")
    expect(row).to_have_count(1)
    expect(row.locator(".ge-mapline-details__ref")).to_have_text("${node:Collect.output}")
    where = row.locator(".ge-mapline-details__where")
    expect(where).to_have_text("in Check again, guard “Health”, input rounds")
    expect(where.locator("svg")).to_have_count(
        1
    )  # the shield: a guard's place, not a setting of the card
    edit = row.get_by_role(
        "button",
        name=re.compile(
            r"^Edit \$\{node:Collect\.output\} in Check again, guard “Health”, input rounds"
        ),
    )
    edit.click()
    dialog = page.locator(DIALOG)
    expect(dialog).to_be_visible()
    expect(dialog.locator(".modal__title")).to_have_text(f"Guard inputs {DASH} Health")
    field = dialog.get_by_label("rounds")
    expect(field).to_be_focused()  # on the input the reference stands in, not the first one
    expect(field).to_have_value("${node:Collect.output}")
    # a change made in the dialog is saved at once and the line follows it
    field.fill("${node:Other.output}")
    field.press("Tab")
    expect(_line(page, ids["Other"], ids["Check again"])).to_have_count(1)
    expect(_line(page, ids["Collect"], ids["Check again"])).to_have_count(0)
    [place] = _places(api, health)
    assert place["input_values"] == {"rounds": f"${{node:{ids['Other']}.output}}"}
    dialog.get_by_role("button", name="Close", exact=True).click()
    expect(dialog).to_be_hidden()
    expect(page.locator(LINE)).to_have_count(1)


def test_in_a_pipeline_a_guard_on_an_action_card_and_on_a_stage_draws_its_line_and_remove_and_undo_go_through_the_place(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    compile_, ship = _action(api, "Compile", outputs=["summary"]), _action(api, "Ship")
    pipeline, ids = _flow(api, compile_, ship)
    second_stage = pipeline["stages"][1][0]["id"]
    health = _health(api)
    history = f"${{node:{ids['Compile']}.data.summary}}"
    on_card = _place(api, health, pipeline, "action", ids["Ship"], {"history": history})
    _place(api, health, pipeline, "stage", second_stage, {"history": history})
    page.set_viewport_size({"width": 1500, "height": 900})
    _open(page, base_url, f"/pipelines/{pipeline['slug']}")
    _mapping(page)
    to_card, to_stage = (
        _line(page, ids["Compile"], ids["Ship"]),
        _line(page, ids["Compile"], second_stage),
    )
    expect(to_card).to_have_count(1)
    expect(to_stage).to_have_count(1)
    expect(to_card).to_have_attribute("data-mapping-label", "summary")
    expect(to_card).not_to_have_class(
        re.compile(r"\bis-unfit\b")
    )  # an output the action declares: a line like any other
    details = _select(page, to_card)
    expect(details.locator(".ge-mapline-details__where")).to_have_text(
        ["in Ship, guard “Health”, input history"]
    )
    details.get_by_role(
        "button", name=re.compile(r"^Remove .* from Ship, guard “Health”, input history$")
    ).click()
    expect(to_card).to_have_count(0)
    expect(to_stage).to_have_count(1)  # the place on the stage is another one
    assert next(p for p in _places(api, health) if p["id"] == on_card["id"])["input_values"] == {}
    expect(page.locator("[data-alert]")).to_contain_text(
        "Removed ${node:Compile.data.summary} from Ship, guard “Health”, input history."
    )
    page.locator(UNDO).click()
    expect(to_card).to_have_count(1)
    assert next(p for p in _places(api, health) if p["id"] == on_card["id"])["input_values"] == {
        "history": history
    }


def test_nothing_appears_for_a_guard_without_inputs_a_required_input_without_a_value_has_no_line_and_a_gone_node_is_marked_at_the_watched_card(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action, ids = _watched_action(api)
    plain = _guard(api, "Plain")  # pauses: no action
    bare = _guard(
        api, "Bare", consequence="run_action", action_id=_judge(api, "Quiet", inputs=[])["id"]
    )
    for guard in (plain, bare):
        _place(api, guard, action, "node", ids["Collect"])
    _place(
        api, _health(api), action, "node", ids["Check again"]
    )  # its required input history has no value
    page.set_viewport_size({"width": 1400, "height": 900})
    _open(page, base_url, f"/actions/{action['slug']}")
    _mapping(page)
    # wait for the guards and the contracts of their actions: the shield of the watched card is drawn once they are loaded
    expect(
        page.locator('.ge-node[aria-label$=": Check again"] [data-guard-shield]')
    ).to_be_visible()
    expect(page.locator('.ge-node[aria-label$=": Collect"]')).to_have_class(
        re.compile(r"\bis-unmapped\b")
    )
    expect(page.locator(LINE)).to_have_count(0)
    expect(page.locator(".ge-broken")).to_have_count(0)
    # a value that names a node the action does not have: no line (it has no source), the badge of the card the guard watches
    other = _health(api, "Watchful")
    _place(api, other, action, "node", ids["Collect"], {"history": f"${{node:{GONE}.output}}"})
    _open(page, base_url, f"/actions/{action['slug']}")
    _mapping(page)
    badge = page.locator('.ge-node[aria-label$=": Collect"] .ge-broken')
    expect(badge).to_have_text("1")
    expect(page.locator(LINE)).to_have_count(0)
    badge.click()
    details = page.locator(DETAILS)
    expect(details.locator(".ge-mapline-details__where")).to_have_text(
        ["in Collect, guard “Watchful”, input history"]
    )
    details.get_by_role(
        "button", name=re.compile(r"^Edit .* in Collect, guard “Watchful”, input history")
    ).click()
    dialog = page.locator(DIALOG)
    expect(dialog.locator(".modal__title")).to_have_text(f"Guard inputs {DASH} Watchful")
    expect(dialog.get_by_label("history")).to_be_focused()


def test_the_rows_of_a_guards_place_speak_german(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action, ids = _watched_action(api)
    _place(
        api,
        _health(api),
        action,
        "node",
        ids["Check again"],
        {"history": f"${{node:{ids['Collect']}.output}}"},
    )
    page.context.add_cookies([{"name": "oa_lang", "value": "de", "url": base_url}])
    page.set_viewport_size({"width": 1400, "height": 900})
    _open(page, base_url, f"/actions/{action['slug']}")
    page.get_by_role("tab", name="Mapping").click()
    details = _select(page, _line(page, ids["Collect"], ids["Check again"]))
    expect(details.locator(".ge-mapline-details__where")).to_have_text(
        ["in Check again, Wächter „Health“, Eingabe history"]
    )


# ── a new mapping into a guard's input, with the picker (ADR-177 P7) ──


def _card(page: Page, name: str) -> Locator:
    return page.locator(f'.ge-node[aria-label$=": {name}"]')


def _drag_to(page: Page, source: str, x: float, y: float) -> Locator:
    """Press the anchor of the card ``source``, move to ``x``, ``y`` and let go: the picker."""
    ax, ay = centre(_card(page, source).locator(".ge-anchor"))
    page.mouse.move(ax, ay)
    page.mouse.down()
    page.mouse.move(x, y, steps=8)
    page.mouse.up()
    picker = page.locator(PICKER)
    expect(picker).to_be_visible()
    return picker


def _option(picker: Locator, label: str) -> Locator:
    return picker.locator(f'[role="option"][aria-label^="{label}"]')


def test_in_an_action_a_value_is_mapped_into_a_guards_input_with_the_picker_and_undo_takes_it_back(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action, ids = _watched_action(api)
    health = _health(api)
    # the other input holds a fixed value, which makes no line (an ${input.NAME} is a line from the Trigger, ADR-160 addendum 1)
    _place(api, health, action, "node", ids["Check again"], {"rounds": "5"})
    page.set_viewport_size({"width": 1400, "height": 900})
    _open(page, base_url, f"/actions/{action['slug']}")
    _mapping(page)
    expect(page.locator(LINE)).to_have_count(0)
    picker = _drag_to(page, "Collect", *centre(_card(page, "Check again")))
    # the inputs of the guard's action are places of the card it watches, grouped by the guard with the shield
    history, rounds = _option(picker, "input history"), _option(picker, "input rounds")
    expect(history).to_contain_text("Guard “Health”")
    expect(history.locator(".mp__group svg")).to_have_count(1)
    expect(history).to_contain_text("empty")
    expect(rounds).to_contain_text("has text")
    picker.locator('[role="treeitem"][aria-label^="output,"]').click()
    history.click()
    picker.get_by_role("button", name="Map", exact=True).click()
    expect(picker).to_be_hidden()
    line = _line(page, ids["Collect"], ids["Check again"])
    expect(line).to_have_count(1)
    [place] = _places(api, health)
    assert place["input_values"] == {
        "history": f"${{node:{ids['Collect']}.output}}",
        "rounds": "5",
    }, "the other input is kept"
    # the dialog of the place shows the value
    details = _select(page, line)
    details.get_by_role("button", name=re.compile(r"^Edit ")).click()
    dialog = page.locator(DIALOG)
    expect(dialog.get_by_label("history")).to_have_value("${node:Collect.output}")
    dialog.get_by_role("button", name="Close", exact=True).click()
    expect(dialog).to_be_hidden()
    page.locator(UNDO).click()
    expect(line).to_have_count(0)
    assert _places(api, health)[0]["input_values"] == {"rounds": "5"}


def test_in_a_pipeline_a_value_dropped_on_a_stage_goes_into_its_guards_input_and_undo_takes_it_back(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    compile_, ship = _action(api, "Compile", outputs=["summary"]), _action(api, "Ship")
    pipeline, ids = _flow(api, compile_, ship)
    second_stage = pipeline["stages"][1][0]["id"]
    health = _health(api)
    _place(api, health, pipeline, "stage", second_stage)
    page.set_viewport_size({"width": 1500, "height": 900})
    _open(page, base_url, f"/pipelines/{pipeline['slug']}")
    _mapping(page)
    stage = page.locator(f'.ge-node--stage[data-node-id="{second_stage}"]')
    box = stage.bounding_box()
    assert box is not None
    # the empty lower right of the frame, clear of the action card in it
    picker = _drag_to(page, "Compile", box["x"] + box["width"] - 24, box["y"] + box["height"] - 24)
    history = _option(picker, "input history")
    expect(history).to_contain_text("Guard “Health”")
    picker.get_by_label("Search the values of this node").fill(
        "summary"
    )  # the outputs are below data, which the search opens
    picker.locator('[role="treeitem"][aria-label^="summary,"]').click()
    history.click()
    picker.get_by_role("button", name="Map", exact=True).click()
    expect(picker).to_be_hidden()
    line = _line(page, ids["Compile"], second_stage)
    expect(line).to_have_count(1)
    assert _places(api, health)[0]["input_values"] == {
        "history": f"${{node:{ids['Compile']}.data.summary}}"
    }
    page.locator(UNDO).click()
    expect(line).to_have_count(0)
    assert _places(api, health)[0]["input_values"] == {}
