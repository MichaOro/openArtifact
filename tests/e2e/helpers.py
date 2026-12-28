"""Page object and API helpers shared by the browser tests."""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from typing import Any

import httpx
from playwright.sync_api import Locator, Page, Route, expect

from tests.helpers import (
    build_definition,
    build_pipeline,
    connect,
    graph_url,
    kind_of,
    link,
    node,
    slow_pipeline,
)

#: The default lanes' handles (the key they were made from) -> their ids; filled by the conftest, which knows the board it starts with.
LANE_IDS: dict[str, str] = {}


def eventually(
    read: Callable[[], Any], expected: Any, timeout: float = 5.0, page: Page | None = None
) -> None:
    """`read()` becomes `expected` (server-side effects are asynchronous).

    Without `page` it polls with a plain sleep. Give the `page` when the test holds requests in a route
    handler: only a Playwright call lets the handler run, so the poll pauses through the page.
    """
    deadline = time.monotonic() + timeout
    while read() != expected:
        if time.monotonic() > deadline:
            raise AssertionError(f"expected {expected!r}, got {read()!r}")
        if page is None:
            time.sleep(0.02)
        else:
            page.wait_for_timeout(20)


def centre(locator: Locator) -> tuple[float, float]:
    """The middle of an element in page coordinates."""
    locator.wait_for(
        state="visible"
    )  # a slow machine draws it later than the click that precedes this
    box = locator.bounding_box()
    for _ in range(
        40
    ):  # the view may still move (Fit animates): take the place once it stands still
        locator.page.wait_for_timeout(50)
        again = locator.bounding_box()
        if again == box:
            break
        box = again
    assert box is not None
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def drag(page: Page, source: Locator, target: Locator, steps: int = 10) -> None:
    """Drag from the middle of `source` to the middle of `target` and release."""
    sx, sy = centre(source)
    tx, ty = centre(target)
    page.mouse.move(sx, sy)
    page.mouse.down()
    page.mouse.move(tx, ty, steps=steps)
    page.mouse.up()


#: The classic scripts that run before the first paint on every page (theme.js, nav-section.js, assistant/early.js): they are the first paint's, not held.
BEFORE_PAINT = re.compile(r"/js/(theme|nav-section|assistant/early)\.js")


class Held:
    """The scripts of the page, held on their way until :meth:`release`: the page then is what the server sent, drawn with its stylesheets."""

    def __init__(self, page: Page) -> None:
        self.page = page
        self.routes: list[Route] = []
        self.holding = True
        page.route(re.compile(r"/static/.*\.m?js(\?.*)?$"), self._handle)

    def _handle(self, route: Route) -> None:
        if self.holding and not BEFORE_PAINT.search(route.request.url):
            self.routes.append(route)
        else:
            route.continue_()

    def release(self) -> None:
        self.holding = False
        for route in self.routes:
            route.continue_()
        self.routes.clear()


#: The marks the folded lane strip tests put on the server's entries, and the two custom properties of the strip, read back.
_STRIP_MARK = """
(lane) => {
  const strip = document.querySelector(`[data-lane="${lane}"] [data-lane-strip]`);
  [...strip.children].forEach((entry) => { entry.__drawnByServer = true; });
  return null;
}
"""
_STRIP_READ = """
(lane) => {
  const strip = document.querySelector(`[data-lane="${lane}"] [data-lane-strip]`);
  return {
    ids: [...strip.children].map((entry) => entry.dataset.taskId),
    marked: [...strip.children].map((entry) => entry.__drawnByServer === true),
    cols: strip.style.getPropertyValue('--id-cols'),
    rows: strip.style.getPropertyValue('--id-rows'),
  };
}
"""


