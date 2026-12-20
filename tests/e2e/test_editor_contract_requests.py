"""The editor reads the contracts of the definitions a pipeline places in one request (ADR-083 add. 2), not one request per definition.

The guards editor is another kind of request: it reads the contract of each action a guard runs (``runs_action_id``, ``static/js/editor/guards.js``),
actions that are not placed in the graph, so ``/contracts`` of the graph does not serve them and they stay single requests.
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import httpx
from playwright.sync_api import Page, Route, expect

from tests.e2e.helpers import eventually
from tests.e2e.test_action_contract import _declared_action, _open_settings
from tests.helpers import build_pipeline, graph_url, post

PLACEMENTS = 8


def _pipeline_with_placements(api: httpx.Client) -> dict[str, object]:
    pipeline = build_pipeline(api, stages=PLACEMENTS, name="Wide")
    for _, action in pipeline["stages"]:
        definition = post(api, "/api/actions", name=f"Part {action['id'][:6]}")
        api.patch(
            f"{graph_url(pipeline)}/nodes/{action['id']}", json={"definition_id": definition["id"]}
        ).raise_for_status()
    return pipeline


def test_a_pipeline_with_eight_placements_asks_for_its_contracts_once(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline = _pipeline_with_placements(api)
    asked: list[str] = []
    page.on("request", lambda r: asked.append(r.url) if "/contract" in r.url else None)
    page.goto(f"{base_url}/pipelines/{pipeline['slug']}")
    page.wait_for_selector(".ge-node--action")
    assert page.locator(".ge-node--action").count() == PLACEMENTS
    eventually(lambda: any(url.endswith("/contracts") for url in asked), True, page=page)
    assert [url for url in asked if url.endswith("/contracts")] == [
        f"{base_url}/api/pipelines/{pipeline['id']}/contracts"
    ]
    assert [url for url in asked if url.endswith("/contract")] == []


def _graph_stays_drawn_without_contracts(
    page: Page, base_url: str, api: httpx.Client, answer: object
) -> None:
    pipeline = _pipeline_with_placements(api)
    failures: list[str] = []
    page.on("pageerror", lambda error: failures.append(str(error)))
    asked: list[str] = []

    def fail(route: Route) -> None:
        asked.append(route.request.url)
        answer(route)  # type: ignore[operator]

    page.route("**/api/pipelines/*/contracts", fail)
    page.goto(f"{base_url}/pipelines/{pipeline['slug']}")
    page.wait_for_selector(".ge-node--action")
    eventually(lambda: bool(asked), True, page=page)
    assert page.locator(".ge-node--action").count() == PLACEMENTS
    assert page.locator("[data-alert]:visible").count() == 0
    assert failures == []


def test_a_contracts_request_that_answers_500_leaves_the_graph_drawn(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _graph_stays_drawn_without_contracts(
        page, base_url, api, lambda route: route.fulfill(status=500, body="{}")
    )


def test_a_contracts_request_that_cannot_connect_leaves_the_graph_drawn(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _graph_stays_drawn_without_contracts(page, base_url, api, lambda route: route.abort())


def test_the_editor_shows_the_contracts_of_the_readable_definitions_when_one_is_left_out(
    page: Page, base_url: str, api: httpx.Client, database: Path
) -> None:
    """One placed definition whose published version cannot be read is left out of the batch; the others keep their mapping rows."""
    pipeline = build_pipeline(api, stages=3, name="Three")
    definitions = [_declared_action(api, name=f"Part {i}") for i in range(3)]
    for place, ((stage, placement), definition) in enumerate(
        zip(pipeline["stages"], definitions, strict=True)
    ):
        api.patch(  # the stages of a built pipeline lie on each other: side by side, each placement can be reached
            f"{graph_url(pipeline)}/nodes/{stage['id']}", json={"x": 40 + place * 420, "y": 40}
        ).raise_for_status()
        api.patch(
            f"{graph_url(pipeline)}/nodes/{placement['id']}",
            json={"definition_id": definition["id"]},
        ).raise_for_status()
        api.post(f"{graph_url(definition)}/publish", json={"acknowledge": True}).raise_for_status()
    with sqlite3.connect(database, timeout=20) as conn:
        conn.execute(
            "UPDATE graph_versions SET content = ? WHERE graph_id = ?",
            ("{not json", definitions[1]["id"]),
        )
    answered: list[int] = []
    page.on(
        "response",
        lambda r: answered.append(r.status) if r.url.endswith("/contracts") else None,
    )
    page.goto(f"{base_url}/pipelines/{pipeline['slug']}")
    page.wait_for_selector(".ge-node--action")
    eventually(lambda: answered, [200], page=page)
    for index in (0, 2):
        _open_settings(page, pipeline["stages"][index][1])
        dialog = page.locator("#node-modal")
        expect(dialog.get_by_label(re.compile(r"^who"))).to_be_visible()
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
