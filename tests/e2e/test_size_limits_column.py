"""In the browser: the column *Sizes* of Settings > Personal > Execution (card #644, ADR-178 addendum 1): the size of a value kept whole and the
default of a Build Context package are saved with the run limits, shown again after a reload, and a relation the server refuses is said at the
field with the server's sentence."""

from __future__ import annotations

from collections.abc import Iterator

import httpx
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.helpers import eventually

URL = "/api/settings/run-limits"
PERSONAL = "/api/settings/personal"
TODAY = {"value_max_kib": 960, "context_default_kib": 960}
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
