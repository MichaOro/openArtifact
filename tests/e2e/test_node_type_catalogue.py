"""The node kinds reach the editors and the lists as a cached catalogue plus a small overlay, not as one answer of 180 KB: the merged value
is what ``GET /api/node-types`` says, and no page asks for that answer any more."""

from __future__ import annotations

import copy
from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import urlparse

import httpx
import pytest
from playwright.sync_api import Page, Route, expect

from openartifact.engine.limits import RunLimitsWrite
from tests.e2e.helpers import eventually
from tests.helpers import post

OVERLAY = "/api/node-types/overlay"

#: In the page: the views the editor holds for the kinds against what the server says directly. A view is the description and nothing but
#: the ``ui`` the view defaults and a function it makes (``groupUsed``).
PARITY = """async () => {
  const module = performance.getEntriesByType("resource").map((e) => e.name).find((n) => n.includes("/js/editor/node-types.js"));
  const { typeOf } = await import(module);
  const canon = (v) => Array.isArray(v) ? v.map(canon) : v && typeof v === "object" ? Object.fromEntries(Object.keys(v).sort().map((k) => [k, canon(v[k])])) : v;
  const direct = await (await fetch("/api/node-types")).json();
  const wrong = [];
  for (const description of direct) {
    const view = typeOf(description.kind);
    if (!view) { wrong.push(description.kind + ": no view"); continue; }
    for (const key of Object.keys(description)) {
      if (JSON.stringify(canon(view[key])) !== JSON.stringify(canon(description[key]))) wrong.push(description.kind + "." + key);
    }
    for (const key of Object.keys(view)) {
      if (!(key in description) && !["ui", "groupUsed"].includes(key)) wrong.push(description.kind + ": extra " + key);
    }
  }
  return { count: direct.length, wrong };
}"""


@contextmanager
def instance_and_person_state(api: httpx.Client) -> Iterator[None]:
    """An arranged window and other limits: what the overlay is for."""
    window = "/api/ui-layouts/nodes/http"
    shipped = copy.deepcopy(api.get(window).json()["shipped"])
    shipped["sections"].reverse()
    api.put(window, json=shipped).raise_for_status()
    before = {
        k: v
        for k, v in api.get("/api/settings/run-limits").json().items()
        if k in RunLimitsWrite.model_fields
    }
    larger = {
        name: next(m.le for m in field.metadata if hasattr(m, "le"))
        for name, field in RunLimitsWrite.model_fields.items()
    }
    api.put("/api/settings/run-limits", json=larger).raise_for_status()
    try:
        yield
    finally:
        api.delete(window)
        api.put("/api/settings/run-limits", json=before)


@pytest.mark.parametrize("language", ["en", "de"])
def test_the_kinds_the_editor_holds_are_what_the_node_types_answer_says(
    page: Page, base_url: str, api: httpx.Client, language: str
) -> None:
    action = post(api, "/api/actions", name="Parity")
    page.context.add_cookies([{"name": "oa_lang", "value": language, "url": base_url}])
    with instance_and_person_state(api):
        overlay = api.get(OVERLAY).json()
        assert any("unavailable" in e for e in overlay), "an unavailable kind is in the state"
        assert any(e["kind"] == "http" and "layout" in e for e in overlay)
        assert any("setting_fields" in e for e in overlay)
        page.goto(f"{base_url}/actions/{action['slug']}")
        expect(page.locator(".ge-node--trigger")).to_be_visible()
        found = page.evaluate(PARITY)
    assert found["count"] > 20 and found["wrong"] == []


def asked_by(page: Page) -> list[str]:
    asked: list[str] = []
    page.on("request", lambda request: asked.append(urlparse(request.url).path))
    return asked


def test_the_editors_and_the_lists_ask_for_the_overlay_once_and_never_for_the_whole_answer(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action = post(api, "/api/actions", name="Counted action")
    pipeline = post(api, "/api/pipelines", name="Counted pipeline")
    for path, ready in (
        (f"/actions/{action['slug']}", page.locator(".ge-node--trigger")),
        (f"/pipelines/{pipeline['slug']}", page.locator(".ge-node--trigger")),
        ("/actions", page.get_by_text("Counted action")),
        ("/pipelines", page.get_by_text("Counted pipeline")),
    ):
        asked = asked_by(page)
        page.goto(f"{base_url}{path}")
        expect(ready.first).to_be_visible()
        assert asked.count("/api/node-types") == 0, path
        assert asked.count(OVERLAY) == 1, path
        assert sum(p.endswith("/catalogue/node-types.en.json") for p in asked) <= 1, path


def test_a_list_asks_for_its_rows_while_the_overlay_is_on_its_way(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    post(api, "/api/pipelines", name="Early list")
    held: list[Route] = []
    page.route(f"**{OVERLAY}", lambda route: held.append(route))
    asked = asked_by(page)
    page.goto(f"{base_url}/pipelines", wait_until="commit")
    eventually(lambda: len(held), 1, page=page)
    # the kinds are held back: the rows are asked for anyway (a list that waits for the kinds first never gets here)
    eventually(lambda: "/api/pipelines" in asked, True, page=page)
    held[0].continue_()
    expect(page.get_by_text("Early list")).to_be_visible()
    assert asked.count("/api/pipelines") == 1
