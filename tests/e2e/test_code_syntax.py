"""The code field of a node in the editor: it grows with its lines and its window with its longest line, it has line numbers, Tab indents and Escape then Tab
leaves it, and the button *Check syntax* shows a problem as a note under the field and an underline on its position.

The server has a runner of its own, a stand-in in this process that speaks the runner's protocol on a socket and runs the checker's fixed program the way the
container does (the real container is tested in ``tests/sandbox``)."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import tempfile
import threading
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import Locator, Page, expect

from openartifact.runtime.protocol import JobOutcome, JobRequest, StreamOutput
from tests.e2e.conftest import _serve
from tests.e2e.helpers import pick_node

BROKEN = "import json\nvalue = json.loads('1')\nif value == 1\n    print(value)\n"


def _run_program(request: JobRequest) -> JobOutcome:
    """What the container does for a job of the code kind: the program is ``script.py`` of a private directory that holds ``context.json``."""
    with tempfile.TemporaryDirectory() as folder:
        Path(folder, "script.py").write_text(request.code, encoding="utf-8")
        Path(folder, "context.json").write_text(request.context_json or "", encoding="utf-8")
        done = subprocess.run(
            [sys.executable, "-I", "script.py"],
            cwd=folder,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    return JobOutcome(
        exit_code=done.returncode,
        stdout=StreamOutput(head=done.stdout, tail=done.stdout),
        stderr=StreamOutput(head=done.stderr, tail=done.stderr),
    )


async def _answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        line = await reader.readline()
        outcome = await asyncio.to_thread(_run_program, JobRequest.model_validate_json(line))
        writer.write(outcome.model_dump_json().encode("utf-8") + b"\n")
        await writer.drain()
    finally:
        writer.close()


@pytest.fixture(scope="module")
def runner_socket(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """A runner that answers jobs on a Unix socket for the length of the module."""
    socket = tmp_path_factory.mktemp("runner") / "runner.sock"
    loop = asyncio.new_event_loop()
    started = threading.Event()

    def serve() -> None:
        asyncio.set_event_loop(loop)
        server = loop.run_until_complete(asyncio.start_unix_server(_answer, path=str(socket)))
        started.set()
        loop.run_forever()
        server.close()
        loop.run_until_complete(server.wait_closed())
        loop.run_until_complete(loop.shutdown_asyncgens())
        loop.run_until_complete(loop.shutdown_default_executor())
        loop.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    assert started.wait(10)
    yield socket
    loop.call_soon_threadsafe(loop.stop)
    thread.join(10)


@pytest.fixture(scope="module")
def code_url(tmp_path_factory: pytest.TempPathFactory, runner_socket: Path) -> Iterator[str]:
    """The application with the sandbox runtime, the runner above and no access token."""
    yield from _serve(
        tmp_path_factory.mktemp("data-syntax"),
        code_runtime="sandbox",
        code_runner_socket=str(runner_socket),
    )


@pytest.fixture
def api(code_url: str) -> Iterator[httpx.Client]:
    """REST client of that server; every test makes its own actions."""
    with httpx.Client(base_url=code_url, verify=False) as client:
        for kind in ("actions",):
            for item in client.get(f"/api/{kind}").json():
                client.delete(f"/api/{kind}/{item['id']}")
        yield client


def _open(page: Page, code_url: str, api: httpx.Client, kind: str = "code") -> Locator:
    """A new action with one node of ``kind``, its settings open; returns the node's dialog."""
    definition = api.post("/api/actions", json={"name": "Syntax"}).json()
    page.goto(f"{code_url}/actions/{definition['slug']}")
    expect(page.locator(".ge-node--output")).to_be_visible()
    page.click("[data-add-menu]")
    pick_node(page, kind)
    page.locator(f".ge-node--{kind}").dblclick(position={"x": 30, "y": 5})
    dialog = page.locator("#node-modal")
    expect(dialog.get_by_label("Code", exact=True)).to_be_visible()
    return dialog


