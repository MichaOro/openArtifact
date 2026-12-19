"""The editor reads the contracts of the definitions a pipeline places in one request (ADR-083 add. 2), not one request per definition."""

from __future__ import annotations

import httpx
from playwright.sync_api import Page

from tests.e2e.helpers import eventually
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