class Opened:
    """The page opened with the scripts and then the card list held: ``held_list`` is what is on its way, :meth:`release` lets the list go."""

    def __init__(self, board: Board, lane: str) -> None:
        self.page: Page = board.page
        self.lane = board.lane_id(lane)
        self.lists: list[Route] = []
        self.listing = True
        self.scripts = Held(self.page)
        self.page.route(re.compile(r"/api/tasks(\?.*)?$"), self._list)
        self.page.goto(board.base_url, wait_until="commit")
        self.page.wait_for_function(
            "() => document.readyState !== 'loading' && [...document.querySelectorAll('link[rel=stylesheet]')].every((l) => l.sheet)"
        )

    def _list(self, route: Route) -> None:
        if self.listing:
            self.lists.append(route)
        else:
            route.continue_()

    def strip(self) -> dict[str, Any]:
        strip: dict[str, Any] = self.page.evaluate(_STRIP_READ, self.lane)
        return strip

    def mark(self) -> None:
        self.page.evaluate(_STRIP_MARK, self.lane)

    def scripts_ran(self) -> None:
        """The board's script has run: it made the lane name an inline-name button. No card list has been answered."""
        self.scripts.release()
        name = self.page.locator(f'[data-lane="{self.lane}"] [data-lane-name]')
        expect(name).to_have_attribute("role", "button")
        expect(self.page.locator(".board")).to_have_attribute("aria-busy", "true")

    def release(self) -> None:
        self.listing = False
        for route in self.lists:
            route.continue_()
        self.lists.clear()
        expect(self.page.locator(".board")).to_have_attribute("aria-busy", "false")