def test_the_code_field_grows_with_its_lines_and_the_window_with_its_longest_line(
    page: Page, code_url: str, api: httpx.Client
) -> None:
    page.set_viewport_size({"width": 1500, "height": 1900})
    dialog = _open(page, code_url, api)
    code = dialog.get_by_label("Code", exact=True)
    short = code.evaluate(
        "el => ({rows: el.rows, height: el.clientHeight, panel: el.closest('.modal__panel').offsetWidth})"
    )
    assert short["rows"] == 10  # the least, however short its text

    lines = [f"echo line {n}" for n in range(1, 61)]
    lines[29] = (
        "echo " + "long-argument-" * 4 + "end"
    )  # 64 characters: more than the column holds at the least width of the window
    code.fill("\n".join(lines))
    code.blur()
    code = dialog.get_by_label("Code", exact=True)  # the panel is drawn again with what was saved
    expect(code).to_have_attribute("rows", "60")
    long = code.evaluate(
        "el => ({rows: el.rows, scrollsDown: el.scrollHeight > el.clientHeight + 1, scrollsSideways: el.scrollWidth > el.clientWidth + 1,"
        " height: el.clientHeight, panel: el.closest('.modal__panel').offsetWidth, room: document.documentElement.clientWidth})"
    )
    assert long["rows"] == 60
    assert not long["scrollsDown"], "all 60 lines are in view: nothing is cut off"
    assert not long["scrollsSideways"], f"the longest line fits: no bar below the text {long}"
    assert long["height"] > short["height"] * 4
    assert (
        long["panel"] > short["panel"]
    )  # the window grew with the line (up to what a wide dialog may be)
    assert long["panel"] <= long["room"]
    numbers = dialog.locator(".code-field__gutter")
    expect(numbers).to_have_text(" ".join(str(n) for n in range(1, 61)))
    assert (
        numbers.evaluate("el => el.scrollHeight - el.clientHeight") <= 2
    )  # the numbers are as tall as the text


def test_a_field_with_more_lines_than_the_window_allows_scrolls_and_keeps_its_numbers_beside_the_text(
    page: Page, code_url: str, api: httpx.Client
) -> None:
    page.set_viewport_size({"width": 1400, "height": 700})
    dialog = _open(page, code_url, api)
    code = dialog.get_by_label("Code", exact=True)
    code.fill("\n".join(f"echo {n}" for n in range(1, 201)))
    code.blur()
    code = dialog.get_by_label("Code", exact=True)
    rows = int(code.get_attribute("rows") or 0)
    assert 10 <= rows < 200  # a share of the window, then it scrolls inside
    code.evaluate(
        "el => { el.scrollTop = el.scrollHeight; el.dispatchEvent(new Event('scroll')); }"
    )
    gutter = dialog.locator(".code-field__gutter")
    scrolled = code.evaluate("el => el.scrollTop")
    assert scrolled > 0
    # the numbers moved up by as much as the text
    assert (
        gutter.locator(".code-field__numbers").evaluate(
            "el => new DOMMatrix(getComputedStyle(el).transform).m42"
        )
        == -scrolled
    )


def test_check_syntax_shows_the_problem_as_a_note_and_an_underline_and_a_fixed_text_as_clean(
    page: Page, code_url: str, api: httpx.Client
) -> None:
    dialog = _open(page, code_url, api)
    dialog.get_by_label("Language").select_option("python")
    code = dialog.get_by_label("Code", exact=True)
    code.fill(BROKEN)
    code.blur()
    code = dialog.get_by_label("Code", exact=True)
    note = dialog.locator(".code-field__note")
    expect(note).to_be_hidden()
    dialog.get_by_role("button", name="Check syntax").click()
    expect(note).to_have_text("Line 3, column 14: expected ':'")
    assert note.get_attribute("data-level") == "error"
    expect(
        note.locator("svg")
    ).to_be_visible()  # an icon beside the text: the colour is never the only sign
    mark = dialog.locator(".code-field__mark")
    expect(mark).to_have_count(1)
    assert mark.evaluate("el => getComputedStyle(el).textDecorationLine") == "underline"
    assert mark.evaluate("el => getComputedStyle(el).textDecorationStyle") == "wavy"
    # the underline lies on line 3: the layer behind the text is as tall per line as the text and its mark is where the text's third line is
    line = code.evaluate("el => Number.parseFloat(getComputedStyle(el).lineHeight)")
    box = mark.bounding_box()
    area = code.bounding_box()
    assert box is not None
    assert area is not None
    assert area["y"] + 2.5 * line < box["y"] + box["height"] / 2 < area["y"] + 3.5 * line

    code.fill(
        BROKEN.replace("== 1\n", "== 1:\n")
    )  # typing: the underline goes, the note stays and is marked as old
    expect(mark).to_have_count(0)
    expect(note).to_have_class("code-field__note is-stale")
    dialog.get_by_role("button", name="Check syntax").click()
    expect(note).to_have_text("No syntax problems")
    assert note.get_attribute("data-level") == "ok"
    expect(mark).to_have_count(0)


