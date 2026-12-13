"""The guard editor as a form manifest and the attach dialog (ADR-062, ADR-060): the add popup has "New guard" as the
primary button and "Attach guard" next to it, the attach dialog is a combobox that narrows as you type and offers only the
guards not attached yet, the editor lays its manifest out in two columns on a wide window and one on a narrow one, folds
the advanced fields, marks what breaks a limit and no longer shows "Can watch" (the data stays)."""

from __future__ import annotations

import re
from typing import Any, cast

import httpx
from playwright.sync_api import Locator, Page, expect

from tests.e2e.test_guards import _attach, _guard, _open, _pipeline, _popup, _window

INTERVAL = {"type": "interval", "every_seconds": 60, "for_seconds": 0, "cooldown_seconds": 600}
IDLE = {
    "type": "group",
    "mode": "all",
    "items": [{"type": "condition", "field": "idle", "op": "at_least", "value": 900}],
}


def _box(el: Locator) -> dict[str, float]:
    box = el.bounding_box()
    assert box is not None
    return cast(dict[str, float], box)


def _settled(page: Page, *locators: Locator) -> list[dict[str, float]]:
    """The boxes of the locators once they stand still: the window scales in when it opens, and boxes read while it moves
    differ by a few pixels between two elements."""
    last: list[dict[str, float]] = []
    for _ in range(60):
        now = [_box(el) for el in locators]
        if now == last:
            return now
        last = now
        page.wait_for_timeout(50)
    return last


def _open_editor(page: Page, base_url: str, guard: dict[str, Any]) -> Locator:
    page.goto(f"{base_url}/guards?open={guard['id']}")
    return cast(Locator, _window(page))


# ── the add popup and the attach dialog ──────────────────────────────


