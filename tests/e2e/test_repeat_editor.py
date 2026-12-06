"""Repeat in the editor and on the flow page (card #239, stage B, ADR-122): the node in the add menu with its ports in words, the way back saved as an ordinary
edge into "Next round", the suggestions of ``${loop.round}`` and ``${loop.max_rounds}`` only in the branch, the warnings before publishing, "n of m rounds" and the
count on the flow page, the rounds as groups in the history with the measures and the reason it stopped, and the operator's limit on the settings page."""

from __future__ import annotations

from typing import Any, cast

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.edit_fields_rows import rows
from tests.e2e.helpers import Board, drag, eventually, executions, pick_node, start, wait_executions
from tests.helpers import build_pipeline, connect, graph_url, kind_of, link, node, post


def scene(
    api: httpx.Client, *, back: bool = True, limit: bool = True, outside: bool = False
) -> dict[str, Any]:
    """An action definition: Trigger, a Repeat (at most 5 rounds, a measure that never gets better, so it stops after round 3), an Edit Fields node in
    its branch that leads back to "Next round", and the Output at "Limit reached"."""
    action = post(api, "/api/actions", name="Refine")
    for edge in api.get(graph_url(action)).json()["edges"]:
        api.delete(f"{graph_url(action)}/edges/{edge['id']}")
    trigger, out = kind_of(api, action, "trigger"), kind_of(api, action, "output")
    for placed, x, y in ((trigger, 40, 170), (out, 1010, 170)):
        moved = api.patch(f"{graph_url(action)}/nodes/{placed['id']}", json={"x": x, "y": y})
        assert moved.status_code == 200, moved.text
    repeat = node(
        api,
        action,
        "repeat",
        name="Again",
        x=260,
        y=150,
        config={"max_rounds": 5, "metric": "${var.gap}", "patience": 2},
    )
    note = node(
        api,
        action,
        "set",
        name="Note round",
        x=640,
        y=60,
        config={"fields": "gap = 2\nnote = round ${loop.round} of ${loop.max_rounds}"},
    )
    connect(api, action, trigger, "out", repeat, "in")
    connect(api, action, repeat, "round", note, "in")
    if back:
        connect(api, action, note, "pass", repeat, "next")
    if limit:
        connect(api, action, repeat, "limit", out, "pass")
    if outside:
        node(
            api,
            action,
            "set",
            name="Outside",
            x=640,
            y=330,
            config={"fields": "bad = ${loop.round}"},
        )
    return action


