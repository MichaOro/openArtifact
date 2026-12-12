"""The inputs of a guard's action, filled where the guard is attached (ADR-177 §5.7), in the pipeline and the action editor (one
implementation, ``EditorGuards``): the attach dialog shows the rows "Inputs of ACTION" once a guard that needs them is chosen and sends
them with Attach; the guard's row in the shield popup has the entry Inputs (a flexible icon list with Detach) with a warning mark while a
required input has no value; the dialog "Guard inputs - NAME" saves each change at once and shows the server's refusal at the rows; the
Mapping Explorer inserts into its field and copies an ``input.`` entry at a stage (§5.6); a guard without an action, or whose action
declares no inputs, shows nothing new; the Guards section of a node window marks a place with a missing value. And the owner's flow end
to end: in an action, the output of a node is mapped onto the input of the guard's action, the run fires the guard, and the flow page
shows the value the action was given."""

from __future__ import annotations

import re
from typing import Any

import httpx
from playwright.sync_api import Locator, Page, expect

from tests.e2e.helpers import echo_pipeline, execution_of, flow_url, run_started
from tests.e2e.test_guards import DASH, _guard, _open, _pipeline, _popup
from tests.helpers import graph_url, kind_of

ATTACHMENTS = "/api/guard-attachments"
EXPLORER = "[data-mapping-explorer]"
#: The inputs the guard's action declares: one required without a default, one required with a default.
INPUTS = [
    {
        "name": "history",
        "type": "text",
        "required": True,
        "description": "The record of the rounds",
    },
    {"name": "rounds", "type": "number", "required": True, "default": "5"},
]
EVERY_PASS = {
    "type": "group",
    "mode": "all",
    "items": [{"type": "condition", "field": "runs", "op": "at_least", "value": 1}],
}