class Board:
    """The Kanban page: lookups, a few compound actions and the REST client for set-up."""

    def __init__(self, page: Page, base_url: str, api: httpx.Client) -> None:
        self.page = page
        self.base_url = base_url
        self.api = api

    # ── set-up through the API ───────────────────────────────────────

    def create(self, title: str, status: str = "backlog", **fields: Any) -> dict[str, Any]:
        """Create an artifact over REST (not through the UI); `parent_id` is set right after."""
        parent_id = fields.pop("parent_id", None)
        lane = self.lane_id(
            status
        )  # a lane is sent by its id: the key is no input (ADR-090, addendum 2)
        response = self.api.post("/api/tasks", json={"title": title, "status": lane, **fields})
        response.raise_for_status()
        task: dict[str, Any] = response.json()
        if parent_id:
            self.patch(task, parent_id=parent_id)
            task["parent_id"] = parent_id
        return task

    def stored(self) -> dict[str, dict[str, Any]]:
        """All artifacts by title, as the server has them."""
        return {t["title"]: t for t in self.api.get("/api/tasks").json()}

    def stored_titles(self, status: str) -> list[str]:
        """Titles of a lane in server order."""
        lane = self.lane_id(status)
        return [t["title"] for t in self.api.get("/api/tasks").json() if t["lane_id"] == lane]

    def expect_titles(self, status: str, titles: list[str]) -> None:
        """The server order of a lane becomes `titles` (requests are asynchronous: polls)."""
        self._eventually(lambda: self.stored_titles(status), titles)

    def expect_field(self, title: str, field: str, value: Any) -> None:
        """A stored field of an artifact becomes `value` (polls). ``status`` is the lane: it is the lane's id (the handle of a lane is turned into it)."""
        if field == "status":
            value = self.lane_id(value)
        self._eventually(lambda: self.stored().get(title, {}).get(field), value)

    @staticmethod
    def _eventually(read: Callable[[], Any], expected: Any, timeout: float = 5.0) -> None:
        eventually(read, expected, timeout)

    def patch(self, task: dict[str, Any], **fields: Any) -> None:
        """Change an artifact over REST, as another client would."""
        if isinstance(fields.get("status"), str):
            fields = {**fields, "status": self.lane_id(fields["status"])}
        self.api.patch(f"/api/tasks/{task['id']}", json=fields).raise_for_status()

    # ── page ──────────────────────────────────────────────────────────

    def open(self) -> Board:
        """Load the board and wait until it has rendered."""
        self.page.goto(self.base_url)
        expect(self.page.locator(".lane")).to_have_count(3)
        self.settled()
        self.page.evaluate("localStorage.clear()")
        return self

    def open_with_lanes(self, count: int) -> Board:
        """Load the board when lanes were added or deleted over REST, and wait for them."""
        self.page.goto(self.base_url)
        expect(self.page.locator(".lane")).to_have_count(count)
        self.settled()
        return self

    def settled(self) -> None:
        """The lanes come from the server's HTML, before the scripts have run: wait until the page has drawn the cards (it is no longer busy),
        so a click right after opening is not lost before the board's handlers are attached."""
        expect(self.page.locator(".board")).to_have_attribute("aria-busy", "false")

    def lane_id(self, handle: str) -> str:
        """The id of a lane (what the page uses as ``data-lane``) for a handle: a default lane's old key (``in_progress``), an id, a title, or the
        key a lane gets from its title (``code_review``). The key is only a name for the test: no interface knows it any more (ADR-090)."""
        lanes = self.api.get("/api/lanes").json()
        by_id = {lane["id"] for lane in lanes}
        if LANE_IDS.get(handle) in by_id:
            return LANE_IDS[handle]
        for lane in lanes:
            slug = re.sub(r"[^a-z0-9]+", "_", lane["title"].lower()).strip("_")
            if (
                handle in (lane["id"], lane["title"])
                or handle.casefold() == lane["title"].casefold()
                or handle == slug
            ):
                return str(lane["id"])
        raise AssertionError(f"no lane '{handle}' in {[lane['title'] for lane in lanes]}")

    def lane(self, status: str) -> Locator:
        """The section of a lane on the page (``status``: see :meth:`lane_id`). A lane the server does not have yet (a test that adds one through
        the page and waits for it) is found by its title, ignoring case, until it exists."""
        try:
            return self.page.locator(f'[data-lane="{self.lane_id(status)}"]')
        except AssertionError:
            title = re.compile(rf"^\s*{re.escape(status).replace('_', '[ _]')}\s*$", re.IGNORECASE)
            return self.page.locator("[data-lane]").filter(
                has=self.page.locator("[data-lane-name]", has_text=title)
            )

    def card(self, title: str) -> Locator:
        """A card on the board (the lane settings dialog has sample cards of its own)."""
        return self.page.locator(".board .task-card").filter(
            has=self.page.locator(".task-card__title", has_text=title)
        )

    def titles(self, status: str) -> list[str]:
        """Card titles of a lane as shown, top to bottom."""
        return self.lane(status).locator(".task-card__title").all_inner_texts()

    def open_card(self, title: str) -> Dialog:
        self.card(title).locator(".task-card__title").click()
        dialog = Dialog(self.page)
        expect(dialog.root).to_be_visible()
        dialog.settle()
        return dialog

    def open_card_state(self) -> Dialog:
        """The artifact dialog of a card the page opened by itself (a link with ``?artifact=``): wait until it is shown."""
        dialog = Dialog(self.page)
        expect(dialog.root).to_be_visible()
        dialog.settle()
        return dialog

    def drag(
        self, source: Locator, target: Locator, *, edge: str = "center", release: bool = True
    ) -> None:
        """Drag with the mouse; `edge` is where on the target to drop: top, bottom or center."""
        a = source.bounding_box()
        b = target.bounding_box()
        assert a is not None and b is not None
        x = b["x"] + b["width"] / 2
        y = {"top": b["y"] + 5, "bottom": b["y"] + b["height"] - 5}.get(
            edge, b["y"] + b["height"] / 2
        )
        mouse = self.page.mouse
        mouse.move(a["x"] + a["width"] / 2, a["y"] + a["height"] / 2)
        mouse.down()
        mouse.move(x, y, steps=12)
        if release:
            mouse.up()


def settle(page: Page) -> None:
    """Wait until the animations of the page are over (a window opening moves for 220 ms), so that boxes can be measured and compared.

    ``Locator.bounding_box()`` reads the box of the moment, and two of them are two moments: measure after this, never right after a window opens."""
    page.evaluate("Promise.all(document.getAnimations().map((a) => a.finished.catch(() => {})))")


