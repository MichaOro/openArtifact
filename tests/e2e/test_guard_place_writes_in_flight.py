"""In the browser: the Mapping tab reads the place of a guard (`guardInputs.read`) only when no write of a place is on its way, whoever sent it (static/js/editor/guards.js `#saveInputs`,
persist-policy.js `flushDirty`).

The page holds a place's mapping in the rows of the guard library and stores the answer there only after the server answered, like a setting of a node.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
from playwright.sync_api import Page, Route, expect

from tests.e2e.helpers import eventually
from tests.e2e.test_guard_inputs import _health, _places
from tests.e2e.test_guard_inputs_mapping import (
    _line,
    _mapping,
    _place,
    _select,
    _watched_action,
)
from tests.e2e.test_guards import _open

ALERT = "[data-alert]"
UNDO = "[data-mapping-undo]"


def test_an_undo_asked_while_the_write_of_a_guards_place_is_unanswered_waits_for_it_and_undoes_it(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """A guard on a node maps two inputs. Remove the first reference (entry A), Remove the second (entry B, the PUT of the whole place held), click Undo. Undo used to read the place before B's answer,
    find what A left and write the whole older mapping, with both references, over what B is about to say."""
    action, ids = _watched_action(api)
    health = _health(api)
    collect, other = f"${{node:{ids['Collect']}.output}}", f"${{node:{ids['Other']}.output}}"
    place = _place(
        api, health, action, "node", ids["Check again"], {"rounds": collect, "history": other}
    )
    page.set_viewport_size({"width": 1400, "height": 900})
    _open(page, base_url, f"/actions/{action['slug']}")
    _mapping(page)
    _select(page, _line(page, ids["Collect"], ids["Check again"])).locator("li").first.get_by_role(
        "button", name="Remove"
    ).click()
    expect(page.locator(ALERT)).to_contain_text("Removed ${node:Collect.output}")
    held: list[Route] = []
    sent: list[dict[str, Any]] = []

    def hold_the_first(route: Route) -> None:
        if route.request.method != "PUT":
            route.continue_()
            return
        sent.append(json.loads(route.request.post_data or "{}")["input_values"])
        if held:
            route.continue_()
        else:
            held.append(route)  # the request is kept back: the page has no answer yet

    page.route("**/guard-attachments/*/inputs", hold_the_first)
    _select(page, _line(page, ids["Other"], ids["Check again"])).locator("li").first.get_by_role(
        "button", name="Remove"
    ).click()
    eventually(lambda: len(held), 1, page=page)
    page.locator(UNDO).click()
    held[0].continue_()
    expect(page.locator(ALERT)).to_contain_text("Undone: Removed ${node:Other.output}")
    # B was written, then Undo undid B: the older mapping with both references was never written
    assert sent == [{}, {"history": other}]
    assert [p["input_values"] for p in _places(api, health) if p["id"] == place["id"]] == [
        {"history": other}
    ]
