"""The If and Switch nodes and the suggestions for ${...} references, in the action editor, between the actions of a stage and on the flow page."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from playwright.sync_api import Locator, Page, expect

from tests.e2e.conftest import SECURED_TOKEN
from tests.e2e.helpers import (
    arrange,
    eventually,
    execution_of,
    flow_url,
    menu_kinds,
    pick_node,
    run_started,
)
from tests.e2e.helpers import drag as _drag
from tests.helpers import (
    build_definition,
    build_pipeline,
    connect,
    graph_url,
    if_config,
    kind_of,
    link,
    node,
    switch_config,
    switch_rule,
)
from tests.test_branching import Lined

_PASSED = re.compile(r"\bef-state-pass\b")
SETTER = "import json\nprint(json.dumps({'ok': True, 'vars': {'priority': 'high'}}))"


def _open_action(
    page: Page, base_url: str, api: httpx.Client, name: str = "Triage"
) -> dict[str, Any]:
    definition: dict[str, Any] = api.post("/api/actions", json={"name": name}).json()
    page.goto(f"{base_url}/actions/{definition['slug']}")
    expect(page.locator(".ge-node--output")).to_be_visible()
    return definition


def _add(page: Page, kind: str) -> Locator:
    page.click("[data-add-menu]")
    pick_node(page, kind)
    added = page.locator(f".ge-node--{kind}")
    expect(added).to_have_count(1)
    added.dblclick(position={"x": 30, "y": 5})  # the settings open in an overlay
    return added


def _select(page: Page, kind: str) -> Locator:
    """Open the settings of the (only) node of this kind: a double click, after closing any other dialog."""
    if page.locator("#node-modal").is_visible():
        page.keyboard.press("Escape")
        expect(page.locator("#node-modal")).not_to_be_visible()
    page.locator(f".ge-node--{kind}").dblclick(position={"x": 30, "y": 5})
    return page.locator(".ge-inspector")


def _edges(api: httpx.Client, definition: dict[str, Any]) -> list[tuple[str, str]]:
    edges = api.get(graph_url(definition)).json()["edges"]
    return sorted((e["source_port"], e["target_port"]) for e in edges)


def test_the_menu_offers_if_and_switch_after_http(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _open_action(page, base_url, api)
    page.click("[data-add-menu]")
    assert menu_kinds(page) == {
        "AI": ["Agent"],
        "Agent tools": [
            "HTTP Request",  # ADR-117
            "Execute Command Tool",
            "Postgres Tool",
            "Keenable Search",  # SQLite is switched off on this instance (ADR-075)
            "Hand Over Tool",  # ADR-080
        ],
        "Agent MCP": ["MCP Client", "GitHub MCP", "OpenArtifact MCP", "Tavily Search"],  # ADR-079
        "Apps and data": ["GitHub", "Postgres"],
        "Core": ["Execute Command", "HTTP request", "Code"],  # Code: ADR-118
        "Data": [
            "Edit Fields",
            "Artifact",
            "Build Context",  # ADR-078
            "Split List",  # card #237, ADR-120
            "Join List",
            "Workbench",  # card #241, ADR-123
        ],
        "Flow": [
            "If",
            "Switch",
            "Timer",
            "For Each",
            "Repeat",
            "Wait for children",
        ],  # cards #238, #239, #653 (ADR-121, ADR-122, ADR-182)
    }


def _edit_row(dialog: Locator, index: int, left: str, operator: str, right: str = "") -> None:
    """Write one row of the Conditions dialog: the value, the operator of its (string) type and the value to compare with."""
    row = dialog.locator(".rb-row--expression").nth(index)
    row.get_by_label("Value", exact=True).fill(left)
    row.get_by_label("Operator", exact=True).select_option(label=operator)
    if row.get_by_label(
        "Compare with", exact=True
    ).count():  # an operator such as "is empty" has none
        row.get_by_label("Compare with", exact=True).fill(right)


def test_an_if_node_is_configured_and_its_outputs_connect(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition = _open_action(page, base_url, api)
    branch = _add(page, "if")
    expect(branch.locator(".ge-node__kind")).to_have_text("no condition yet")
    # card #456: the double click of _add opened the window of the If directly, there is no inspector in between
    dialog = page.locator("#node-window")
    expect(dialog).to_be_visible()
    expect(page.locator("#node-modal")).not_to_be_visible()
    expect(dialog.locator("details.ge-group")).to_have_count(
        0
    )  # no rows of settings: one setting holds the tree, and the first register edits it
    expect(dialog.locator("textarea")).to_have_count(0)

    def opener() -> None:
        branch.dblclick(position={"x": 30, "y": 5})
        expect(dialog).to_be_visible()

    _edit_row(dialog, 0, "${var.priority}", "not equals", "high")
    dialog.get_by_role("button", name="Done").click()
    expect(dialog).not_to_be_visible()
    expect(branch.locator(".ge-node__kind")).to_have_text("${var.priority} not equals high")
    opener()
    dialog.get_by_role("button", name="Add condition").click()
    _edit_row(dialog, 1, "${var.score}", "is empty")
    dialog.get_by_role("button", name="Done").click()
    expect(branch.locator(".ge-node__kind")).to_have_text("${var.priority} not equals high (+1)")
    opener()
    _edit_row(dialog, 1, "x", "equals", "${secret:API_KEY}")
    dialog.get_by_role("button", name="Done").click()
    expect(dialog.get_by_role("alert")).to_contain_text(
        "secret"
    )  # a branch could reveal it: refused, and the dialog stays
    expect(dialog).to_be_visible()
    _edit_row(dialog, 0, "a", "starts with", "b")
    _edit_row(dialog, 1, "c", "equals")
    dialog.get_by_role("button", name="Done").click()
    expect(branch.locator(".ge-node__kind")).to_have_text("a starts with b (+1)")
    expect(
        dialog
    ).not_to_be_visible()  # Done closed the window: there is no inspector under it to close as well

    page.locator(".ge-node--output .ge-node__name").dblclick()
    page.locator(".ge-switch").click()  # On Fail of the output
    page.keyboard.press("Escape")
    page.click("[data-zoom-fit]")
    output = page.locator(".ge-node--output")
    for port, label in (("pass", "Pass"), ("not_pass", "Not pass")):
        expect(branch.locator(f".ge-port--{port}")).to_have_attribute("data-label", label)
    expect(
        branch.locator(".ge-port--fail")
    ).to_be_hidden()  # the error output is there only when it is switched on
    expect(branch.locator(".ge-port--yes, .ge-port--no, .ge-port--else")).to_have_count(0)
    _drag(page, branch.locator(".ge-port--pass"), output.locator(".ge-port--pass"))
    eventually(lambda: _edges(api, definition), [("out", "pass"), ("pass", "pass")])
    expect(page.locator(".ge-edge--pass")).to_have_count(
        1
    )  # the line of the Pass port (the trigger's line is an out line)
    branch_id = next(
        n["id"] for n in api.get(graph_url(definition)).json()["nodes"] if n["kind"] == "if"
    )
    api.patch(
        f"{graph_url(definition)}/nodes/{branch_id}",
        json={"config": {"on_failure": "error_output"}},
    ).raise_for_status()
    page.reload()
    page.click("[data-zoom-fit]")
    branch, output = page.locator(".ge-node--if"), page.locator(".ge-node--output")
    expect(branch.locator(".ge-port--fail")).to_have_attribute("data-label", "On Fail")
    _drag(page, branch.locator(".ge-port--fail"), output.locator(".ge-port--fail"))
    eventually(
        lambda: _edges(api, definition), [("fail", "fail"), ("out", "pass"), ("pass", "pass")]
    )
    expect(page.locator(".ge-edge--fail")).to_have_count(1)
    expect(page.locator(".ge-edge--fail .ge-edge__line")).to_have_css(
        "stroke-dasharray", "6px, 4px"
    )


def test_a_switch_shows_its_rules_as_port_labels_and_only_the_outputs_it_has(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition = build_definition(api, "Routing", output=None)
    node(
        api,
        definition,
        "switch",
        name="Route",
        config=switch_config(
            switch_rule("silver", "${var.tier}", right="silver"),
            switch_rule("gold", "${var.tier}", right="gold"),
            switch_rule("", "${var.tier}", right="bronze"),
            fallback="else",
        ),
        x=300,
        y=200,
    )
    page.goto(f"{base_url}/actions/{definition['slug']}")
    switch = page.locator(".ge-node--switch")
    expect(switch.locator(".ge-node__kind")).to_have_text("3 rules \u00b7 Else")
    expect(switch.locator(".ge-port:not([hidden])[data-direction=output]")).to_have_count(4)
    expect(switch.locator(".ge-port--case_1")).to_have_attribute("data-label", "silver")
    expect(switch.locator(".ge-port--case_2")).to_have_attribute("data-label", "gold")
    expect(switch.locator(".ge-port--case_3")).to_have_attribute("data-label", "Case 3")
    expect(switch.locator(".ge-port--case_4")).to_be_hidden()
    expect(switch.locator(".ge-port--else")).to_have_attribute("data-label", "Else")
    page.click("[data-zoom-fit]")
    _drag(page, switch.locator(".ge-port--case_2"), page.locator(".ge-node--output .ge-port--pass"))
    eventually(lambda: _edges(api, definition), [("case_2", "pass")])


def test_the_flow_page_shows_the_branch_that_was_taken(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline = build_pipeline(api, stages=1, name="Triage flow")
    definition = build_definition(api, "Triage", output=None, fail_enabled=True)
    trigger, output = kind_of(api, definition, "trigger"), kind_of(api, definition, "output")
    setter = node(
        api, definition, "code", name="Classify", config={"language": "python", "code": SETTER}
    )
    decide = node(
        api,
        definition,
        "if",
        name="Decide",
        config=if_config("${var.priority}", "equals", "high"),
    )
    urgent = node(api, definition, "code", name="Escalate", config={"code": "echo escalated"})
    connect(api, definition, trigger, "out", setter, "in")
    connect(api, definition, setter, "pass", decide, "in")
    connect(api, definition, decide, "pass", urgent, "in")
    connect(api, definition, decide, "not_pass", output, "pass")
    connect(api, definition, decide, "fail", output, "fail")
    connect(api, definition, urgent, "pass", output, "pass")
    link(api, pipeline, pipeline["stages"][0][1], definition)
    task: dict[str, Any] = api.post("/api/tasks", json={"title": "Item"}).json()
    run_started(api, task, pipeline)
    page.goto(flow_url(base_url, task, execution_of(api, task)))
    page.locator(".ge-node[aria-label^='Action: Triage']").dblclick()
    decide_node = page.locator(".ge-node[aria-label^='If: Decide']")
    expect(decide_node).to_have_class(_PASSED)
    expect(page.locator(".ge-node[aria-label^='Execute Command: Escalate']")).to_have_class(_PASSED)
    expect(page.locator(".ge-edge--pass.is-walked")).to_have_count(
        3
    )  # the lines of Classify, Decide (Pass) and Escalate; the trigger's is an out line
    expect(page.locator(".ge-edge--not_pass.is-walked, .ge-edge--fail.is-walked")).to_have_count(0)
    expect(decide_node.locator(".ge-port--pass")).to_have_attribute("data-label", "Pass")
    page.locator(".ef-path__item", has_text="Decide").locator(".ef-path__main").click()
    expect(page.locator("[data-panel-detail]")).to_contain_text("Port: Pass")


@pytest.mark.slow(reason="builds a pipeline, draws three lines and runs it in a dry run")
def test_an_if_between_the_actions_of_a_stage_is_made_connected_and_taken_in_a_dry_run(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline = build_pipeline(api, stages=1, name="Branch in a stage")
    stage, action = pipeline["stages"][0]
    definition = build_definition(api, "Fetch", output="pass")
    link(api, pipeline, action, definition)
    arrange(api, pipeline)
    page.set_viewport_size({"width": 1500, "height": 900})
    page.goto(f"{base_url}/pipelines/{pipeline['slug']}")
    expect(page.locator(".ge-node--stage")).to_be_visible()
    page.click("[data-zoom-fit]")
    # the "+" of the stage offers the If (and the Switch) next to the Action; the main menu does not
    page.locator("[data-stage-add]").click()
    expect(page.get_by_role("menuitem")).to_have_text(["Action", "Guard", "Timer", "If", "Switch"])
    page.get_by_role("menuitem", name="If", exact=True).click()
    branch = page.locator(".ge-node--if")
    expect(branch).to_have_count(1)
    created = next(n for n in api.get(graph_url(pipeline)).json()["nodes"] if n["kind"] == "if")
    assert created["stage_id"] == stage["id"]
    page.keyboard.press("Escape")
    api.patch(
        f"{graph_url(pipeline)}/nodes/{created['id']}",
        json={"name": "Decide", "config": if_config("high", "equals", "high")},
    ).raise_for_status()
    page.reload()
    expect(page.locator(".ge-node--if")).to_be_visible()
    page.click("[data-zoom-fit]")
    branch = page.locator(".ge-node--if")
    stage_box = page.locator(f'.ge-node--stage[data-node-id="{stage["id"]}"]')
    stage_box.hover()  # a stage shows all its points only while it is hovered
    _drag(
        page,
        page.locator(f'[data-node-id="{action["id"]}"] .ge-port--pass'),
        branch.locator(".ge-port--in"),
    )
    stage_box.hover()
    _drag(page, branch.locator(".ge-port--pass"), stage_box.locator(".ge-port--end").first)
    stage_box.hover()
    _drag(page, branch.locator(".ge-port--not_pass"), stage_box.locator(".ge-port--end").first)

    def wires() -> list[tuple[str, str, str]]:
        names = {n["id"]: n["kind"] for n in api.get(graph_url(pipeline)).json()["nodes"]}
        return sorted(
            (names[e["source_id"]], e["source_port"], names[e["target_id"]])
            for e in api.get(graph_url(pipeline)).json()["edges"]
            if names[e["source_id"]] != "trigger" and names[e["target_id"]] != "complete"
        )

    eventually(
        wires,
        [
            ("action", "pass", "if"),
            ("if", "not_pass", "stage"),
            ("if", "pass", "stage"),
            ("stage", "start", "action"),
        ],
    )
    # a dry run takes the Pass branch: the flow page marks the If as passed and the chain went on to the end of the stage
    page.locator(".ge-node--trigger").dblclick(position={"x": 20, "y": 5})
    dialog = page.locator("#node-modal")
    dialog.get_by_role("tab", name="Dry run").click()
    panel = dialog.locator("[data-dry-run]")
    panel.get_by_role("button", name="Start dry run").click()
    row = panel.locator(".ge-dry__runs .history-row")
    expect(row.locator(".history-chip")).to_have_text("Done")
    row.locator(".history-row__open").click()
    expect(page.locator("[data-head-dry]")).to_be_visible()
    decide = page.locator(".ge-node[aria-label^='If: Decide']")
    expect(decide).to_have_class(_PASSED)
    expect(decide.locator(".ge-port--pass")).to_have_attribute("data-label", "Pass")
    expect(page.locator(".ge-edge--pass.is-walked")).not_to_have_count(0)
    expect(page.locator(".ge-edge--not_pass.is-walked")).to_have_count(0)


@pytest.mark.slow(
    reason="builds a pipeline with a Switch between two stages and runs it in a dry run"
)
def test_a_switch_between_two_stages_is_offered_and_a_dry_run_takes_one_branch(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    lined = Lined(api, "silver")
    lined.add_branch(
        "switch",
        switch_config(
            switch_rule("Gold", lined.reference(), "equals", "gold"),
            switch_rule("Silver", lined.reference(), "equals", "silver"),
            fallback="none",
        ),
    )
    gold, silver = lined.lead("case_1", "Gold"), lined.lead("case_2", "Silver")
    for item, x, y in (
        (kind_of(api, lined.pipeline, "trigger"), 40, 110),
        (lined.first_stage, 200, 40),
        (lined.branch, 700, 110),
        (gold, 950, 40),
        (silver, 950, 330),
        (lined.complete, 1500, 110),
    ):
        api.patch(f"{graph_url(lined.pipeline)}/nodes/{item['id']}", json={"x": x, "y": y})
    page.set_viewport_size({"width": 1700, "height": 900})
    page.goto(f"{base_url}/pipelines/{lined.pipeline['slug']}")
    expect(page.locator(".ge-node--switch")).to_be_visible()
    # the main menu offers the If and the Switch for the line between the stages
    page.click("[data-add-menu]")
    flow = [names for group, names in menu_kinds(page).items() if "If" in names]
    assert flow and "Switch" in flow[0], flow
    page.keyboard.press("Escape")
    # a dry run takes the second rule: the flow page marks the Switch as passed, the silver stage as walked and the gold one as not run
    page.locator(".ge-node--trigger").dblclick(position={"x": 20, "y": 5})
    dialog = page.locator("#node-modal")
    dialog.get_by_role("tab", name="Dry run").click()
    panel = dialog.locator("[data-dry-run]")
    panel.get_by_role("button", name="Start dry run").click()
    row = panel.locator(".ge-dry__runs .history-row")
    expect(row.locator(".history-chip")).to_have_text("Done")
    row.locator(".history-row__open").click()
    expect(page.locator("[data-head-dry]")).to_be_visible()
    expect(page.locator(".ge-node[aria-label^='Switch: Decide']")).to_have_class(_PASSED)
    expect(page.locator(f".ge-node--stage[data-node-id='{silver['id']}']")).not_to_have_class(
        re.compile(r"ef-state-not-run")
    )
    expect(page.locator(f".ge-node--stage[data-node-id='{gold['id']}']")).to_have_class(
        re.compile(r"ef-state-not-run")
    )
    expect(page.locator(".ge-edge--case_2.is-walked")).to_have_count(1)
    expect(page.locator(".ge-edge--case_1.is-walked")).to_have_count(0)
    # the stage rows of the run say it too: the stage that was not taken is skipped
    run = next(r for r in api.get("/api/runs").json() if r["pipeline_id"] == lined.pipeline["id"])
    assert {s["name"]: s["status"] for s in run["stages"]} == {
        "Stage 1": "passed",
        "Stage Gold": "skipped",
        "Stage Silver": "passed",
    }


@pytest.mark.slow(
    reason="builds a pipeline, makes a Timer from the + of a stage and one from the main menu, and runs it in a dry run"
)
def test_a_timer_between_two_actions_and_between_two_stages_is_offered_and_a_dry_run_passes_both(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline = build_pipeline(api, stages=2, name="Timers")
    (first, action), (second, _) = pipeline["stages"]
    after = node(api, pipeline, "action", stage_id=first["id"], x=420, y=48, name="After")
    arrange(api, pipeline)
    base = graph_url(pipeline)
    api.patch(f"{base}/nodes/{first['id']}", json={"width": 760, "height": 220}).raise_for_status()
    api.patch(f"{base}/nodes/{second['id']}", json={"x": 1100, "y": 40}).raise_for_status()
    page.set_viewport_size({"width": 1700, "height": 900})
    page.goto(f"{base_url}/pipelines/{pipeline['slug']}")
    expect(page.locator(".ge-node--stage")).to_have_count(2)
    page.click("[data-zoom-fit]")
    # the "+" of a stage offers the Timer next to the If and the Switch; the main menu offers it for the line between the stages
    page.locator("[data-stage-add]").first.click()
    entries = page.get_by_role("menuitem")
    expect(entries).to_have_text(["Action", "Guard", "Timer", "If", "Switch"])
    entries.filter(has_text="Timer").click()
    expect(page.locator(".ge-node--timer")).to_have_count(1)
    inside = next(n for n in api.get(base).json()["nodes"] if n["kind"] == "timer")
    assert inside["stage_id"] == first["id"]
    page.keyboard.press("Escape")
    page.click("[data-add-menu]")
    flow = [names for names in menu_kinds(page).values() if "If" in names]
    assert flow and "Timer" in flow[0], flow
    page.keyboard.press("Escape")
    page.click("[data-add-menu]")
    pick_node(page, "timer")
    expect(page.locator(".ge-node--timer")).to_have_count(2)
    on_line = next(
        n for n in api.get(base).json()["nodes"] if n["kind"] == "timer" and n["id"] != inside["id"]
    )
    assert on_line["stage_id"] is None
    page.keyboard.press("Escape")
    for item, change in (
        (inside, {"name": "Pause", "seconds": 3600, "x": 220, "y": 48}),
        (on_line, {"name": "Rest", "seconds": 7200, "x": 900, "y": 110}),
    ):
        api.patch(f"{base}/nodes/{item['id']}", json=change).raise_for_status()
    page.reload()
    expect(page.locator(".ge-node--timer")).to_have_count(2)
    page.click("[data-zoom-fit]")
    # one line is drawn by hand: the On Pass of the first action to the Timer of the stage
    stage_box = page.locator(f'.ge-node--stage[data-node-id="{first["id"]}"]')
    stage_box.hover()
    _drag(
        page,
        page.locator(f'[data-node-id="{action["id"]}"] .ge-port--pass'),
        page.locator(f'[data-node-id="{inside["id"]}"] .ge-port--in'),
    )
    eventually(
        lambda: any(
            e["source_id"] == action["id"] and e["target_id"] == inside["id"]
            for e in api.get(base).json()["edges"]
        ),
        True,
    )
    for source, port, target, target_port in (
        (inside, "out", after, "in"),
        (after, "pass", first, "end"),
        (first, "end", on_line, "in"),
        (on_line, "out", second, "start"),
    ):
        connect(api, pipeline, source, port, target, target_port)
    # a line that leaves the Timer of a stage for a node outside it is refused by the server, as for an If
    refused = api.post(
        f"{base}/edges",
        json={
            "source_id": inside["id"],
            "source_port": "out",
            "target_id": second["id"],
            "target_port": "start",
        },
    )
    assert refused.status_code == 422 and "that stage or to its end" in refused.text
    page.reload()
    expect(page.locator(".ge-node--timer")).to_have_count(2)
    # a dry run does not wait: both Timers are passed on the flow page and their steps say how long they would have waited
    page.locator(".ge-node--trigger").dblclick(position={"x": 20, "y": 5})
    dialog = page.locator("#node-modal")
    dialog.get_by_role("tab", name="Dry run").click()
    panel = dialog.locator("[data-dry-run]")
    panel.get_by_role("button", name="Start dry run").click()
    row = panel.locator(".ge-dry__runs .history-row")
    expect(row.locator(".history-chip")).to_have_text("Done")
    row.locator(".history-row__open").click()
    expect(page.locator("[data-head-dry]")).to_be_visible()
    expect(page.locator(".ge-node[aria-label^='Timer: Pause']")).to_have_class(_PASSED)
    expect(page.locator(".ge-node[aria-label^='Timer: Rest']")).to_have_class(_PASSED)
    expect(page.locator(".ge-edge--out.is-walked")).not_to_have_count(0)
    run = next(r for r in api.get("/api/runs").json() if r["pipeline_id"] == pipeline["id"])
    assert [(s["name"], s["status"]) for s in run["stages"]] == [
        ("Stage 1", "passed"),
        ("Stage 2", "passed"),
    ]
    reasons = {s["node_name"]: s["reason"] for s in run["node_results"] if s["kind"] == "timer"}
    assert reasons == {
        "Pause": "Dry run: would have waited 3600 s",
        "Rest": "Dry run: would have waited 7200 s",
    }


# ── suggestions while typing a reference ─────────────────────────────


@pytest.fixture
def secured(secured_url: str) -> Iterator[httpx.Client]:
    """Secrets need an access token and a key: the secured server, emptied of actions before each test."""
    headers = {"Authorization": f"Bearer {SECURED_TOKEN}"}
    with httpx.Client(base_url=secured_url, headers=headers) as client:
        for graph in client.get("/api/actions").json():
            client.delete(f"/api/actions/{graph['id']}")
        client.put("/api/secrets/E2E_TOKEN", json={"value": "not shown"}).raise_for_status()
        yield client


def _editor(
    page: Page, secured_url: str, api: httpx.Client, definition: dict[str, Any] | None = None
) -> None:
    """Sign in and open the 'Suggest' action (a Code node that sets 'priority', an HTTP node, an If node)."""
    definition = definition or _suggest_definition(api)
    page.goto(f"{secured_url}/actions/{definition['slug']}")
    page.fill("#token", SECURED_TOKEN)
    page.click("button[type=submit]")
    expect(page.locator(".ge-node--output")).to_be_visible()
    page.click("[data-zoom-fit]")


def _suggest_definition(api: httpx.Client) -> dict[str, Any]:
    definition: dict[str, Any] = api.post("/api/actions", json={"name": "Suggest"}).json()
    config = {"language": "sh", "code": "true", "sets_variables": "priority\nscore"}
    node(api, definition, "code", name="Fetch user", x=0, y=200, config=config)
    node(api, definition, "http", name="Call", x=0, y=420)
    node(api, definition, "if", name="Decide", x=0, y=620)
    return definition


def _options(page: Page) -> Locator:
    return page.get_by_role("listbox", name="References").get_by_role("option")


def test_typing_a_reference_suggests_and_the_keyboard_accepts(
    page: Page, secured_url: str, secured: httpx.Client
) -> None:
    _editor(page, secured_url, secured)
    page.locator(".ge-node[aria-label^='HTTP request:']").dblclick(position={"x": 30, "y": 5})
    url = page.locator(".ge-inspector").get_by_label("URL")
    url.click()
    url.press_sequentially("https://example.org/${")
    listbox = page.get_by_role("listbox", name="References")
    expect(listbox).to_be_visible()
    expect(url).to_have_attribute("aria-expanded", "true")
    # the first step: the groups and the nodes by name, not everything at once
    expect(_options(page).first).to_contain_text(
        "card."
    )  # the card of the run comes first (ADR-064), then the variables
    expect(listbox.get_by_role("option", name="var.")).to_have_count(1)
    page.wait_for_timeout(500)  # the secret names arrive a moment after the field got focus
    url.press("Backspace")
    url.press_sequentially("{")  # asks again
    expect(listbox.get_by_role("option", name="secret:")).to_have_count(1)  # allowed in a URL
    expect(listbox.get_by_role("option", name="(Fetch user).")).to_have_count(1)
    expect(listbox.get_by_role("option", name="(Decide).")).to_have_count(1)
    expect(listbox.get_by_role("option", name="exit_code")).to_have_count(0)
    # choosing a node shows what is behind it
    url.press_sequentially("(Decide).")
    # the If node's own result: the 5 fields it had plus the 4 of the result core every node leaves (success, attempts, duration_ms: ADR-072, and
    # error_kind: ADR-112 'is offered in the list of references', card #188)
    expect(_options(page)).to_have_count(4 + 1 + 4)
    url.fill("https://example.org/${(Fetch")
    expect(_options(page)).to_have_count(1)
    url.press("Enter")
    # the list inserts the node by its name: the field never shows an id (ADR-082 add. 1)
    expect(url).to_have_value("https://example.org/${node:Fetch user.")
    prefix = url.input_value()
    expect(_options(page).first).to_contain_text("(Fetch user).output")
    url.press("ArrowDown")
    expect(url).to_have_attribute("aria-activedescendant", re.compile(r"^ge-suggest-\d+-1$"))
    url.press("Enter")
    expect(url).to_have_value(f"{prefix}exit_code}}")
    expect(listbox).to_be_hidden()
    # typing filters, Escape closes and keeps what was typed
    url.press_sequentially("?q=${var.pr")
    expect(_options(page)).to_have_count(1)
    url.press("Escape")
    expect(listbox).to_be_hidden()
    expect(url).to_have_value(f"{prefix}exit_code}}?q=${{var.pr")
    url.press("Control+ ")  # Ctrl+Space inside an open ${ asks again
    expect(_options(page)).to_have_count(1)
    _options(page).first.click()
    expect(url).to_have_value(f"{prefix}exit_code}}?q=${{var.priority}}")


def test_conditions_never_suggest_secrets_and_the_code_text_never_suggests(
    page: Page, secured_url: str, secured: httpx.Client
) -> None:
    # the conditions of an If and the rules of a Switch are rows of a window; the Code text of a node is plain
    definition = _suggest_definition(secured)
    node(secured, definition, "switch", name="Route", x=0, y=820)
    _editor(page, secured_url, secured, definition)
    page.locator(".ge-node[aria-label^='Switch:']").dblclick(position={"x": 30, "y": 5})
    left = page.locator("#node-window").get_by_label("Value", exact=True).first
    left.click()
    left.press_sequentially("${")
    expect(_options(page).first).to_be_visible()
    expect(page.get_by_role("option", name="secret:")).to_have_count(0)
    left.press("Escape")  # closes the list
    page.keyboard.press("Escape")  # closes the window: it holds a typed text, so it asks first
    page.get_by_role("button", name="Discard", exact=True).click()
    expect(page.locator("#node-window")).not_to_be_visible()
    page.locator(".ge-node[aria-label^='Execute Command:']").dblclick(position={"x": 30, "y": 5})
    code = page.locator(".ge-inspector").get_by_label("Code", exact=True)
    code.click()
    code.press_sequentially("echo ${")
    expect(page.get_by_role("listbox", name="References")).to_have_count(0)


def test_the_suggestions_fit_a_phone(page: Page, secured_url: str, secured: httpx.Client) -> None:
    page.set_viewport_size({"width": 390, "height": 800})
    _editor(page, secured_url, secured)
    page.locator(".ge-node[aria-label^='HTTP request:']").dblclick(position={"x": 30, "y": 5})
    body = page.locator(".ge-inspector").get_by_label("Body")
    body.scroll_into_view_if_needed()
    body.click()
    body.press_sequentially('{"a": "${')
    listbox = page.get_by_role("listbox", name="References")
    expect(listbox).to_be_visible()
    box = listbox.bounding_box()
    assert box is not None
    assert box["x"] >= 0 and box["x"] + box["width"] <= 390 and box["y"] + box["height"] <= 800
    assert page.evaluate("document.documentElement.scrollWidth") <= 390  # no horizontal scroll
    assert (
        3 <= listbox.get_by_role("option").count() <= 6
    )  # var., two nodes, now (card 448), perhaps secret: and card.