class Dialog:
    """The artifact dialog (create, view and edit mode)."""

    def __init__(self, page: Page) -> None:
        self.page = page
        self.root = page.locator("#create-task-modal")
        self.heading = self.root.locator(".modal__title")
        self.title_input = self.root.locator("#create-task-modal-field-title")
        self.body_input = self.root.locator("#create-task-modal-field-body")
        self.view = self.root.locator("[data-task-view]")
        self.comment_send = self.root.locator(
            "[data-comments-send]"
        )  # in the footer, next to Close
        self.view_title = self.root.locator("[data-view-title]")
        self.view_body = self.root.locator("[data-view-body]")
        self.number = self.root.locator("[data-modal-number]")
        self.lane_chip = self.root.locator("[data-modal-subtitle]")
        self.rail_toggle = self.root.locator("[data-card-nav-toggle]")

    def settle(self) -> None:
        """Wait until opening and resizing animations are over, so positions can be compared."""
        settle(self.page)

    def rail(self, field: str) -> Locator:
        return self.root.locator(f'[data-card-field="{field}"]')

    def option(self, name: str) -> Locator:
        """An entry of the open picker popover."""
        return self.root.locator(".popover:not([hidden]) [role=option]").filter(
            has_text=re.compile(f"^{re.escape(name)}$")
        )

    def edit(self) -> Dialog:
        self.root.locator("[data-view-edit]").click()
        return self

    def save(self) -> None:
        self.root.locator("[data-submit]").click()

    # ── tabs and the History tab ────────────────────────────────────────

    def tab(self, name: str) -> Locator:
        return self.root.locator(f'[role="tab"][data-tab="{name}"]')

    @property
    def tabs(self) -> Locator:
        return self.root.locator('[role="tab"]')

    @property
    def history(self) -> Locator:
        return self.root.locator("[data-history]")

    @property
    def rows(self) -> Locator:
        """The rows of executions that still exist (open them, delete them); a deleted one is in ``traces``."""
        return self.history.locator(".history-row")

    @property
    def traces(self) -> Locator:
        """The slim lines a delete action on executions left (who deleted, when)."""
        return self.history.locator('.history-event[data-kind="run"]')

    @property
    def events(self) -> Locator:
        """The changes of the artifact (lane, title, ...), newest first."""
        return self.history.locator('.history-event[data-group="changes"]')

    @property
    def comment_entries(self) -> Locator:
        """The comments in the timeline, and the slim lines of deleted ones."""
        return self.history.locator('.history-event[data-group="comments"]')

    @property
    def timeline(self) -> Locator:
        """Every entry that is shown (the ones under the fold are hidden), newest first."""
        return self.history.locator("[data-history-rows] > li:not([hidden])")

    @property
    def fold(self) -> Locator:
        """The "Show N older entries" / "Show fewer" button of the timeline."""
        return self.history.locator("[data-history-collapse]")

    @property
    def comments_fold(self) -> Locator:
        """The "Show N older comments" / "Show fewer" button of the Comments tab."""
        return self.comments.locator("[data-comments-older]")

    def row(self, number: int) -> Locator:
        return self.rows.filter(has=self.page.locator("[data-row-number]", has_text=f"#{number}"))

    @property
    def detail(self) -> Locator:
        return self.history.locator("[data-history-detail]")

    def open_history(self) -> Dialog:
        self.tab("history").click()
        expect(self.history).to_be_visible()
        return self

    @property
    def comments(self) -> Locator:
        return self.root.locator("[data-comments]")

    @property
    def comment_items(self) -> Locator:
        return self.comments.locator(".comment")

    def open_comments(self) -> Dialog:
        self.tab("comments").click()
        expect(self.comments).to_be_visible()
        return self

    def write_comment(self, text: str) -> None:
        """Type into the box at the bottom and send with the button in the footer."""
        self.comments.locator("[data-comments-input]").fill(text)
        self.comment_send.click()

    def size(self) -> tuple[float, float]:
        box = self.root.locator(".modal__panel").bounding_box()
        assert box is not None
        return box["width"], box["height"]


def echo_pipeline(client: httpx.Client, text: str = "hello from echo") -> dict[str, Any]:
    """A pipeline with one stage whose action runs a Python Code node printing ``text``."""
    pipeline = build_pipeline(client, stages=1, name="Echo flow", stage_name="Echo stage")
    definition = build_definition(client, "Echo", output=None, fail_enabled=True)
    trigger, output = kind_of(client, definition, "trigger"), kind_of(client, definition, "output")
    code = node(
        client,
        definition,
        "code",
        name="echo",
        config={"language": "python", "code": f"print({text!r})"},
    )
    connect(client, definition, trigger, "out", code, "in")
    connect(client, definition, code, "pass", output, "pass")
    connect(client, definition, code, "fail", output, "fail")
    link(client, pipeline, pipeline["stages"][0][1], definition)
    return pipeline


