"""The slots of the executions page and of the flow of one execution in the browser (ADR-131, addendum 21): the example distribution adds
a tile, a filter, a column, a row action and a register of the flow's panel; the built-in parts work next to them; a module that cannot
load is skipped; distribution 0 alone has no manifest."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import BACKEND_DIR, _serve
from tests.e2e.helpers import echo_pipeline, run_started

EXAMPLE = BACKEND_DIR / "examples" / "notes-distribution"


@pytest.fixture
def with_example(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Iterator[str]:
    """A server that has the example distribution (its source path and a minimal entry-point record are on the server's path)."""
    info = tmp_path_factory.mktemp("site") / "openartifact_notes_example-0.1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: openartifact-notes-example\nVersion: 0.1.0\n"
    )
    (info / "entry_points.txt").write_text(
        "[openartifact.distributions]\nnotes = openartifact_notes_example:distribution\n"
    )
    monkeypatch.setenv("PYTHONPATH", f"{info.parent}:{EXAMPLE}")
    yield from _serve(tmp_path_factory.mktemp("data-example"))


@pytest.fixture
def one_run(with_example: str) -> Iterator[dict[str, Any]]:
    """One artifact with one finished execution (number 1) on the server with the example."""
    with httpx.Client(base_url=with_example) as client:
        task = client.post("/api/tasks", json={"title": "Alpha report"}).json()
        run_started(client, task, echo_pipeline(client))
        yield task


def test_the_parts_of_the_example_sit_where_their_order_puts_them(
    page: Page, with_example: str, one_run: dict[str, Any]
) -> None:
    problems: list[str] = []
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.goto(f"{with_example}/executions")
    row = page.locator(".ex-row")
    expect(row).to_have_count(1)
    # the column sits after Pipeline and before Started (1050 is after the note column, before the buttons)
    heads = [h.strip() for h in page.locator("thead th").all_inner_texts()]
    assert heads.index("Notes") == heads.index("Note") + 1, heads
    expect(row.locator("[data-column=notes]")).to_have_text("No notes on #1")
    # the built-in cells are filled next to it
    expect(row.locator("[data-open]")).to_have_text("#1")
    expect(row.locator("[data-delete]")).to_be_visible()
    # the row action sits between the stop and the delete button; a press runs its module
    button = row.locator("[data-row-action=note]")
    expect(button).to_have_attribute("title", "Notes of execution #1")
    button.click()
    expect(button).to_have_attribute("data-pressed", "1")
    expect(page).to_have_url(
        f"{with_example}/executions"
    )  # a press on an action does not open the row
    assert problems == []


def test_the_tile_applies_its_filters_and_the_filter_is_kept_in_the_address(
    page: Page, with_example: str, one_run: dict[str, Any]
) -> None:
    page.goto(f"{with_example}/executions")
    tile = page.locator("[data-summary=notes]")
    expect(tile.locator("[data-summary-value]")).to_have_text("1")
    tile.click()
    expect(page).to_have_url(f"{with_example}/executions?status=done")
    expect(tile).to_have_attribute("aria-pressed", "true")
    page.locator("[data-filters-toggle]").click()
    page.get_by_label("With notes").check()
    expect(page).to_have_url(f"{with_example}/executions?status=done&notes=with")
    page.reload()
    page.locator("[data-filters-toggle]").click()
    expect(page.get_by_label("With notes")).to_be_checked()
    expect(page.locator("[data-filters-active]")).to_have_text("2")


def test_the_flow_page_has_the_register_of_the_example_after_trace(
    page: Page, with_example: str, one_run: dict[str, Any]
) -> None:
    page.goto(
        f"{with_example}/artifacts/{one_run['number']}/executions/{_first(with_example, one_run)}"
    )
    tabs = page.locator("[data-panel-tabs] [role=tab]")
    expect(tabs).to_have_count(4)
    assert [t.get_attribute("data-tab") for t in tabs.all()] == [
        "overview",
        "trace",
        "notes",
        "context",
    ]
    page.get_by_role("tab", name="Notes").click()
    expect(page.locator("#ef-tabpanel-notes")).to_be_visible()
    expect(page.locator("[data-notes-flow-line]")).to_have_text("Notes of execution #1: none")
    # the address names the register: a reload opens it again
    page.reload()
    expect(page.locator("#ef-tabpanel-notes")).to_be_visible()
    page.get_by_role("tab", name="Context").click()
    expect(page.locator("#ef-tabpanel-context")).to_be_visible()


def _first(base: str, task: dict[str, Any]) -> str:
    with httpx.Client(base_url=base) as client:
        items = client.get(f"/api/tasks/{task['id']}/executions").json()["items"]
    return str(items[0]["id"])


def test_a_column_module_that_cannot_load_is_skipped_and_the_page_works(
    page: Page, with_example: str, one_run: dict[str, Any]
) -> None:
    page.route(
        "**/static/**/notes/executions-column.js", lambda route: route.fulfill(status=404, body="")
    )
    page.goto(f"{with_example}/executions")
    row = page.locator(".ex-row")
    expect(row).to_have_count(1)
    expect(row.locator("[data-open]")).to_have_text("#1")
    expect(row.locator("[data-column=notes]")).to_have_text(
        ""
    )  # the cell is there, nobody fills it
    expect(page.locator("[data-summary=notes] [data-summary-value]")).to_have_text("1")


def test_distribution_0_alone_has_no_manifest_on_either_page(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}/executions")
    expect(page.locator("#page-modules")).to_have_count(0)
    expect(page.locator("[data-summary]")).to_have_count(4)
    expect(page.locator("thead th")).to_have_count(11)