def test_the_underline_is_visible_in_the_dark_and_the_light_theme(
    page: Page, code_url: str, api: httpx.Client
) -> None:
    dialog = _open(page, code_url, api)
    dialog.get_by_label("Language").select_option("python")
    code = dialog.get_by_label("Code", exact=True)
    code.fill("x = (\n")
    dialog.get_by_role("button", name="Check syntax").click()
    mark = dialog.locator(".code-field__mark")
    expect(mark).to_have_count(1)
    colours = {}
    for scheme in ("light", "dark"):
        page.emulate_media(color_scheme=scheme)
        expect(page.locator("html")).to_have_attribute("data-theme", scheme)
        colours[scheme] = mark.evaluate("el => getComputedStyle(el).textDecorationColor")
        assert colours[scheme] != "rgba(0, 0, 0, 0)"
        background = dialog.locator(".code-field").evaluate(
            "el => getComputedStyle(el).backgroundColor"
        )
        assert colours[scheme] != background
    assert colours["light"] != colours["dark"], "the colour follows the theme"


def test_the_checker_follows_the_language_of_the_node(
    page: Page, code_url: str, api: httpx.Client
) -> None:
    dialog = _open(page, code_url, api)
    code = dialog.get_by_label("Code", exact=True)
    code.fill("echo one\nif true; then\n  echo two\n")
    code.blur()
    dialog.get_by_role("button", name="Check syntax").click()  # the default language is sh
    note = dialog.locator(".code-field__note")
    expect(note).to_contain_text("Line 4: Syntax error: end of file unexpected")
    expect(dialog.locator(".code-field__mark")).to_have_count(1)
    dialog.get_by_label("Language").select_option("python")
    dialog.get_by_role("button", name="Check syntax").click()
    expect(dialog.locator(".code-field__note")).to_contain_text("Line 1")  # `echo one` is no Python


def test_tab_indents_four_spaces_in_python_and_a_tab_in_shell_and_escape_then_tab_leaves_the_field(
    page: Page, code_url: str, api: httpx.Client
) -> None:
    dialog = _open(page, code_url, api)
    code = dialog.get_by_label("Code", exact=True)
    code.click()
    page.keyboard.type("if true; then")
    page.keyboard.press("Tab")
    assert code.input_value() == "if true; then\t"  # shell: a tab character
    expect(code).to_be_focused()
    code.blur()
    dialog.get_by_label("Language").select_option("python")
    code = dialog.get_by_label("Code", exact=True)
    code.click()
    code.press("Control+End")
    page.keyboard.press("Tab")
    assert code.input_value() == "if true; then\t    "  # python: four spaces
    page.keyboard.press("Escape")
    page.keyboard.press("Tab")
    expect(code).not_to_be_focused()
    expect(
        dialog.get_by_role("button", name="Check syntax")
    ).to_be_focused()  # the next stop: nothing traps the keyboard
    expect(dialog).to_be_visible()  # the first Escape only let the Tab leave


def test_a_code_node_that_is_always_python_checks_as_python(
    page: Page, code_url: str, api: httpx.Client
) -> None:
    definition = api.post("/api/actions", json={"name": "Always Python"}).json()
    page.goto(f"{code_url}/actions/{definition['slug']}")
    expect(page.locator(".ge-node--output")).to_be_visible()
    page.click("[data-add-menu]")
    pick_node(page, "script")
    page.locator(".ge-node--script").dblclick(position={"x": 30, "y": 5})
    dialog = page.locator("#node-modal")
    code = dialog.get_by_label("Code", exact=True)
    code.fill(BROKEN)
    dialog.get_by_role("button", name="Check syntax").click()
    expect(dialog.locator(".code-field__note")).to_have_text("Line 3, column 14: expected ':'")


def test_a_code_field_without_a_language_has_no_check_but_the_same_look(
    page: Page, code_url: str, api: httpx.Client
) -> None:
    definition = api.post("/api/actions", json={"name": "Query"}).json()
    page.goto(f"{code_url}/actions/{definition['slug']}")
    expect(page.locator(".ge-node--output")).to_be_visible()
    page.click("[data-add-menu]")
    pick_node(page, "postgres")
    page.locator(".ge-node--postgres").dblclick(position={"x": 30, "y": 5})
    dialog = page.locator("#node-modal")
    expect(dialog.locator(".code-field")).to_have_count(1)
    expect(dialog.locator(".code-field__gutter")).to_have_text("1")
    expect(dialog.get_by_role("button", name="Check syntax")).to_have_count(0)