def _started(client: httpx.Client, task: dict[str, Any], asked: dict[str, Any]) -> httpx.Response:
    """Ask the server to start the artifact and return its answer.

    An execution that has just ended says "done" a moment before the engine lets go of its card (the job is released after the end is stored): a start that
    meets that moment is refused as "already being processed" and is asked again until the card is free."""
    refused = "already being processed"
    answers: list[httpx.Response] = []

    def accepted() -> bool:
        answers.append(client.post(f"/api/tasks/{task['id']}/run", json=asked))
        return not (answers[-1].status_code == 409 and refused in answers[-1].text)

    eventually(accepted, True)
    return answers[-1]


def start(client: httpx.Client, task: dict[str, Any], pipeline: dict[str, Any]) -> None:
    """Start the artifact in the pipeline over the API (asked again while the card of the execution before is not yet free, see ``_started``)."""
    answer = _started(client, task, {"pipeline_id": pipeline["id"]})
    assert answer.status_code in (200, 201), answer.text


def executions(client: httpx.Client, task: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = client.get(f"/api/tasks/{task['id']}/executions").json()["items"]
    return items


def wait_executions(client: httpx.Client, task: dict[str, Any], statuses: list[str]) -> None:
    """The statuses of the artifact's executions (newest first) become `statuses` (polls)."""
    Board._eventually(lambda: [e["status"] for e in executions(client, task)], statuses, 15)


# ── flows of an execution ────────────────────────────────────────────


def arrange(client: httpx.Client, graph: dict[str, Any]) -> None:
    """Lay the top-level nodes of a graph out left to right (the builders create them all at 0, 0)."""
    nodes = client.get(graph_url(graph)).json()["nodes"]
    order = ["trigger", "stage", "timer", "code", "http", "pipeline", "complete", "output"]
    line = sorted((n for n in nodes if n["stage_id"] is None), key=lambda n: order.index(n["kind"]))
    x = 40.0
    for n in line:
        wide = {"stage": 400, "code": 290, "output": 0}.get(n["kind"], 240)
        y = 40 if n["kind"] in ("stage", "output", "code") else 110
        client.patch(
            f"{graph_url(graph)}/nodes/{n['id']}", json={"x": x, "y": y}
        ).raise_for_status()
        x += wide


def code_definition(
    client: httpx.Client,
    name: str,
    code: str,
    node_name: str | None = None,
    purpose: str = "pipeline",
) -> dict[str, Any]:
    """An action definition: trigger -> a Python Code node -> Output (On Pass and On Fail). ``purpose``: ``guard`` for the action a
    guard runs (ADR-067)."""
    definition = build_definition(client, name, output=None, fail_enabled=True, purpose=purpose)
    trigger, output = kind_of(client, definition, "trigger"), kind_of(client, definition, "output")
    step = node(
        client,
        definition,
        "code",
        name=node_name or name.lower(),
        config={"language": "python", "code": code},
    )
    connect(client, definition, trigger, "out", step, "in")
    connect(client, definition, step, "pass", output, "pass")
    connect(client, definition, step, "fail", output, "fail")
    arrange(client, definition)
    return definition


def two_stage_pipeline(client: httpx.Client) -> dict[str, Any]:
    """Stage "Build" runs the definition "Compile", stage "Ship" runs "Deliver" (both print a line)."""
    pipeline = build_pipeline(client, stages=2, name="Release flow", stage_name="Stage {}")
    for (stage, action), (stage_name, definition_name) in zip(
        pipeline["stages"], [("Build", "Compile"), ("Ship", "Deliver")], strict=True
    ):
        client.patch(f"{graph_url(pipeline)}/nodes/{stage['id']}", json={"name": stage_name})
        link(
            client,
            pipeline,
            action,
            code_definition(client, definition_name, f"print('{definition_name} done')"),
        )
    arrange(client, pipeline)
    return pipeline


def failing_pipeline(client: httpx.Client) -> dict[str, Any]:
    """One action whose Code node exits with 1; its On Error leads to the end of the stage, so the
    execution still ends "done"."""
    pipeline = build_pipeline(client, stages=1, name="Failing flow", stage_name="Check")
    stage, action = pipeline["stages"][0]
    link(
        client,
        pipeline,
        action,
        code_definition(client, "Verify", "import sys\nprint('broken')\nsys.exit(1)"),
    )
    connect(client, pipeline, action, "error", stage, "end")
    arrange(client, pipeline)
    return pipeline


def unreached_action_pipeline(client: httpx.Client) -> dict[str, Any]:
    """Two stages with one action each: the first action's Code node exits with 1 and its On Error leads nowhere, so the
    run fails there and the second action ("Deliver", a Code action) is never reached."""
    pipeline = build_pipeline(client, stages=2, name="Stopping flow", stage_name="Stage {}")
    for (stage, action), (stage_name, definition) in zip(
        pipeline["stages"],
        [
            ("Check", code_definition(client, "Verify", "import sys\nsys.exit(1)")),
            ("Ship", code_definition(client, "Deliver", "print('delivered')")),
        ],
        strict=True,
    ):
        client.patch(f"{graph_url(pipeline)}/nodes/{stage['id']}", json={"name": stage_name})
        link(client, pipeline, action, definition)
    arrange(client, pipeline)
    return pipeline


def ending_in_failure(client: httpx.Client) -> dict[str, Any]:
    """A pipeline whose action ends in On Fail, so the execution ends ``failed``."""
    pipeline = build_pipeline(client, stages=1, name="Failing build", stage_name="Check")
    definition = build_definition(client, "Fails", output="fail", fail_enabled=True)
    link(client, pipeline, pipeline["stages"][0][1], definition)
    return pipeline


def nested_pipeline(client: httpx.Client) -> tuple[dict[str, Any], dict[str, Any]]:
    """An outer pipeline that calls an inner one (one stage, one Code action). Returns (outer, inner)."""
    inner = build_pipeline(client, stages=1, name="Inner flow", stage_name="Inner stage")
    link(client, inner, inner["stages"][0][1], code_definition(client, "Inner work", "print('in')"))
    outer = build_pipeline(client, stages=1, name="Outer flow", stage_name="Outer stage")
    complete = kind_of(client, outer, "complete")
    call = node(client, outer, "pipeline")
    connect(client, outer, outer["stages"][0][0], "end", call, "in")
    connect(client, outer, call, "out", complete, "in")
    response = client.patch(
        f"{graph_url(outer)}/nodes/{call['id']}", json={"definition_id": inner["id"]}
    )
    assert response.status_code == 200, response.text
    arrange(client, inner)
    arrange(client, outer)
    return outer, inner


def retry_pipeline(client: httpx.Client, marker: str) -> dict[str, Any]:
    """One action that fails the first time it runs and passes the second: its On Error leads back
    to itself. ``marker`` is a path the Code node creates on the first run."""
    pipeline = build_pipeline(client, stages=1, name="Retry flow", stage_name="Flaky stage")
    action = pipeline["stages"][0][1]
    code = (
        "import os, sys\n"
        f"marker = {marker!r}\n"
        "if os.path.exists(marker):\n"
        "    print('second try')\n"
        "else:\n"
        "    open(marker, 'w').close()\n"
        "    print('first try')\n"
        "    sys.exit(1)\n"
    )
    link(client, pipeline, action, code_definition(client, "Flaky", code))
    connect(client, pipeline, action, "error", action, "in")
    arrange(client, pipeline)
    return pipeline


def slow_flow(client: httpx.Client, seconds: int = 4) -> dict[str, Any]:
    """A pipeline whose action first prints, then waits (a timer): a run that stays running a while."""
    pipeline = slow_pipeline(client, seconds=seconds, stage_name="Waiting stage")
    arrange(client, pipeline)
    return pipeline


def execution_of(client: httpx.Client, task: dict[str, Any], number: int = 1) -> dict[str, Any]:
    """The execution of the artifact with this number."""
    return next(e for e in executions(client, task) if e["number"] == number)


def flow_url(base_url: str, task: dict[str, Any], execution: dict[str, Any]) -> str:
    """The page of the flow of an execution."""
    return f"{base_url}/artifacts/{task['number']}/executions/{execution['id']}"


def run_started(
    client: httpx.Client, task: dict[str, Any], pipeline: dict[str, Any], **at: Any
) -> None:
    """Start the artifact (optionally at a stage or an action) and wait until it is no longer running. The start is asked again while the card of the
    execution before is not yet free, as in ``start`` (CI run 47508230019: the second start of a card was refused as "already being processed")."""
    answer = _started(client, task, {"pipeline_id": pipeline["id"], **at})
    assert answer.status_code in (200, 201), answer.text
    Board._eventually(
        lambda: all(e["status"] != "running" for e in executions(client, task)), True, 20
    )


def pick_node(page: Page, kind: str) -> None:
    """Add a node from the open add menu by searching for its kind (the clusters are closed until opened)."""
    page.fill(".ge-add__search", kind)
    page.click(f"[data-add={kind}]")


def add_action(page: Page, stage: int = 0) -> None:
    """Add an action to a stage of the open editor: its "+" opens a menu (Action, Guard), "Action" adds."""
    page.locator("[data-stage-add]").nth(stage).click()
    page.get_by_role("menuitem", name="Action", exact=True).click()


def menu_kinds(page: Page) -> dict[str, list[str]]:
    """The open add menu: each cluster with the names of its KINDS (opens the clusters one after the other). A place held
    for something coming (the Guard) is no kind and is not listed; a cluster that holds only such a place is left out too
    (tests/e2e/test_guard_placeholders.py covers them)."""
    kinds: dict[str, list[str]] = {}
    for group in page.locator("[data-add-list] [data-group]").all():
        name = group.get_attribute("data-group") or ""
        group.click()
        kinds[name] = [
            t.split("\n")[0]
            for t in page.locator("[data-add-list] [data-add] span:first-child").all_inner_texts()
        ]
    return {name: names for name, names in kinds.items() if names}


def choose_agent(page: Page, agent_id: str) -> None:
    """Choose the agent of the open agent node and wait until the window shows the settings drawn for that agent.

    Choosing is not one step: the node is saved, then the agent and its preview (what the node inherits from it) are fetched, and only then
    does the window draw its settings again. Until that redraw it shows the settings of a node without an agent, and the menu of its "Add
    setting" lists none of what the agent supplies (Runtime, Temperature, the prompts); a menu opened in that time stays open with that
    list after the redraw. The version badge is made in the same step as the redraw (agent-inspector.js, ``render``), so it is the sign
    that the redraw happened. Call ``add_setting`` after this, never straight after choosing (the first choice of an agent in the window)."""
    modal = page.locator("#node-modal")
    modal.get_by_label("Agent", exact=True).select_option(agent_id)
    expect(modal.locator("[data-node-version]")).to_have_text(re.compile(r"v\d+"))


def add_setting(page: Page, label: str) -> None:
    """Add an optional setting to the open settings of a node through its "Add setting" menu.

    The menu lists what the settings drawn at the click offer: after a step that draws them again later (``choose_agent``) wait for that first."""
    page.locator("#node-modal").get_by_role(
        "button",
        name=re.compile(
            "^(Add (setting|override)|Einstellung hinzufügen|Überschreibung hinzufügen)$"
        ),
    ).first.click()
    page.get_by_role("menuitem", name=re.compile(f"^{re.escape(label)}")).click()


def failure_setting(page: Page, label: str = "If the node fails") -> Locator:
    """The failure choice of the open node (``label``: how the node words it): an optional setting, added through "Add setting"
    when it is not shown."""
    setting = page.locator("#node-modal").get_by_label(label, exact=True)
    if setting.count() == 0:
        add_setting(page, label)
    return setting


def tip_of(scope: Locator, label: str) -> Locator:
    """The (i) after the label of a field (its button is named "Help": the field is what it is about)."""
    return scope.locator(f'.info-tip[data-about="{label}"]')