def _judge(
    api: httpx.Client, name: str = "Judge", inputs: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """An action for guards whose Trigger declares ``inputs`` (its Trigger goes straight to On Pass of the Output: it passes)."""
    judge: dict[str, Any] = api.post("/api/actions", json={"name": name, "purpose": "guard"}).json()
    trigger = kind_of(api, judge, "trigger")
    api.patch(
        f"{graph_url(judge)}/nodes/{trigger['id']}",
        json={"config": {"inputs": INPUTS if inputs is None else inputs}},
    ).raise_for_status()
    return judge


def _health(api: httpx.Client, name: str = "Health", **extra: Any) -> dict[str, Any]:
    """A published guard that runs the action Judge (its inputs: history, rounds), with the fallback Abort."""
    return _guard(
        api, name, consequence="run_action", fallback="abort", action_id=_judge(api)["id"], **extra
    )


def _places(api: httpx.Client, guard: dict[str, Any]) -> list[dict[str, Any]]:
    return [a for a in api.get(ATTACHMENTS).json() if a["guard_id"] == guard["id"]]


def _choose(page: Page, text: str) -> Locator:
    """The popup's "Attach guard": the attach dialog with a guard chosen (not attached yet)."""
    _popup(page).get_by_role("button", name="Attach guard").click()
    dialog = page.locator("#guard-attach-modal")
    expect(dialog).to_be_visible()
    dialog.get_by_role("combobox", name="Guard").fill(text)
    dialog.locator(".combobox__option", has_text=text).first.click()
    return dialog


def _stage_plus(page: Page) -> None:
    page.locator("[data-stage-add]").click()
    page.get_by_role("menuitem", name="Guard").click()


def _node_menu(page: Page, name: str) -> None:
    page.locator(f'.ge-node[aria-label$=": {name}"]').click(button="right")
    page.get_by_role("menuitem", name="Guard").click()


def _inputs_dialog(page: Page, shield: Locator, guard: str) -> Locator:
    """The shield's popup, then the Inputs entry of the guard's row: the dialog "Guard inputs - NAME"."""
    shield.click()
    _popup(page).get_by_role("button", name=re.compile(rf"^Inputs of {guard}")).click()
    dialog = page.locator("#guard-inputs-modal")
    expect(dialog).to_be_visible()
    expect(dialog.locator(".modal__title")).to_have_text(f"Guard inputs {DASH} {guard}")
    return dialog


# ── attaching ────────────────────────────────────────────────────────


def test_attaching_at_a_stage_shows_the_inputs_of_the_guards_action_and_sends_what_is_filled(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline = _pipeline(api)
    health = _health(api)
    _open(page, base_url, f"/pipelines/{pipeline['slug']}")
    _stage_plus(page)
    dialog = _choose(page, "Health")
    rows = dialog.locator("[data-attach-inputs]")
    expect(rows).to_be_visible()
    expect(rows).to_contain_text("Inputs of “Judge”")
    expect(rows.locator(".ge-mapping__label")).to_have_text(
        ["history (required)", "rounds (required) · Default: 5"]
    )
    # a required input may stay empty: the dialog says what the guard does then (its fallback)
    expect(dialog.locator("[data-attach-empty]")).to_have_text(
        "A required input without a value fails the guard's action when it fires; then “If its action fails” decides (now: Abort the run)."
    )
    history = rows.get_by_label("history")
    # at a stage: no input and no loop of an action
    expect(history).to_have_attribute("data-reference-scope", "guard")
    history.fill("${card.title}")
    dialog.get_by_role("button", name="Attach", exact=True).click()
    expect(dialog).to_be_hidden()
    [place] = _places(api, health)
    assert (place["scope_type"], place["scope_id"]) == ("stage", pipeline["stage"]["id"])
    assert place["input_values"] == {"history": "${card.title}"}, "only the filled rows"


def test_the_sentence_on_an_empty_required_input_names_the_fallback_of_the_published_version_not_the_drafts(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """ADR-177 §5.8 (P6): a run freezes the published version, so "now:" is its fallback; a draft that changed it does not count yet."""
    pipeline = _pipeline(api)
    health = _health(api)  # published with the fallback Abort
    api.patch(f"/api/guards/{health['id']}", json={"fallback": "continue"}).raise_for_status()
    _open(page, base_url, f"/pipelines/{pipeline['slug']}")
    _stage_plus(page)
    dialog = _choose(page, "Health")
    expect(dialog.locator("[data-attach-empty]")).to_have_text(
        "A required input without a value fails the guard's action when it fires; then “If its action fails” decides (now: Abort the run)."
    )


def test_a_refused_attach_stays_open_with_the_servers_sentence_and_what_was_typed(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline = _pipeline(api)
    health = _health(api)
    _open(page, base_url, f"/pipelines/{pipeline['slug']}")
    _stage_plus(page)
    dialog = _choose(page, "Health")
    history = dialog.locator("[data-attach-inputs]").get_by_label("history")
    history.fill("${input.topic}")  # typed by hand: the server refuses it at a stage (§5.6)
    dialog.get_by_role("button", name="Attach", exact=True).click()
    error = dialog.locator("[data-attach-error]")
    expect(error).to_have_text(
        "The input 'history' cannot read ${input.topic} on a stage: only a guard on a node of an action knows the inputs and the loop of the action that runs"
    )
    expect(dialog).to_be_visible()
    expect(history).to_have_value("${input.topic}")
    assert _places(api, health) == []
    history.fill("${card.title}")
    dialog.get_by_role("button", name="Attach", exact=True).click()
    expect(dialog).to_be_hidden()
    assert [p["input_values"] for p in _places(api, health)] == [{"history": "${card.title}"}]


def test_attaching_at_a_node_of_an_action_takes_the_actions_own_input_and_a_node_by_its_name(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    from tests.e2e.helpers import code_definition

    action = code_definition(api, "Summarise", "print('ok')", node_name="Summarise code")
    trigger = kind_of(api, action, "trigger")
    api.patch(
        f"{graph_url(action)}/nodes/{trigger['id']}",
        json={"config": {"inputs": [{"name": "max_rounds", "type": "number"}]}},
    ).raise_for_status()
    code = kind_of(api, action, "code")
    health = _health(api)
    _open(page, base_url, f"/actions/{action['slug']}")
    _node_menu(page, "Summarise code")
    dialog = _choose(page, "Health")
    rows = dialog.locator("[data-attach-inputs]")
    history, rounds = rows.get_by_label("history"), rows.get_by_label("rounds")
    # on a node: the action's inputs and loop too
    expect(history).to_have_attribute("data-reference-scope", "all")
    history.fill("${node:Summarise code.output}")  # by the name the card shows; stored by its id
    rounds.fill("${input.max_rounds}")
    dialog.get_by_role("button", name="Attach", exact=True).click()
    expect(dialog).to_be_hidden()
    [place] = _places(api, health)
    assert (place["scope_type"], place["scope_id"]) == ("node", code["id"])
    assert place["input_values"] == {
        "history": f"${{node:{code['id']}.output}}",
        "rounds": "${input.max_rounds}",
    }


def test_a_guard_without_an_action_or_whose_action_takes_no_inputs_shows_nothing_new(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline = _pipeline(api)
    plain = _guard(api, "Plain")  # pauses: no action
    bare = _guard(
        api, "Bare", consequence="run_action", action_id=_judge(api, "Quiet", inputs=[])["id"]
    )
    for guard in (plain, bare):
        api.post(
            ATTACHMENTS,
            json={
                "guard_id": guard["id"],
                "graph_id": pipeline["id"],
                "scope_type": "stage",
                "scope_id": pipeline["stage"]["id"],
            },
        ).raise_for_status()
    _health(api)
    _open(page, base_url, f"/pipelines/{pipeline['slug']}")
    shield = page.locator(".ge-stage__header [data-guard-shield]")
    shield.click()
    popup = _popup(page)
    expect(popup.locator(".gd-attached__name")).to_have_text(["Bare", "Plain"])
    expect(popup.locator("[data-guard-inputs]")).to_have_count(0)
    for row in popup.locator(".gd-attached").all():
        # the row's icon list holds only Detach: no Inputs, no gap where it would be
        assert row.locator(".gd-attached__tools > *").evaluate_all(
            "els => els.map((el) => el.dataset.rowTool)"
        ) == ["detach"]
    page.keyboard.press("Escape")
    _stage_plus(page)
    dialog = _choose(page, "Health")
    expect(dialog.locator("[data-attach-inputs]")).to_be_visible()
    dialog.get_by_role("button", name="Cancel").click()
    _stage_plus(page)
    _popup(page).get_by_role("button", name="Attach guard").click()
    attach = page.locator("#guard-attach-modal")
    expect(attach.locator("[data-attach-inputs]")).to_be_hidden()  # nothing chosen yet
    expect(attach.locator("[data-attach-empty]")).to_be_hidden()


# ── the shield popup and the inputs dialog ───────────────────────────


def test_the_shield_popup_marks_a_missing_value_and_the_inputs_dialog_saves_each_change_and_shows_the_refusal(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline = _pipeline(api)
    health = _health(api)
    _open(page, base_url, f"/pipelines/{pipeline['slug']}")
    _stage_plus(page)
    attach = _choose(page, "Health")
    attach.get_by_role("button", name="Attach", exact=True).click()  # nothing filled: allowed
    expect(attach).to_be_hidden()
    [place] = _places(api, health)
    assert place["input_values"] == {}
    page.keyboard.press("Escape")
    shield = page.locator(".ge-stage__header [data-guard-shield]")
    shield.click()
    popup = _popup(page)
    row = popup.locator(".gd-attached", has_text="Health")
    # one flexible icon list: Inputs, then Detach at the right edge
    assert row.locator(".gd-attached__tools > *").evaluate_all(
        "els => els.map((el) => el.dataset.rowTool)"
    ) == ["inputs", "detach"]
    inputs = row.locator("[data-guard-inputs]")
    expect(inputs).to_have_attribute("data-missing", "")
    expect(inputs).to_have_accessible_name("Inputs of Health: no value for history")
    expect(inputs.locator(".gd-mark")).to_be_visible()
    page.keyboard.press("Escape")

    dialog = _inputs_dialog(page, shield, "Health")
    expect(dialog.locator("[data-inputs-intro]")).to_have_text(
        "Runs “Judge” when it fires at the stage “Gap Analysis”. The values are read when it fires."
    )
    expect(dialog.locator("[data-inputs-empty]")).to_contain_text("(now: Abort the run)")
    history = dialog.get_by_label("history")
    expect(history).to_be_focused()
    history.fill("${input.topic}")
    history.press("Tab")  # leaving the field saves it, as a node window does
    expect(dialog.locator(".field__error")).to_have_text(
        "The input 'history' cannot read ${input.topic} on a stage: only a guard on a node of an action knows the inputs and the loop of the action that runs"
    )
    assert _places(api, health)[0]["input_values"] == {}
    history.fill("${card.title}")
    history.press("Tab")
    expect(dialog.locator(".field__error")).to_be_hidden()
    expect(dialog.locator(".field__status")).to_have_text("Saved")
    assert _places(api, health)[0]["input_values"] == {"history": "${card.title}"}
    dialog.get_by_role("button", name="Close", exact=True).click()
    expect(dialog).to_be_hidden()
    # back in the popup, without the mark
    popup = _popup(page)
    inputs = popup.locator(".gd-attached", has_text="Health").locator("[data-guard-inputs]")
    expect(inputs).to_have_accessible_name("Inputs of Health")
    expect(inputs).not_to_have_attribute("data-missing", "")


def test_the_explorer_inserts_into_the_dialogs_field_and_copies_an_input_at_a_stage(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline = _pipeline(api)
    trigger = kind_of(api, pipeline, "trigger")
    api.patch(
        f"{graph_url(pipeline)}/nodes/{trigger['id']}",
        json={"config": {"inputs": [{"name": "topic", "type": "text"}]}},
    ).raise_for_status()
    health = _health(api)
    api.post(
        ATTACHMENTS,
        json={
            "guard_id": health["id"],
            "graph_id": pipeline["id"],
            "scope_type": "stage",
            "scope_id": pipeline["stage"]["id"],
        },
    ).raise_for_status()
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    _open(page, base_url, f"/pipelines/{pipeline['slug']}")
    dialog = _inputs_dialog(page, page.locator(".ge-stage__header [data-guard-shield]"), "Health")
    dialog.locator("[data-explorer-node]").click()
    explorer = page.locator(EXPLORER)
    expect(explorer).to_be_visible()
    # it joins the dialog, so its rows can be reached
    expect(dialog.locator(EXPLORER)).to_have_count(1)
    history = dialog.get_by_label("history")
    history.focus()
    explorer.get_by_role(
        "treeitem", name=re.compile(r"^Inputs of this graph(,|$)"), level=1
    ).click()
    explorer.get_by_role("treeitem", name=re.compile(r"^topic(,|$)")).click()
    expect(explorer).to_contain_text(
        "Copied ${input.topic}: a guard here cannot read the inputs or the loop of an action"
    )
    expect(history).to_have_value("")
    assert page.evaluate("navigator.clipboard.readText()") == "${input.topic}"
    history.focus()
    explorer.get_by_role("treeitem", name=re.compile(r"^Card of this run(,|$)"), level=1).click()
    explorer.get_by_role("treeitem", name=re.compile(r"^title(,|$)")).click()
    expect(history).to_have_value("${card.title}")
    expect(explorer).to_contain_text("Put ${card.title} in the field")
    # what was put in and not saved yet is saved as it closes
    dialog.get_by_role("button", name="Close", exact=True).click()
    expect(dialog).to_be_hidden()
    # the popup is back, and once the value is saved its mark is gone
    inputs = _popup(page).locator("[data-guard-inputs]")
    expect(inputs).to_have_accessible_name("Inputs of Health")
    assert _places(api, health)[0]["input_values"] == {"history": "${card.title}"}


def test_the_guards_section_of_a_node_window_marks_a_place_without_a_required_value(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    from tests.e2e.helpers import code_definition

    action = code_definition(api, "Summarise", "print('ok')", node_name="Summarise code")
    code = kind_of(api, action, "code")
    for guard in (_health(api), _guard(api, "Plain")):
        api.post(
            ATTACHMENTS,
            json={
                "guard_id": guard["id"],
                "graph_id": action["id"],
                "scope_type": "node",
                "scope_id": code["id"],
            },
        ).raise_for_status()
    _open(page, base_url, f"/actions/{action['slug']}")
    card = page.locator('.ge-node[aria-label$=": Summarise code"]')
    card.focus()
    card.press("Enter")
    section = page.locator("[data-guard-section]")
    expect(section).to_be_visible()
    items = section.locator(".gd-names li")
    expect(items).to_have_count(2)
    mark = items.filter(has_text="Health").locator("[data-missing]")
    expect(mark).to_have_accessible_name(
        "A required input of its action has no value here: history"
    )
    expect(items.filter(has_text="Plain").locator("[data-missing]")).to_have_count(0)


# ── the owner's flow, end to end ─────────────────────────────────────


def test_in_an_action_a_nodes_output_is_mapped_onto_the_guards_input_and_the_flow_shows_what_its_action_was_given(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """A guard on the Code node of an action fires when the node passes; its action's input ``history`` is mapped (in the attach dialog,
    with the explorer) from the node's output. The run fires it and the flow page shows the value the action was given."""
    pipeline = echo_pipeline(api, "hello from echo")
    definition = api.get(graph_url(pipeline)).json()["nodes"]
    echo_id = next(n["definition_id"] for n in definition if n["kind"] == "action")
    echo = next(a for a in api.get("/api/actions").json() if a["id"] == echo_id)
    judge = _judge(api, inputs=[{"name": "history", "type": "text", "required": True}])
    health = _guard(
        api,
        "Health",
        trigger={"type": "event", "events": ["pass"]},
        when=EVERY_PASS,
        consequence="run_action",
        fallback="pause",
        action_id=judge["id"],
    )
    _open(page, base_url, f"/actions/{echo['slug']}")
    _node_menu(page, "echo")
    dialog = _choose(page, "Health")
    history = dialog.locator("[data-attach-inputs]").get_by_label("history")
    expect(history).to_be_visible()
    # the explorer, opened from the dialog's own symbol, puts the node's output into the dialog's field
    dialog.locator("[data-explorer-node]").click()
    explorer = page.locator(EXPLORER)
    expect(explorer).to_be_visible()
    expect(dialog.locator(EXPLORER)).to_have_count(1)
    # opened for a place on a node, it opens at that node: its values are listed already
    expect(
        explorer.get_by_role("treeitem", name=re.compile(r"^echo(,|$)"), level=1)
    ).to_have_attribute("aria-expanded", "true")
    history.focus()
    explorer.get_by_role("treeitem", name=re.compile(r"^output(,|$)")).click()
    expect(history).to_have_value("${node:echo.output}")
    dialog.get_by_role("button", name="Attach", exact=True).click()
    expect(dialog).to_be_hidden()
    [place] = _places(api, health)
    code = kind_of(api, echo, "code")
    assert place["input_values"] == {"history": f"${{node:{code['id']}.output}}"}

    task: dict[str, Any] = api.post("/api/tasks", json={"title": "Item"}).json()
    run_started(api, task, pipeline)
    page.goto(flow_url(base_url, task, execution_of(api, task)))
    line = page.locator("[data-head-guards] .ef-guards__item")
    expect(line).to_have_count(1)
    expect(line).to_contain_text("Health")
    expect(line).to_contain_text(re.compile(r"Its action was given: history \(\d+ characters\)"))
    line.locator("summary", has_text="Inputs of its action (1)").click()
    preview = line.locator("details.ef-guards__inputs")
    expect(preview.locator("dt")).to_have_text("history")
    expect(preview.locator("dd")).to_contain_text("hello from echo")