def run_dry(api: httpx.Client, action: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    started = api.post(f"/api/graphs/{action['id']}/dry-run", json={})
    assert started.status_code == 201, started.text
    task_id = started.json()["task_id"]
    eventually(
        lambda: api.get(f"/api/tasks/{task_id}/executions").json()["items"][0]["status"],
        "done",
        timeout=15,
    )
    return api.get(f"/api/tasks/{task_id}").json()["number"], api.get(
        f"/api/tasks/{task_id}/executions"
    ).json()["items"][0]


def test_repeat_is_in_the_add_menu_with_its_ports_in_words_and_its_own_icon(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action = post(api, "/api/actions", name="Menu")
    page.goto(f"{base_url}/actions/{action['slug']}")
    # the editor has read its graph: only then does the menu answer a click
    expect(page.locator(".ge-node--output")).to_be_visible()
    page.click("[data-add-menu]")
    pick_node(page, "repeat")
    card = page.locator(".ge-node--repeat")
    expect(card).to_have_count(1)
    ports = {p.get_attribute("data-port"): p for p in card.locator(".ge-port").all()}
    visible = sorted(cast(str, name) for name, p in ports.items() if p.is_visible())
    assert visible == ["in", "limit", "next", "round"], visible  # "fail" only with the error output
    labels = {name: ports[name].get_attribute("data-label") for name in visible}
    assert labels["round"] == "Run round" and labels["limit"] == "Limit reached", labels
    assert labels["next"] == "Next round", labels
    assert ports["next"].get_attribute("data-side") == "bottom"
    expect(card).to_contain_text("up to 5 rounds")
    assert card.locator("svg path[d^='m17 2 4 4-4 4']").count() == 1, (
        "the loop symbol of the catalogue"
    )


def test_a_way_back_dragged_into_next_round_is_saved_and_drawn_as_the_loop_edge(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action = scene(api, back=False)
    page.set_viewport_size({"width": 1500, "height": 800})
    page.goto(f"{base_url}/actions/{action['slug']}")
    expect(page.locator(".ge-edge--loop")).to_have_count(0)
    drag(
        page,
        page.locator(".ge-node--set .ge-port--pass"),
        page.locator(".ge-node--repeat .ge-port--next"),
    )
    expect(page.locator(".ge-edge--loop")).to_have_count(1)
    expect(page.locator(".ge-edge--loop .ge-edge__label")).to_have_text("repeats")

    def ends() -> list[tuple[str, str]]:
        return sorted(
            (e["source_port"], e["target_port"]) for e in api.get(graph_url(action)).json()["edges"]
        )

    eventually(lambda: ("pass", "next") in ends(), True)
    assert ("round", "in") in ends() and ("limit", "pass") in ends()
    page.reload()
    expect(page.locator(".ge-edge--loop")).to_have_count(1)


def test_only_the_branch_offers_the_round_and_the_most_rounds(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action = scene(api, outside=True)
    page.set_viewport_size({"width": 1500, "height": 900})
    page.goto(f"{base_url}/actions/{action['slug']}")

    def suggestions(name: str) -> list[str]:
        page.locator(".ge-node--set", has_text=name).first.dblclick(position={"x": 30, "y": 5})
        window = page.locator("#node-window")  # an Edit Fields node opens the window with registers
        expect(window).to_be_visible()
        rows(window).first.locator(".sf__extra").fill("${loop.")
        page.wait_for_timeout(300)
        found = page.locator(".popover--reference [role=option]").all_inner_texts()
        # Escape would ask before it drops the typed text, Cancel does not
        window.get_by_role("button", name="Cancel").click()
        expect(window).to_be_hidden()
        return found

    inside = suggestions("Note round")
    assert any("loop.round" in text and "counting from 1" in text for text in inside), inside
    assert any("loop.max_rounds" in text and "most rounds" in text for text in inside), inside
    assert not any("loop.item" in text for text in inside), inside
    assert not any("loop.round" in text for text in suggestions("Outside"))


def test_publishing_warns_about_a_limit_that_leads_nowhere_and_a_way_that_does_not_come_back(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action = scene(api, back=False, limit=False)
    page.set_viewport_size({"width": 1500, "height": 900})
    page.goto(f"{base_url}/actions/{action['slug']}")
    page.locator("[data-publication-trigger]").click()
    page.locator("[data-publication-popover]").get_by_role("button", name="Publish").click()
    window = page.locator("#confirm-modal [data-confirm-items]")
    expect(window).to_be_visible()
    text = window.inner_text()
    assert "nothing is connected to the output 'limit' of 'Again'" in text, text  # loop_no_limit
    assert "the node fails, so connect it to say what happens then" in text, text
    assert "nothing leads back to the input 'next' of 'Again'" in text, text  # loop_no_next


def test_the_flow_page_counts_the_way_back_and_says_the_round_the_loop_stopped_at(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    number, execution = run_dry(api, scene(api))
    page.set_viewport_size({"width": 1500, "height": 800})
    page.goto(f"{base_url}/artifacts/{number}/executions/{execution['id']}")
    expect(page.locator(".ge-edge--loop")).to_have_count(1)
    expect(page.locator(".ge-edge--loop .ef-edge__count text")).to_have_text("\u00d73")
    repeat = page.locator(".ge-node--repeat")
    expect(repeat.locator(".ef-badge")).to_contain_text("3 of 5 rounds")
    assert "3 of 5 rounds" in (repeat.get_attribute("aria-label") or "")


def run_in_pipeline(board: Board, action: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    pipeline = build_pipeline(board.api, stages=1, name="Refine flow")
    link(board.api, pipeline, pipeline["stages"][0][1], action)
    task = board.create("Item")
    start(board.api, task, pipeline)
    wait_executions(board.api, task, ["done"])
    return task, executions(board.api, task)[0]


def test_the_history_groups_the_steps_by_round_and_says_the_measures_and_why_it_stopped(
    board: Board,
) -> None:
    task, execution = run_in_pipeline(board, scene(board.api))
    page = board.page
    steps = board.api.get(f"/api/tasks/{task['id']}/executions/{execution['id']}").json()["steps"]
    assert [s["round"] for s in steps if s["kind"] in ("repeat", "set")] == [
        1,
        1,
        2,
        2,
        3,
        3,
        None,
    ], (
        "the step that leaves by Limit reached is outside its last round, as Done is outside the items"
    )
    board.open().open_card("Item").open_history()
    page.locator(".history-row__open").first.click()
    groups = page.locator(".history-group")
    expect(groups).to_have_count(3)
    expect(groups.nth(0).locator(".history-group__title")).to_have_text("Round 1 of 5")
    expect(groups.nth(2).locator(".history-group__title")).to_have_text("Round 3 of 5")
    expect(groups.nth(2)).to_have_attribute("data-round", "3")
    assert groups.nth(2).locator(":scope > details").get_attribute("open") is not None, (
        "the newest group is open"
    )
    assert groups.nth(0).locator(":scope > details").get_attribute("open") is None, (
        "an earlier one is folded"
    )
    groups.nth(0).locator(".history-group__summary").click()
    expect(groups.nth(0).locator(".history-step")).to_have_count(2)
    expect(groups.nth(0).locator("[data-step-round]").first).to_have_text("Round 1")
    last = page.locator("[data-detail-steps] > .history-step[data-kind=repeat]")
    expect(last.locator("[data-step-facts]")).to_contain_text("Measures: 2, 2, 2")
    expect(last.locator("[data-step-facts]")).to_contain_text("Stopped by: no progress")


def test_the_limit_rounds_per_repeat_is_saved_and_refused_outside_one_to_a_thousand(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    api.put("/api/settings/run-limits", json={"loop_max_rounds": 100})
    page.goto(f"{base_url}/settings/personal#execution")
    panel = page.locator("#st-panel-execution")
    expect(panel).to_be_visible()
    rounds = panel.get_by_label("Rounds per Repeat")
    save = panel.locator("[data-submit]")
    expect(rounds).to_have_value("100")
    expect(save).to_be_disabled()
    rounds.fill("40")
    save.click()
    expect(panel.locator("[data-limits-status]")).to_contain_text("Saved")
    assert api.get("/api/settings/run-limits").json()["loop_max_rounds"] == 40
    for refused in ("0", "1001"):
        rounds.fill(refused)
        save.click()
        expect(panel.locator("[data-limits-error]")).to_be_visible()
        assert api.get("/api/settings/run-limits").json()["loop_max_rounds"] == 40, refused
    api.put("/api/settings/run-limits", json={"loop_max_rounds": 100})
