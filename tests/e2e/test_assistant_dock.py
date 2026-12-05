"""In the browser: the assistant panel undocked into a floating window (card 277, ADR-125 addendum).

The header button turns the overlay next to the navigation into a window of a fixed size (28rem x 36rem) inside the application. The
title bar moves it (pointer drag, or the arrow keys with the handle focused: 16 px, Shift 64 px) and it always lies fully inside the
viewport. Docked or floating and the place are in ``sessionStorage`` only, so a reload and a page change keep them, a second tab and a
new browser start docked. Below 640 px there is no undocking (the whole-screen layout applies, the stored state returns when widened).
The chat is the same DOM in both modes: the typed text and the conversation stay.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import httpx
from playwright.sync_api import Page, expect

from tests.agent_support import TOKEN, FakeLlm
from tests.e2e.test_agents import agents_url, api, llm, signed_in
from tests.e2e.test_assistant_chat import INPUT, LOG, PANEL, SLOW, _configure, _open, _say, panel

__all__ = ["agents_url", "api", "llm", "panel", "signed_in"]

HTML = "html"
BUTTON = "[data-assistant-dock-toggle]"
HANDLE = "[data-assistant-handle]"
DOCK_KEY = "oa.assistant.dock"
POS_KEY = "oa.assistant.pos"
SCREENS = Path(
    os.environ.get("OPENARTIFACT_SCREENS", "")
)  # screenshots go outside the repository, only when asked


def _shot(page: Page, name: str) -> None:
    if SCREENS.name:
        SCREENS.mkdir(parents=True, exist_ok=True)
        page.wait_for_timeout(400)
        page.screenshot(path=str(SCREENS / f"{name}.png"))


def _settled(page: Page) -> None:
    """The panel has stopped moving (a slide or the change of an edge has run out)."""
    page.wait_for_function(
        "() => document.querySelector('#assistant-panel').getAnimations().length === 0"
    )


def _box(page: Page) -> dict[str, float]:
    _settled(page)
    box = page.locator(PANEL).bounding_box()
    assert box is not None
    return {"x": box["x"], "y": box["y"], "width": box["width"], "height": box["height"]}


def _inside(page: Page) -> None:
    """The whole window is inside the visible area."""
    size = page.viewport_size
    assert size is not None
    box = _box(page)
    assert box["x"] >= -0.5 and box["y"] >= -0.5, box
    assert box["x"] + box["width"] <= size["width"] + 0.5, (box, size)
    assert box["y"] + box["height"] <= size["height"] + 0.5, (box, size)


def _floating(page: Page) -> bool:
    return page.locator(HTML).get_attribute("data-assistant-dock") == "floating"


def _stored(page: Page, key: str) -> str | None:
    return page.evaluate(f"sessionStorage.getItem('{key}')")  # type: ignore[no-any-return]


def _pos(page: Page) -> dict[str, float]:
    raw = _stored(page, POS_KEY)
    assert raw, "no place stored"
    value = json.loads(raw)
    assert isinstance(value["x"], int | float) and isinstance(value["y"], int | float)
    return {"x": value["x"], "y": value["y"]}


def _undock(page: Page) -> None:
    page.locator(BUTTON).click()
    expect(page.locator(HTML)).to_have_attribute("data-assistant-dock", "floating")


def _drag(page: Page, dx: float, dy: float) -> None:
    handle = page.locator(HANDLE).bounding_box()
    assert handle is not None
    x, y = handle["x"] + 20, handle["y"] + handle["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx / 2, y + dy / 2, steps=4)
    page.mouse.move(x + dx, y + dy, steps=4)
    page.mouse.up()


def _opened(page: Page) -> None:
    """The panel open on this page, the shell and the chat ready."""
    _open(page)
    expect(page.locator(PANEL)).to_be_visible()


def test_the_button_undocks_without_a_jump_and_docks_again_next_to_the_navigation(
    panel: Page,
) -> None:
    page = panel
    _opened(page)
    button = page.locator(BUTTON)
    expect(button).to_have_attribute("aria-pressed", "false")
    expect(button).to_have_attribute("aria-label", "Undock")
    assert page.get_by_role("button", name="Undock").count() == 1
    docked = _box(page)
    sidebar = page.locator(".sidebar").bounding_box()
    assert sidebar
    assert docked["height"] >= 790  # the whole height, as before

    button.click()
    expect(page.locator(HTML)).to_have_attribute("data-assistant-dock", "floating")
    expect(button).to_have_attribute("aria-pressed", "true")
    expect(button).to_have_attribute("aria-label", "Dock")
    expect(button).to_be_focused()  # the focus stays on the toggle
    window = _box(page)
    assert abs(window["x"] - docked["x"]) <= 1 and abs(window["y"] - docked["y"]) <= 1  # no jump
    assert 440 <= window["width"] <= 450 and 570 <= window["height"] <= 580  # 28rem x 36rem
    assert window["x"] >= sidebar["x"] + sidebar["width"] - 1  # the navigation is not covered
    _inside(page)
    assert _stored(page, DOCK_KEY) == "floating"
    assert _pos(page) == {"x": round(window["x"]), "y": round(window["y"])}
    expect(page.locator(HANDLE)).to_have_attribute("tabindex", "0")
    expect(page.locator(HANDLE)).to_have_attribute("aria-label", "Move window")

    button.click()
    expect(page.locator(HTML)).not_to_have_attribute("data-assistant-dock", "floating")
    expect(button).to_have_attribute("aria-pressed", "false")
    expect(button).to_have_attribute("aria-label", "Undock")
    expect(button).to_be_focused()
    back = _box(page)
    assert back["x"] >= sidebar["x"] + sidebar["width"] - 1
    assert 440 <= back["width"] <= 450 and back["height"] >= 790
    assert _stored(page, DOCK_KEY) == "docked"
    expect(page.locator(HANDLE)).not_to_have_attribute("tabindex", "0")


def test_the_conversation_the_typed_text_and_the_scroll_position_stay_when_toggling(
    panel: Page, api: httpx.Client, llm: FakeLlm
) -> None:
    _configure(api, llm, ["list_pipelines"])
    llm.script[:] = []
    page = panel
    _opened(page)
    _say(page, "Keep this\n" + "\n".join(f"line {n}" for n in range(60)))
    expect(page.locator(LOG).locator(".assistant-msg--assistant")).to_contain_text(
        "Answer to: Keep this", timeout=SLOW
    )
    body = page.locator("[data-assistant-body]")
    body.evaluate("e => { e.scrollTop = 120 }")
    page.locator(INPUT).fill("not sent yet")
    marker = page.locator(f"{LOG} li").first
    marker.evaluate(
        "e => { e.dataset.same = 'yes' }"
    )  # the same element after the change: no remount

    _undock(page)
    expect(page.locator(INPUT)).to_have_value("not sent yet")
    assert body.evaluate("e => e.scrollTop") == 120
    expect(marker).to_have_attribute("data-same", "yes")
    expect(page.locator(LOG).locator(".assistant-msg--user")).to_contain_text("Keep this")
    page.locator(BUTTON).click()
    expect(page.locator(HTML)).not_to_have_attribute("data-assistant-dock", "floating")
    expect(page.locator(INPUT)).to_have_value("not sent yet")
    assert body.evaluate("e => e.scrollTop") == 120
    expect(marker).to_have_attribute("data-same", "yes")
    # the conversation goes on in the window
    _undock(page)
    # the page drops a send while it thinks the first run is still active: wait until it knows the run is over
    expect(page.get_by_role("button", name="Send")).to_be_enabled(timeout=SLOW)
    seen: list[str] = []
    page.on(
        "response",
        lambda response: (
            seen.append(f"{response.request.method} {response.url} {response.status}")
            if "/api/assistant/" in response.url
            else None
        ),
    )
    _say(page, "More")
    try:
        expect(page.locator(LOG).locator(".assistant-msg--assistant")).to_have_count(
            2, timeout=SLOW
        )
    except AssertionError:
        # say what the page asked the server and what it answered, so that a failure explains itself
        raise AssertionError(f"the second answer did not come; requests: {seen}") from None


def test_dragging_the_title_bar_moves_the_window_and_keeps_it_inside_the_viewport(
    panel: Page,
) -> None:
    page = panel
    _opened(page)
    _undock(page)
    start = _box(page)
    _drag(page, 120, 90)
    moved = _box(page)
    assert abs(moved["x"] - (start["x"] + 120)) <= 1 and abs(moved["y"] - (start["y"] + 90)) <= 1
    assert _pos(page) == {"x": round(moved["x"]), "y": round(moved["y"])}
    # far past the right and bottom edge: it stops at the edge
    _drag(page, 2000, 2000)
    far = _box(page)
    size = page.viewport_size
    assert size
    assert abs(far["x"] + far["width"] - size["width"]) <= 1
    assert abs(far["y"] + far["height"] - size["height"]) <= 1
    _inside(page)
    # far past the left and top edge
    _drag(page, -3000, -3000)
    near = _box(page)
    assert abs(near["x"]) <= 1 and abs(near["y"]) <= 1
    _inside(page)
    assert _pos(page) == {"x": 0, "y": 0}
    expect(page.locator(PANEL)).to_be_visible()


def test_the_arrow_keys_move_the_focused_handle_by_16_and_with_shift_by_64_px(
    panel: Page,
) -> None:
    page = panel
    _opened(page)
    _undock(page)
    start = _box(page)
    page.locator(HANDLE).focus()
    page.keyboard.press("ArrowRight")
    assert abs(_box(page)["x"] - (start["x"] + 16)) <= 1
    page.keyboard.press("ArrowDown")
    assert abs(_box(page)["y"] - (start["y"] + 16)) <= 1
    page.keyboard.press("Shift+ArrowRight")
    assert abs(_box(page)["x"] - (start["x"] + 80)) <= 1
    page.keyboard.press("Shift+ArrowDown")
    assert abs(_box(page)["y"] - (start["y"] + 80)) <= 1
    page.keyboard.press("ArrowLeft")
    assert abs(_box(page)["x"] - (start["x"] + 64)) <= 1
    page.keyboard.press("ArrowUp")
    assert abs(_box(page)["y"] - (start["y"] + 64)) <= 1
    expect(page.locator(HANDLE)).to_be_focused()
    assert _pos(page) == {"x": round(start["x"] + 64), "y": round(start["y"] + 64)}
    # at the edge it stays inside
    for _ in range(6):
        page.keyboard.press("Shift+ArrowUp")
        page.keyboard.press("Shift+ArrowLeft")
    top = _box(page)
    assert top["x"] >= 0 and top["y"] >= 0
    assert abs(top["y"]) <= 1
    _inside(page)
    # another key moves nothing
    page.keyboard.press("a")
    assert _box(page) == top


def test_a_reload_a_hard_reload_and_another_page_keep_the_window_where_it_is(
    panel: Page, agents_url: str
) -> None:
    page = panel
    _opened(page)
    _undock(page)
    _drag(page, 200, 60)
    placed = _box(page)
    stored = _stored(page, POS_KEY)

    page.reload()
    expect(page.locator(f"{PANEL}[data-ready]")).to_be_attached()
    expect(page.locator(PANEL)).to_be_visible()
    assert _floating(page)
    assert _box(page) == placed
    page.context.new_cdp_session(page).send("Page.reload", {"ignoreCache": True})
    expect(page.locator(f"{PANEL}[data-ready]")).to_be_attached()
    assert _floating(page)
    assert _box(page) == placed
    assert _stored(page, POS_KEY) == stored
    expect(page.locator(BUTTON)).to_have_attribute("aria-pressed", "true")

    page.locator(".sidebar a[href]:not([href='/'])").first.click()
    page.wait_for_load_state()
    expect(page.locator(f"{PANEL}[data-ready]")).to_be_attached()
    expect(page.locator(PANEL)).to_be_visible()
    assert page.url.rstrip("/") != agents_url.rstrip("/")
    assert _floating(page)
    assert _box(page) == placed


def test_the_state_is_set_before_the_first_paint(panel: Page, agents_url: str) -> None:
    page = panel
    _opened(page)
    _undock(page)
    _drag(page, 90, 40)
    placed = _box(page)
    # the first thing the page shows already has the window at its place: read at DOMContentLoaded, before the module scripts have run
    page.add_init_script(
        """
        document.addEventListener('readystatechange', () => {
          if (document.readyState === 'interactive' && !window.__first) {
            const panel = document.querySelector('#assistant-panel');
            const r = panel.getBoundingClientRect();
            window.__first = { dock: document.documentElement.dataset.assistantDock, x: r.left, y: r.top };
          }
        });
        """
    )
    page.reload()
    expect(page.locator(f"{PANEL}[data-ready]")).to_be_attached()
    first = page.evaluate("window.__first")
    assert first["dock"] == "floating"
    assert abs(first["x"] - placed["x"]) <= 1 and abs(first["y"] - placed["y"]) <= 1


def test_a_new_browser_and_a_second_tab_start_docked_and_closed_and_nothing_goes_to_local_storage(
    panel: Page, agents_url: str
) -> None:
    page = panel
    _opened(page)
    _undock(page)
    _drag(page, 80, 80)
    assert _floating(page)
    # nothing of this is in localStorage
    keys = page.evaluate("Object.keys(localStorage)")
    assert not [k for k in keys if "assistant" in k], keys

    # a second tab: its own sessionStorage
    tab = page.context.new_page()
    tab.goto(agents_url)
    expect(tab.locator(f"{PANEL}[data-ready]")).to_be_attached()
    expect(tab.locator(PANEL)).to_be_hidden()
    assert not _floating(tab)
    assert _stored(tab, DOCK_KEY) is None and _stored(tab, POS_KEY) is None
    tab.locator("[data-panel-toggle='assistant']").click()
    expect(tab.locator(PANEL)).to_be_visible()
    docked = _box(tab)
    assert docked["height"] >= 790  # docked there, the first tab is still floating
    assert _floating(page)
    tab.close()

    # a new browser (a new context: no cookies, no storage)
    other = page.context.browser.new_context(viewport={"width": 1280, "height": 800})  # type: ignore[union-attr]
    fresh = other.new_page()
    fresh.goto(f"{agents_url}/login")
    fresh.fill("#token", TOKEN)
    fresh.click("button[type=submit]")
    expect(fresh.locator(".lane")).to_have_count(3)
    expect(fresh.locator(f"{PANEL}[data-ready]")).to_be_attached()
    expect(fresh.locator(PANEL)).to_be_hidden()
    assert not _floating(fresh)
    assert _stored(fresh, DOCK_KEY) is None and _stored(fresh, POS_KEY) is None
    other.close()


def test_a_resize_pulls_the_window_back_inside_and_widening_brings_it_back(
    panel: Page,
) -> None:
    page = panel
    _opened(page)
    _undock(page)
    _drag(page, 600, 100)
    placed = _box(page)
    stored = _stored(page, POS_KEY)
    page.set_viewport_size({"width": 800, "height": 500})
    _inside(page)
    small = _box(page)
    assert small["x"] < placed["x"]
    assert small["height"] <= 500 - 2 * 16 + 1  # never larger than the viewport minus the margin
    page.set_viewport_size({"width": 700, "height": 420})
    _inside(page)
    page.set_viewport_size({"width": 1280, "height": 800})
    _inside(page)
    assert _box(page) == placed  # the place the user chose comes back
    assert _stored(page, POS_KEY) == stored


def test_a_load_with_a_stale_or_broken_place_is_inside_the_viewport(panel: Page) -> None:
    page = panel
    _opened(page)
    _undock(page)
    for raw in ('{"x": 99999, "y": 99999}', '{"x": -500, "y": -500}', "garbage", '{"x": "a"}'):
        page.evaluate(f"sessionStorage.setItem('{POS_KEY}', {json.dumps(raw)})")
        page.reload()
        expect(page.locator(f"{PANEL}[data-ready]")).to_be_attached()
        expect(page.locator(PANEL)).to_be_visible()
        assert _floating(page)
        _inside(page)
        # the default place of a window without a usable value is next to the navigation, not over it
        if raw in ("garbage", '{"x": "a"}'):
            sidebar = page.locator(".sidebar").bounding_box()
            assert sidebar
            assert _box(page)["x"] >= sidebar["x"] + sidebar["width"] - 1


def test_below_640_px_there_is_no_undocking_and_the_stored_state_comes_back_when_widened(
    panel: Page,
) -> None:
    page = panel
    _opened(page)
    _undock(page)
    _drag(page, 150, 50)
    placed = _box(page)
    stored = _stored(page, POS_KEY)

    page.set_viewport_size({"width": 600, "height": 800})
    expect(page.locator(BUTTON)).to_be_hidden()
    narrow = _box(page)
    assert (
        narrow["x"] == 0 and narrow["width"] == 600 and narrow["height"] >= 799
    )  # the whole screen
    expect(page.locator(HANDLE)).not_to_have_attribute("tabindex", "0")
    assert _stored(page, DOCK_KEY) == "floating" and _stored(page, POS_KEY) == stored
    # a phone from the start: no button either
    page.set_viewport_size({"width": 390, "height": 844})
    expect(page.locator(BUTTON)).to_be_hidden()
    assert _box(page)["width"] == 390

    page.set_viewport_size({"width": 1280, "height": 800})
    expect(page.locator(BUTTON)).to_be_visible()
    assert _box(page) == placed
    assert _stored(page, POS_KEY) == stored
    expect(page.locator(HANDLE)).to_have_attribute("tabindex", "0")
    # a reload at phone width shows the whole screen and still keeps the state
    page.set_viewport_size({"width": 500, "height": 800})
    page.reload()
    expect(page.locator(f"{PANEL}[data-ready]")).to_be_attached()
    assert _box(page)["width"] == 500
    page.set_viewport_size({"width": 1280, "height": 800})
    assert _box(page) == placed


def test_the_page_behind_the_window_stays_usable_and_nothing_is_dimmed_or_locked(
    panel: Page,
) -> None:
    page = panel
    _opened(page)
    _undock(page)
    window = _box(page)
    # the page is not locked: scrolling and clicking outside the window work, the window stays
    assert page.evaluate("getComputedStyle(document.documentElement).overflow") != "hidden"
    assert page.evaluate("getComputedStyle(document.body).overflow") != "hidden"
    point = {"x": 1260, "y": 700}
    assert not (window["x"] <= point["x"] <= window["x"] + window["width"])
    owner = page.evaluate(
        "p => document.elementFromPoint(p.x, p.y).closest('#assistant-panel') !== null", point
    )
    assert owner is False
    before = page.locator(HTML).get_attribute("data-theme")
    page.locator("[data-theme-toggle]").click()
    expect(page.locator(HTML)).not_to_have_attribute("data-theme", before or "")
    expect(page.locator(PANEL)).to_be_visible()
    # no focus trap: Tab goes on past the last control of the window into the page
    page.locator(f"{PANEL} {BUTTON}").focus()
    for _ in range(12):
        page.keyboard.press("Tab")
    assert page.evaluate("document.activeElement.closest('#assistant-panel') === null")
    # Escape closes only when the focus is inside, as before
    page.locator(f"{PANEL} {BUTTON}").focus()
    page.keyboard.press("Escape")
    expect(page.locator(PANEL)).to_be_hidden()
    assert _floating(page)  # closing keeps the window state


def test_a_floating_window_is_under_a_real_dialog(panel: Page) -> None:
    page = panel
    _opened(page)
    _undock(page)
    window = _box(page)
    page.evaluate(
        """() => {
          const d = document.createElement('dialog');
          d.id = 'probe-dialog';
          d.style.cssText = 'padding:0;border:0';
          d.innerHTML = '<div style="width:100vw;height:100vh"></div>';
          document.body.appendChild(d);
          d.showModal();
        }"""
    )
    top = page.evaluate(
        "p => document.elementFromPoint(p.x, p.y).closest('#assistant-panel') === null",
        {"x": window["x"] + 100, "y": window["y"] + 100},
    )
    assert top is True
    page.evaluate("document.getElementById('probe-dialog').remove()")


def test_screens_of_the_two_modes_in_both_themes(
    panel: Page, api: httpx.Client, llm: FakeLlm
) -> None:
    if not SCREENS.name:
        return
    _configure(api, llm, ["list_pipelines"])
    llm.script[:] = []
    page = panel
    _opened(page)
    _say(page, "Show the window")
    expect(page.locator(LOG).locator(".assistant-msg--assistant")).to_contain_text(
        "Answer to: Show the window", timeout=SLOW
    )
    for theme in ("light", "dark"):
        page.emulate_media(color_scheme=theme)
        page.evaluate(f"document.documentElement.setAttribute('data-theme', '{theme}')")
        if _floating(page):
            page.locator(BUTTON).click()
        _shot(page, f"docked-{theme}")
        page.locator(BUTTON).click()
        _drag(page, 180, 70)
        _shot(page, f"floating-{theme}")


def _background(page: Page) -> str:
    return page.evaluate(  # type: ignore[no-any-return]
        "() => getComputedStyle(document.querySelector('#assistant-panel')).backgroundColor"
    )


def test_the_window_has_the_same_background_at_rest_while_dragging_and_after_the_drop(
    panel: Page,
) -> None:
    page = panel
    _opened(page)
    _undock(page)
    _settled(page)
    resting = _background(page)
    handle = page.locator(HANDLE).bounding_box()
    assert handle is not None
    x, y = handle["x"] + 20, handle["y"] + handle["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 80, y + 30, steps=4)
    expect(page.locator(PANEL)).to_have_class(re.compile(r"assistant-panel--moving"))
    assert _background(page) == resting
    page.mouse.up()
    _settled(page)
    assert _background(page) == resting


def test_after_a_page_change_dragging_the_window_shows_no_focus_ring_on_the_title(
    panel: Page,
) -> None:
    page = panel
    _opened(page)
    _undock(page)
    _drag(page, 120, 40)
    page.locator(".sidebar a[href]:not([href='/'])").first.click()
    page.wait_for_load_state()
    expect(page.locator(f"{PANEL}[data-ready]")).to_be_attached()
    expect(page.locator(PANEL)).to_be_visible()
    _drag(page, -60, 30)
    state = page.evaluate(
        """() => {
          const h = document.querySelector('[data-assistant-handle]');
          return { visible: h.matches(':focus-visible'), outline: getComputedStyle(h).outlineStyle };
        }"""
    )
    assert state == {"visible": False, "outline": "none"}
    # the keyboard still works on the handle after the mouse moved it
    before = _box(page)
    page.keyboard.press("ArrowRight")
    assert _box(page)["x"] == before["x"] + 16
