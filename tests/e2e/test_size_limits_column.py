"""In the browser: the column *Sizes* of Settings > Personal > Execution (card #644, ADR-178 addendum 1): the size of a value kept whole and the
default of a Build Context package are saved with the run limits, shown again after a reload, and a relation the server refuses is said at the
field with the server's sentence.

The content length (card #647, ADR-178 addendum 4) is the first field of the column: raised, it lets a card's text, a comment and an agent's
prompt of that length be typed and saved, the field's counter says the length, and one character more is refused in the browser with the
sentence that names the setting; lowered again, the field says how many saved texts are longer before it is saved, and they stay whole."""

from __future__ import annotations

import re
from collections.abc import Iterator

import httpx
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.helpers import Board, eventually

URL = "/api/settings/run-limits"
PERSONAL = "/api/settings/personal"
TODAY = {"content_max_chars": 100_000, "value_max_kib": 960, "context_default_kib": 960}
UNSET = {"storage_step_output_kib": None, "storage_run_output_kib": None}


@pytest.fixture
def sizes_of_today(api: httpx.Client) -> Iterator[None]:
    """The sizes of today before and after: the server is shared by the browser tests."""
    assert api.put(URL, json=TODAY).status_code == 200
    assert api.put(PERSONAL, json=UNSET).status_code == 200
    yield
    api.put(URL, json=TODAY)
    api.put(PERSONAL, json=UNSET)


def test_the_sizes_are_saved_shown_again_and_a_refused_relation_is_said_at_its_field(
    page: Page, base_url: str, api: httpx.Client, sizes_of_today: None
) -> None:
    page.goto(f"{base_url}/settings/personal#execution")
    panel = page.locator("#st-panel-execution")
    sizes = panel.locator("[data-sizes]")
    expect(sizes.get_by_role("heading", name="Sizes")).to_be_visible()
    value = sizes.get_by_label("Size of a value kept whole")
    default = sizes.get_by_label("Default size of a Build Context package")
    save = panel.locator("[data-submit]")
    expect(value).to_have_value("960")
    expect(default).to_have_value("960")
    # the operator's limits, read-only, with the names of their variables; no note at the defaults: the stored output of a step follows the
    # size of a value (card #632 WP5), so R11 no longer stands
    expect(sizes.locator("[data-request-bytes]")).to_have_text("8 MiB")
    expect(sizes.locator("[data-inputs-bytes]")).to_have_text("8 MiB")
    expect(sizes).to_contain_text("OPENARTIFACT_MAX_REQUEST_BYTES")
    expect(sizes).to_contain_text("OPENARTIFACT_RUN_INPUTS_MAX_BYTES")
    expect(sizes.locator("[data-size-notes] li")).to_have_count(0)

    value.fill("1024")
    expect(default).to_have_attribute(
        "max", "1024"
    )  # the default is at most the value size the form holds
    save.click()
    expect(panel.locator("[data-limits-status]")).to_contain_text("Saved")
    eventually(lambda: api.get(URL).json()["value_max_kib"], 1024)

    page.reload()
    expect(value).to_have_value("1024")
    expect(sizes.locator("[data-size-notes] li")).to_have_count(
        0
    )  # a larger size moves the stored output with it

    # only the user's own lower Data storage limit cuts a whole value after the run, and R11 says what it cuts
    assert api.put(PERSONAL, json={"storage_step_output_kib": 256}).status_code == 200
    page.reload()
    expect(sizes.locator("[data-size-notes] li")).to_contain_text(
        [
            "A whole value of 1024 KiB is kept whole while the run lasts but stored cut after it: the longest stored output of a step is 262144 characters"
        ]
    )
    expect(sizes.locator("[data-size-notes]")).to_contain_text(
        "a node whose reference reads such a value fails and says why"
    )
    assert api.put(PERSONAL, json=UNSET).status_code == 200
    page.reload()
    # the form is loaded again before it is typed in (no notes is also what the page shows before it has loaded)
    expect(value).to_have_value("1024")
    expect(default).to_have_value("960")
    expect(sizes.locator("[data-size-notes] li")).to_have_count(0)

    default.fill(
        "1100"
    )  # more than a whole value: the server refuses it with one sentence, said at the field
    save.click()
    error = sizes.locator('[data-field-error="context_default_kib"]')
    expect(error).to_be_visible()
    expect(error).to_have_text(
        "context_default_kib 1100 needs value_max_kib ≥ 1100 (it is 1024): a Build Context package is never larger than a whole value"
    )
    expect(default).to_have_attribute("aria-invalid", "true")
    expect(panel.locator("[data-limits-error]")).to_be_hidden()
    assert api.get(URL).json()["context_default_kib"] == 960  # nothing stored

    default.fill("1000")  # typing clears the sentence; a value within the size is stored
    expect(error).to_be_hidden()
    save.click()
    expect(panel.locator("[data-limits-status]")).to_contain_text("Saved")
    eventually(lambda: api.get(URL).json()["context_default_kib"], 1000)


RAISED = 150_000
SETTING = "the content length, Settings > Personal > Execution, Content length"


def _too_long(length: int, most: int) -> str:
    """The sentence of the browser that refuses a text (components/content-length-model.js), as the server's names the setting."""
    return f"The text has {length:,} characters, at most {most:,} are taken ({SETTING}). Nothing was cut."


def _counted(length: int, most: int) -> str:
    return f"{length:,} / {most:,} characters"


