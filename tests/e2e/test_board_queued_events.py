"""The handler of the live stream never reads what the board knows of a card while an event of that card waits for the frame (BoardFeed): a parent
created together with its first child reads its progress, and a card created and deleted within one frame costs no read of the whole list."""

from __future__ import annotations

from typing import Any

from playwright.sync_api import Page, Request, expect

from tests.e2e.helpers import Board

# The frame is held: requestAnimationFrame keeps its callbacks until `release()`. A listener added to the page's EventSource is wrapped so that the
# page counts every event of a type after the page's own listener has taken it (the test waits for that state, not for time).
HOLD = """() => {
  const original = window.requestAnimationFrame.bind(window);
  window.__held = [];
  window.__heard = {};
  window.requestAnimationFrame = (callback) => window.__held.push(callback);
  window.__release = () => {
    window.requestAnimationFrame = original;
    window.__held.splice(0).forEach((callback) => callback(performance.now()));
  };
}"""
LISTEN = """() => {
  const add = EventSource.prototype.addEventListener;
  EventSource.prototype.addEventListener = function (type, listener, ...rest) {
    if (!type.startsWith("task.")) return add.call(this, type, listener, ...rest);
    return add.call(this, type, (event) => {
      try { return listener(event); } finally { window.__heard[type] = (window.__heard[type] ?? 0) + 1; }
    }, ...rest);
  };
}"""


def reads(page: Page) -> list[str]:
    """Every GET of the task list or of one task the page sends from now on (the list is `/api/tasks` with or without a query)."""
    seen: list[str] = []

    def note(request: Request) -> None:
        path = request.url.split("?")[0].split("/api/")[-1]
        if request.method == "GET" and path.startswith("tasks"):
            seen.append(path)

    page.on("request", note)
    return seen


def open_held(board: Board) -> None:
    board.page.add_init_script(
        f"({LISTEN})()"  # before the page's own script adds its listeners
    )
    board.open()
    board.page.evaluate(HOLD)


def heard(board: Board, type: str, count: int) -> None:
    board.page.wait_for_function(
        "([type, count]) => (window.__heard[type] ?? 0) >= count", arg=[type, count]
    )


def create(board: Board, title: str, **fields: Any) -> dict[str, Any]:
    response = board.api.post(
        "/api/tasks", json={"title": title, "status": board.lane_id("backlog"), **fields}
    )
    response.raise_for_status()
    task: dict[str, Any] = response.json()
    return task


def test_a_parent_created_with_its_first_child_in_one_frame_shows_its_progress(
    board: Board,
) -> None:
    open_held(board)
    seen = reads(board.page)
    parent = create(board, "Parent made with a child")
    create(board, "First child", parent_id=parent["id"])
    heard(board, "task.created", 2)  # both events wait for the held frame
    board.page.evaluate("window.__release()")

    row = board.card("Parent made with a child").locator("[data-progress]")
    expect(row).to_be_visible()
    expect(row.locator("[data-progress-text]")).to_have_text("0 of 1")
    assert [path for path in seen if path == f"tasks/{parent['id']}"] == [f"tasks/{parent['id']}"]


def test_a_card_created_and_deleted_in_one_frame_costs_no_read_of_the_list(board: Board) -> None:
    open_held(board)
    seen = reads(board.page)
    card = create(board, "Gone at once")
    board.api.delete(f"/api/tasks/{card['id']}").raise_for_status()
    heard(board, "task.created", 1)
    heard(board, "task.deleted", 1)
    board.page.evaluate("window.__release()")

    expect(board.card("Gone at once")).to_have_count(0)
    assert [path for path in seen if path == "tasks"] == []


def test_two_events_of_one_card_in_one_frame_are_drawn_together_in_the_frame(board: Board) -> None:
    card = create(board, "Orig")
    open_held(board)
    for title in ("Title 1", "Title 2"):
        board.api.patch(f"/api/tasks/{card['id']}", json={"title": title}).raise_for_status()
    heard(
        board, "task.updated", 2
    )  # both wait for the held frame: the handler read the card for each
    expect(board.card("Orig")).to_have_count(1)  # neither was drawn early
    board.page.evaluate("window.__release()")
    expect(board.card("Title 2")).to_have_count(1)