def test_the_attach_dialog_narrows_as_you_type_and_offers_only_guards_not_attached_here(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline = _pipeline(api)
    stage = pipeline["stage"]["id"]
    _guard(api, "Health guard")
    _guard(api, "Health agent", trigger=INTERVAL, when=IDLE)
    _guard(api, "Stall guard", description="Watches the health of a long run")
    _attach(api, _guard(api, "Round guard"), pipeline, "stage", stage)
    _open(page, base_url, f"/pipelines/{pipeline['slug']}")
    page.locator("[data-stage-add]").click()
    page.get_by_role("menuitem", name="Guard").click()
    popup = _popup(page)
    expect(popup.get_by_role("button", name="New guard")).to_have_class(
        re.compile("button--primary")
    )
    popup.get_by_role("button", name="Attach guard").click()

    dialog = page.locator("#guard-attach-modal")
    expect(dialog.locator(".modal__title")).to_have_text("Attach guard")
    box = dialog.get_by_role("combobox", name="Guard")
    attach = dialog.get_by_role("button", name="Attach", exact=True)
    expect(box).to_be_focused()
    expect(attach).to_be_disabled()  # nothing chosen yet
    names = dialog.locator(".combobox__name")

    box.fill("hea")
    expect(box).to_have_attribute("aria-expanded", "true")
    expect(names).to_have_text(
        ["Health agent", "Health guard", "Stall guard"]
    )  # names first, then "health" in a text
    box.fill("health a")
    expect(names).to_have_text(["Health agent"])
    expect(dialog.locator(".combobox__description").first).to_contain_text("Every 1 minute")
    box.fill("round guard")
    expect(dialog.locator(".combobox__empty")).to_have_text(
        "No guard matches."
    )  # it hangs here already
    box.fill("")
    expect(names).to_have_text(["Health agent", "Health guard", "Stall guard"])

    box.fill("health g")
    page.keyboard.press("ArrowDown")  # the highlight leaves the first option
    page.keyboard.press("ArrowUp")
    expect(box).to_have_attribute("aria-activedescendant", re.compile("combobox-.*-option-0"))
    page.keyboard.press("Enter")  # takes it, the form is not submitted
    expect(box).to_have_value("Health guard")
    expect(box).to_have_attribute("aria-expanded", "false")
    expect(dialog).to_be_visible()
    expect(attach).to_be_enabled()
    box.fill("Health")  # typing again clears the choice
    expect(attach).to_be_disabled()
    box.fill("")
    page.keyboard.press("ArrowDown")
    expect(names.first).to_be_visible()
    page.keyboard.press("Escape")  # the list only
    expect(dialog.locator(".combobox__list")).to_be_hidden()
    expect(dialog).to_be_visible()

    box.fill("health a")
    page.keyboard.press("Enter")
    attach.click()
    expect(dialog).to_be_hidden()
    popup = _popup(page)  # back in the popup, now with the guard under "Attached here"
    expect(popup.locator(".gd-attached__name")).to_have_text(["Health agent", "Round guard"])
    expect(page.locator(".ge-stage__header [data-guard-shield]")).to_have_attribute(
        "title", "2 guards configured"
    )
    [place] = [a for a in api.get("/api/guard-attachments").json() if a["name"] == "Health agent"]
    assert (place["scope_type"], place["scope_id"]) == ("stage", stage)


def test_a_guard_is_offered_to_the_attach_dialog_only_while_it_hangs_nowhere_on_that_scope(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline = _pipeline(api)
    guard = _guard(api, "Only one")
    _attach(api, guard, pipeline, "pipeline", pipeline["id"])
    _open(page, base_url, f"/pipelines/{pipeline['slug']}")
    page.locator("[data-stage-add]").click()
    page.get_by_role("menuitem", name="Guard").click()
    popup = _popup(page)  # on the stage it is still free ...
    expect(popup.get_by_role("button", name="Attach guard")).not_to_have_attribute(
        "aria-disabled", "true"
    )
    popup.get_by_role("button", name="Attach guard").click()
    dialog = page.locator("#guard-attach-modal")
    dialog.get_by_role("combobox", name="Guard").fill("only")
    expect(dialog.locator(".combobox__name")).to_have_text(["Only one"])
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog).to_be_hidden()
    page.keyboard.press("Escape")
    # ... and from the pipeline's own popup it is attached, so there is nothing to attach
    page.click("[data-add-menu]")
    page.locator('.ge-add__group[data-group="Structure"]').click()
    page.locator("[data-placeholder=guard]").click()
    popup = _popup(page)
    expect(popup.get_by_role("button", name="Attach guard")).to_have_attribute(
        "aria-disabled", "true"
    )
    expect(popup).to_contain_text("No other guard to attach.")


# ── the guard editor drawn from its manifest ─────────────────────────


def test_the_guard_editor_has_two_columns_on_a_wide_window_one_on_a_narrow_one_and_is_no_endless_column(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    guard = _guard(api, "Stall guard", trigger=INTERVAL, when=IDLE)
    page.set_viewport_size({"width": 1280, "height": 800})
    window = _open_editor(page, base_url, guard)
    trigger, then = (window.locator(f"[data-section={k}]") for k in ("trigger", "then"))
    condition = window.locator("[data-section=condition]")
    escalation, logic = (window.locator(f"[data-section={k}]") for k in ("escalation", "logic"))
    t, th, c = _settled(page, trigger, then, condition)
    assert t["x"] < th["x"] and abs(t["y"] - th["y"]) < 2, "trigger and consequence side by side"
    assert c["width"] > t["width"] * 1.8, "the rule builder has the whole width"
    e, lg = _box(escalation), _box(logic)
    assert e["x"] < lg["x"] and abs(e["y"] - lg["y"]) < 2
    panel = _box(window.locator(".modal__panel"))
    assert panel["width"] < 900, f"content-sized, not the 64 rem cap: {panel['width']:.0f} px"
    assert panel["height"] <= 800 - 32, (
        f"fits the window without an endless scroll: {panel['height']:.0f} px"
    )
    assert window.evaluate("el => el.scrollHeight <= el.clientHeight + 1"), (
        "the overlay does not scroll"
    )
    row = window.locator(".rb-row")  # a condition at this width stays on one line
    assert row.evaluate(
        """el => {
            const middles = [...el.children].map(c => { const r = c.getBoundingClientRect(); return r.top + r.height / 2; });
            return Math.max(...middles) - Math.min(...middles) < 3;
        }"""
    )

    page.set_viewport_size({"width": 360, "height": 700})
    page.wait_for_timeout(100)
    t, th = _box(trigger), _box(then)
    assert abs(t["x"] - th["x"]) < 2 and th["y"] > t["y"] + t["height"] - 1, (
        "one column below the breakpoint"
    )
    assert window.evaluate("el => el.scrollWidth <= el.clientWidth + 1"), (
        "no horizontal scrolling at 360 px"
    )


def test_the_advanced_fields_are_folded_until_asked_for_and_an_edit_of_one_is_saved(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    guard = _guard(api, "Stall guard", trigger=INTERVAL, when=IDLE)
    window = _open_editor(page, base_url, guard)
    held = window.get_by_label("Held for (seconds)")
    expect(window.get_by_label("Check every (seconds)")).to_have_value("60")
    expect(held).to_have_count(0)  # advanced: folded
    more = window.get_by_role("button", name="More options")
    expect(more).to_have_attribute("aria-expanded", "false")
    more.click()
    expect(held).to_have_value("0")
    expect(window.get_by_label("Quiet after firing (seconds)")).to_have_value("600")
    expect(window.get_by_role("button", name="Fewer options")).to_have_attribute(
        "aria-expanded", "true"
    )
    held.fill("30")
    window.locator("[data-submit]").click()
    expect(window).to_be_hidden()
    stored = api.get(f"/api/guards/{guard['id']}").json()
    assert stored["trigger"] == {**INTERVAL, "for_seconds": 30}
    window = _open_editor(page, base_url, guard)
    expect(window.get_by_label("Held for (seconds)")).to_have_count(
        0
    )  # folded again on every opening
    window.get_by_role("button", name="Cancel").click()


def test_the_setting_firing_is_every_time_until_it_is_set_to_the_first_time_only_and_is_saved(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """ADR-110 addendum: the guard form has a select *Firing* (a guard that was made before it fires every time, as it always did); setting it
    to *First time only* is saved with the definition."""
    guard = _guard(api, "Once guard", trigger=INTERVAL, when=IDLE)
    window = _open_editor(page, base_url, guard)
    firing = window.locator("[data-field-key=fire]")
    expect(firing).to_have_value("every")
    firing.select_option("once")
    window.locator("[data-submit]").click()
    expect(window).to_be_hidden()
    assert api.get(f"/api/guards/{guard['id']}").json()["fire"] == "once"
    window = _open_editor(page, base_url, guard)
    expect(window.locator("[data-field-key=fire]")).to_have_value("once")
    window.get_by_role("button", name="Cancel").click()


def test_the_trigger_kind_decides_which_fields_are_there_and_a_missing_event_is_marked_at_its_field(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    guard = _guard(api, "Loop watch")  # an event trigger: entered
    window = _open_editor(page, base_url, guard)
    events = window.locator("[data-section=trigger] .rb-chip")
    expect(events).to_have_count(5)
    expect(window.get_by_label("Check every (seconds)")).to_have_count(0)
    window.get_by_role("button", name="Every few seconds").click()
    expect(events).to_have_count(0)
    expect(window.get_by_label("Check every (seconds)")).to_have_value("60")  # the kind's defaults
    window.get_by_role("button", name="On an event").click()
    expect(events).to_have_count(5)
    for chip in events.all():  # none chosen: the field says so and nothing is saved
        if chip.locator("input").is_checked():
            chip.click()
    window.locator("[data-submit]").click()
    expect(window.locator("[data-error-for='trigger.events']")).to_have_text("Fill this in")
    expect(window.locator("[data-form-error]")).to_have_text("Choose at least one event.")
    assert api.get(f"/api/guards/{guard['id']}").json()["trigger"]["events"] == ["enter"]
    window.get_by_role("checkbox", name="Left").check()
    window.get_by_role("button", name="Every few seconds").click()
    window.locator("[data-submit]").click()
    expect(window).to_be_hidden()
    assert api.get(f"/api/guards/{guard['id']}").json()["trigger"] == {
        "type": "interval",
        "every_seconds": 60,
        "for_seconds": 0,
        "cooldown_seconds": 0,
    }


def test_can_watch_is_hidden_but_what_a_guard_may_watch_is_kept(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    guard = _guard(api, "Stage only", scope_types=["stage"])
    window = _open_editor(page, base_url, guard)
    expect(window).not_to_contain_text("Can watch")
    expect(window.locator("[data-guard-scopes]")).to_have_count(0)
    window.locator("[data-submit]").click()
    expect(window).to_be_hidden()
    assert api.get(f"/api/guards/{guard['id']}").json()["scope_types"] == [
        "stage"
    ]  # saved with what it had
    page.goto(f"{base_url}/guards")
    page.get_by_role("button", name="New guard").click()
    window = _window(page)
    window.get_by_role("textbox", name="Guard name").fill(
        "Fresh"
    )  # a new guard starts with the title as its field
    page.keyboard.press("Enter")
    window.get_by_role("button", name="Add condition").click()
    window.locator("[data-submit]").click()
    expect(window).to_be_hidden()
    created = next(g for g in api.get("/api/guards").json() if g["name"] == "Fresh")
    assert created["scope_types"] == [
        "pipeline",
        "stage",
        "action",
        "definition",
        "node",
    ]  # a new guard may watch all five


def test_the_guard_form_speaks_german(page: Page, base_url: str, api: httpx.Client) -> None:
    guard = _guard(api, "Loop watch")
    page.context.add_cookies([{"name": "oa_lang", "value": "de", "url": base_url}])
    window = _open_editor(page, base_url, guard)
    expect(window.locator("[data-section=trigger] .fv-section__title")).to_contain_text("Auslöser")
    expect(window.locator("[data-section=then] .fv-section__title")).to_contain_text("Dann")
    expect(window.get_by_role("button", name="Bei einem Ereignis")).to_be_visible()
    expect(window.get_by_role("checkbox", name="Betreten (jede Runde)")).to_be_checked()
    window.get_by_role("button", name="In einem Intervall").click()
    expect(window.get_by_role("button", name="Weitere Optionen")).to_be_visible()


# ── what the chosen action takes (ADR-177 §5.8) ──────────────────────


def test_the_logic_section_lists_the_inputs_the_chosen_action_takes_and_nothing_for_one_without(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """Under the action picker: the declared inputs of the version of the action that runs (name, type, what it needs) and that each place
    gives these values; nothing for an action that declares none; and, when the draft chose another action than the published version
    runs, that the places fill these only once the draft is published."""
    from tests.e2e.test_guard_inputs import _health, _judge

    guard = _health(api)  # runs Judge (history required, rounds required with default 5), published
    quiet = _judge(api, "Quiet", inputs=[])
    _judge(api, "Other", inputs=[{"name": "strict", "type": "boolean", "required": False}])
    window = _open_editor(page, base_url, guard)
    shown = window.locator("[data-action-inputs]")
    expect(shown.locator(".gd-inputs-of__heading")).to_have_text("Inputs of the action")
    expect(shown.locator(".gd-inputs-of__name")).to_have_text(["history", "rounds"])
    expect(shown.locator(".gd-inputs-of__spec")).to_have_text(
        ["Text (required)", "Number (required) · Default: 5"]
    )
    expect(shown).to_contain_text("Each place where this guard is attached gives these values")
    expect(shown.locator("[data-inputs-wait]")).to_have_count(0)  # the published version runs Judge
    picker = window.locator("[data-guard-action]")
    with page.expect_response(
        lambda r: r.url.endswith(f"/api/actions/{quiet['id']}/contract")
    ) as read:
        picker.select_option(label="Quiet")
    read.value.finished()  # its inputs are read: none
    expect(window.locator("[data-action-inputs]")).to_be_hidden()  # declares none: nothing shown
    expect(window.locator("[data-action-inputs] .gd-inputs-of__name")).to_have_count(0)
    picker.select_option(label="Other")
    shown = window.locator("[data-action-inputs]")
    expect(shown.locator(".gd-inputs-of__name")).to_have_text(["strict"])
    expect(shown.locator(".gd-inputs-of__spec")).to_have_text(["True or false"])
    expect(shown.locator("[data-inputs-wait]")).to_have_text(
        "The published version of this guard runs another action, or none: its places fill these inputs only once this draft is published."
    )
    window.get_by_role("button", name="Cancel").click()


# ── the buttons of the add popup and the borderless shield ───────────


def _overlap(a: dict[str, float], b: dict[str, float]) -> bool:
    return not (
        a["x"] + a["width"] <= b["x"]
        or b["x"] + b["width"] <= a["x"]
        or a["y"] + a["height"] <= b["y"]
        or b["y"] + b["height"] <= a["y"]
    )


def _popup_buttons(
    page: Page, base_url: str, api: httpx.Client, lang: str
) -> tuple[Locator, Locator]:
    page.context.add_cookies([{"name": "oa_lang", "value": lang, "url": base_url}])
    pipeline = _pipeline(api)
    _guard(api, "Spare guard")
    _open(page, base_url, f"/pipelines/{pipeline['slug']}")
    page.locator("[data-stage-add]").click()
    page.get_by_role("menuitem", name=re.compile("Guard|Wächter")).click()
    popup = _popup(page)
    attach = popup.locator("[data-attach-guard]")
    new = popup.locator("[data-new-guard]")
    return attach, new


def test_attach_guard_comes_before_new_guard_and_the_two_buttons_never_overlap(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """Both languages, side by side or wrapped, never on top of each other; no dots in the labels."""
    attach, new = _popup_buttons(page, base_url, api, "en")
    expect(attach).to_have_text("Attach guard")
    expect(new).to_have_text("New guard")
    a, n = _box(attach), _box(new)
    assert a["x"] < n["x"] or a["y"] < n["y"], "Attach guard must come first"
    assert not _overlap(a, n), (a, n)
    assert a["height"] <= 32, a  # the catalog's small size


def test_the_popup_buttons_do_not_overlap_in_german_either(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    attach, new = _popup_buttons(page, base_url, api, "de")
    expect(attach).to_have_text("Wächter anhängen")
    expect(new).to_have_text("Neuer Wächter")
    a, n = _box(attach), _box(new)
    assert a["x"] < n["x"] or a["y"] < n["y"]
    assert not _overlap(a, n), (a, n)
    popup = _box(page.locator("[data-guard-popover]"))
    for box in (a, n):  # inside the popup's width
        assert (
            box["x"] >= popup["x"] - 1
            and box["x"] + box["width"] <= popup["x"] + popup["width"] + 1
        )


def test_the_shield_has_no_frame_but_a_hit_area_and_a_visible_focus_ring(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """A bare icon: border width 0 (transparent), no fill, a box of at least 24 px, the global focus outline on the keyboard."""
    pipeline = _pipeline(api, with_action=True)
    guard = _guard(api, "Round guard")
    _attach(api, guard, pipeline, "action", pipeline["action"]["id"])
    _attach(api, guard, pipeline, "stage", pipeline["stage"]["id"])
    _open(page, base_url, f"/pipelines/{pipeline['slug']}")
    shields = page.locator("[data-guard-shield]")
    expect(shields).to_have_count(2)
    for i in range(2):
        shield = shields.nth(i)
        style = shield.evaluate(
            """el => { const s = getComputedStyle(el); const r = el.getBoundingClientRect();
              return {border: s.borderTopColor, width: s.borderTopWidth, bg: s.backgroundColor, w: r.width, h: r.height}; }"""
        )
        assert style["border"] in ("rgba(0, 0, 0, 0)", "transparent"), style  # not drawn
        assert style["bg"] in ("rgba(0, 0, 0, 0)", "transparent"), style
        assert style["w"] >= 24 and style["h"] >= 24, style
    card_shield = page.locator(".ge-node--action [data-guard-shield]")
    card = page.locator(".ge-node--action")
    c, s = _box(card), _box(card_shield)
    assert c["x"] + c["width"] - (s["x"] + s["width"]) <= 8, "in the card's right corner"
    assert s["y"] - c["y"] <= 8, "in the card's top corner"
    card_shield.focus()
    page.keyboard.press("Shift")
    card_shield.focus()
    outline = card_shield.evaluate(
        "el => getComputedStyle(el).outlineStyle + ' ' + getComputedStyle(el).outlineWidth"
    )
    assert outline.startswith("solid") and not outline.endswith(" 0px"), outline