def test_a_raised_content_length_takes_long_texts_in_the_browser_and_lowering_it_warns_with_the_count(
    page: Page, base_url: str, api: httpx.Client, board: Board, sizes_of_today: None
) -> None:
    page.goto(f"{base_url}/settings/personal#execution")
    panel = page.locator("#st-panel-execution")
    sizes = panel.locator("[data-sizes]")
    length = sizes.get_by_label("Content length")
    warning = sizes.locator('[data-field-warning="content_max_chars"]')
    expect(sizes.locator("input.field__control").first).to_have_attribute(
        "name", "content_max_chars"
    )  # the first field of the column
    expect(length).to_have_value("100000")
    length.fill(str(RAISED))
    expect(warning).to_be_hidden()  # raising leaves nothing longer
    panel.locator("[data-submit]").click()
    expect(panel.locator("[data-limits-status]")).to_contain_text("Saved")
    eventually(lambda: api.get(URL).json()["content_max_chars"], RAISED)
    page.reload()
    expect(length).to_have_value(str(RAISED))

    # a card's text: one more than the length is refused in the browser with the sentence, the length itself is saved whole
    task = board.create("Long card")
    board.open()
    dialog = board.open_card("Long card").edit()
    counter = dialog.root.locator("#create-task-modal-field-body-length")
    dialog.body_input.fill("x" * (RAISED + 1))
    expect(counter).to_have_text(_too_long(RAISED + 1, RAISED))
    expect(counter).to_have_class(re.compile(r"\bis-over\b"))
    dialog.save()
    # refused in the browser: the line under the field is the alert (said once, no second copy), the field is marked
    expect(counter).to_have_attribute("role", "alert")
    expect(counter).to_have_text(_too_long(RAISED + 1, RAISED))
    expect(dialog.body_input).to_have_attribute("aria-invalid", "true")
    expect(dialog.root.locator("#create-task-modal-field-body-error")).to_be_hidden()
    expect(dialog.root.locator("[data-form-error]")).to_be_hidden()
    assert len(dialog.body_input.input_value()) == RAISED + 1  # the field cut nothing
    assert api.get(f"/api/tasks/{task['id']}").json()["body"] is None  # nothing was sent
    dialog.body_input.fill("x" * RAISED)
    expect(counter).to_have_text(_counted(RAISED, RAISED))
    expect(counter).not_to_have_attribute("role", "alert")
    dialog.save()
    expect(dialog.view).to_be_visible()
    eventually(lambda: len(api.get(f"/api/tasks/{task['id']}").json()["body"] or ""), RAISED)

    # a comment, the same
    dialog.open_comments()
    box = dialog.comments.locator("[data-comments-input]")
    box.fill("c" * (RAISED + 1))
    dialog.comment_send.click()
    line = dialog.comments.locator("#comment-input-length")
    expect(line).to_have_attribute("role", "alert")
    expect(line).to_have_text(_too_long(RAISED + 1, RAISED))
    expect(dialog.comments.locator("[data-comments-error]")).to_be_hidden()
    assert api.get(f"/api/tasks/{task['id']}/comments").json() == []
    box.fill("c" * RAISED)
    expect(line).to_have_text(_counted(RAISED, RAISED))
    dialog.comment_send.click()
    eventually(
        lambda: [len(c["body"]) for c in api.get(f"/api/tasks/{task['id']}/comments").json()],
        [RAISED],
    )

    # an agent's prompt, the same
    agent = api.post("/api/agents", json={"name": "Long prompt", "draft": {"user_prompt": "Hi"}})
    assert agent.status_code == 201, agent.text
    page.goto(f"{base_url}/agents/{agent.json()['id']}")
    prompt = page.locator("#ag-user")
    expect(prompt).to_have_value("Hi")
    prompt.fill("p" * (RAISED + 1))
    page.locator("[data-save]").click()
    expect(page.locator("[data-save-error]")).to_have_text(
        f"User prompt: {_too_long(RAISED + 1, RAISED)}"
    )
    prompt.fill("p" * RAISED)
    expect(page.locator("#ag-user-length")).to_have_text(_counted(RAISED, RAISED))
    page.locator("[data-save]").click()
    eventually(
        lambda: len(api.get(f"/api/agents/{agent.json()['id']}").json()["draft"]["user_prompt"]),
        RAISED,
    )

    # lowering again: the field counts the saved texts it leaves longer before it is saved; they stay whole
    page.goto(f"{base_url}/settings/personal#execution")
    expect(length).to_have_value(str(RAISED))
    length.fill("100000")
    longer = (
        "3 saved texts are longer than 100,000 characters (1 card, 1 comment, 1 agent prompt). They stay whole and readable, "
        "nothing is cut; to save one of them again, shorten it or raise the length."
    )
    expect(warning).to_have_text(longer)
    panel.locator("[data-submit]").click()
    expect(panel.locator("[data-limits-status]")).to_contain_text("Saved")
    eventually(lambda: api.get(URL).json()["content_max_chars"], 100_000)
    page.reload()
    expect(length).to_have_value("100000")
    expect(warning).to_have_text(longer)  # said while such texts exist

    board.open()
    dialog = board.open_card("Long card")
    expect(dialog.view_body).to_contain_text("x" * 1000)
    shown = dialog.view_body.evaluate("(el) => el.textContent.replace(/[^x]/g, '').length")
    assert shown == RAISED  # the card opens whole
    assert len(api.get(f"/api/tasks/{task['id']}").json()["body"]) == RAISED
