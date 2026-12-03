"""The "Changes" tab next to "Versions" in the detail panel of pipelines, actions, guards and agents (card #267, ADR-126): the entries of the change
log with who and when, the assistant marked, older ones loaded in pages, an empty state, and a new entry that appears after the event
``definition.changed`` without reloading.

The entries are written by the application's own recorder (``changes.recorder.record``) into the database of the running server, the way
other browser tests seed what no route writes yet (the writing sites are card #254). The server's event bus lives in the server's process, so
the event reaches the page here as the frame the server would send: dispatched on the page's own EventSource."""

from __future__ import annotations

import asyncio
import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from playwright.sync_api import Page, expect
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from openartifact.changes import recorder
from openartifact.comments.schemas import Author
from tests.e2e.test_guard_versions import _draft as _guard
from tests.helpers import post

ASSISTANT = Author("assistant", "assistant")
YOU = Author("user", "user")
#: After today, so that the entries seeded here are newer than the `created` entry that creating an object writes by itself (card #254).
START = datetime(2027, 1, 1, 8, 0, tzinfo=UTC)

#: Keeps every EventSource of the page, so that a test can hand it a frame as the server sends it.
SPY = """
(() => {
  const Source = window.EventSource;
  window.__sources = [];
  window.EventSource = class extends Source {
    constructor(...args) { super(...args); window.__sources.push(this); }
  };
})();
"""


def _forget(database: Path, object_id: str) -> None:
    """Remove the entries of one object: an object made before the log existed has none (creating one now writes its own `created`)."""
    with sqlite3.connect(database) as connection:
        connection.execute("DELETE FROM definition_changes WHERE object_id = ?", (object_id,))


def _record(
    database: Path,
    object_type: str,
    object_id: str,
    entries: list[tuple[str, Author, dict[str, Any], int]],
) -> None:
    """Write entries (kind, actor, data, minutes after START) with the application's recorder, committed, into the server's database."""

    async def work() -> None:
        engine = create_async_engine(
            f"sqlite+aiosqlite:///{database}", connect_args={"timeout": 20}
        )
        try:
            opener = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
            async with opener() as session:
                for kind, actor, data, minutes in entries:
                    await recorder.record(
                        session,
                        object_type,
                        object_id,
                        kind,
                        actor,
                        data,
                        at=START + timedelta(minutes=minutes),
                    )
                await session.commit()
        finally:
            await engine.dispose()

    with ThreadPoolExecutor(
        max_workers=1
    ) as pool:  # the browser driver of the test owns this thread's event loop
        pool.submit(asyncio.run, work()).result()


def _changes(page: Page, base_url: str, path: str, name: str) -> Any:
    """The Changes tab of the object called ``name`` on the page ``path``."""
    page.goto(f"{base_url}/{path}")
    page.locator(".mg-card", has_text=name).click()
    panel = page.locator(".mg__panel")
    panel.get_by_role("tab", name="Changes").click()
    return panel


def _frame(page: Page, object_type: str, object_id: str) -> None:
    """The frame ``definition.changed`` as the server sends it, on the page's own connection."""
    data = {
        "object_type": object_type,
        "object_id": object_id,
        "kind": "draft",
        "actor_kind": "assistant",
        "actor_name": "assistant",
    }
    page.evaluate(
        "data => window.__sources.forEach((s) => s.dispatchEvent(new MessageEvent('definition.changed', { data })))",
        json.dumps(data),
    )


def test_the_tab_lists_entries_loads_older_ones_and_refreshes_on_the_event(
    page: Page, base_url: str, api: httpx.Client, database: Path
) -> None:
    page.add_init_script(SPY)
    pipeline = post(api, "/api/pipelines", name="Flow")
    other = post(api, "/api/pipelines", name="Other")
    first: list[tuple[str, Author, dict[str, Any], int]] = [
        ("node_added", ASSISTANT, {"nodes": [f"Step {i}"]}, i) for i in range(1, 55)
    ]
    # 54 seeded entries and the `created` entry the creation wrote itself: a page of 50 and one of 5
    _record(database, "pipeline", pipeline["id"], first)
    panel = _changes(page, base_url, "pipelines", "Flow")
    rows = panel.locator("[data-changes] > li")
    # the newest 50 first, with who and what; the assistant is marked
    expect(rows).to_have_count(50)
    newest = rows.first
    expect(newest).to_contain_text("Assistant added Step 54")
    expect(newest).to_have_attribute("data-actor", "assistant")
    expect(newest.locator(".history-marker")).to_have_attribute("data-tone", "accent")
    expect(newest.locator("time")).to_have_attribute("datetime", "2027-01-01T08:54:00Z")
    expect(panel.locator("[data-changes-older]")).to_be_visible()
    # older ones are asked for by the cursor, the button goes with the last page
    panel.locator("[data-changes-older]").click()
    expect(rows).to_have_count(55)
    expect(rows.last).to_contain_text("You created it")
    expect(rows.last).to_have_attribute("data-actor", "user")
    expect(panel.locator("[data-changes-older]")).to_be_hidden()
    # a new entry shows up with the event of this object, not with one of another object
    _record(
        database, "pipeline", pipeline["id"], [("edge_added", ASSISTANT, {"edge": "A to B"}, 60)]
    )
    _frame(page, "pipeline", other["id"])
    page.wait_for_timeout(500)  # nothing to wait for: the absence of a reload is what is shown
    expect(rows).to_have_count(55)
    _frame(page, "pipeline", pipeline["id"])
    expect(rows).to_have_count(56)
    expect(rows.first).to_contain_text("Assistant connected A to B")
    expect(rows.last).to_contain_text("You created it")  # the older page stayed


def test_an_object_without_entries_says_so_and_a_kind_nobody_knows_is_readable(
    page: Page, base_url: str, api: httpx.Client, database: Path
) -> None:
    action = post(api, "/api/actions", name="Gap")
    _forget(
        database, action["id"]
    )  # as an action made before the log: creating it wrote a `created` entry
    panel = _changes(page, base_url, "actions", "Gap")
    expect(panel).to_contain_text("No changes recorded yet.")
    expect(panel.locator("[data-changes-older]")).to_be_hidden()
    _record(database, "action", action["id"], [("tags_set", YOU, {"tags": ["a", "b"]}, 1)])
    page.reload()
    page.locator(".mg-card", has_text="Gap").click()
    page.locator(".mg__panel").get_by_role("tab", name="Changes").click()
    expect(page.locator(".mg__panel [data-changes] > li").first).to_have_text(
        re.compile(r"User tags set: a, b")
    )


def test_a_guard_and_an_agent_have_the_tab_too(
    page: Page, base_url: str, api: httpx.Client, database: Path
) -> None:
    guard = _guard(api, "Gate")
    agent = post(api, "/api/agents", name="Triage", draft={})
    _record(database, "guard", guard["id"], [("draft", ASSISTANT, {"fields": ["when"]}, 1)])
    _record(database, "agent", agent["id"], [("draft", YOU, {"fields": ["user_prompt"]}, 1)])
    panel = _changes(page, base_url, "guards", "Gate")
    expect(panel.locator("[data-changes] > li").first).to_have_text(
        re.compile(r"Assistant changed the draft: when")
    )
    panel = _changes(page, base_url, "agents", "Triage")
    expect(panel.locator("[data-changes] > li").first).to_have_text(
        re.compile(r"User changed the draft: user_prompt")
    )
