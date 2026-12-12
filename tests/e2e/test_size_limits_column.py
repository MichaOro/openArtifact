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
TODAY = {"value_max_kib": 960, "context_default_kib": 960}


@pytest.fixture
def sizes_of_today(api: httpx.Client) -> Iterator[None]:
    """The sizes of today before and after: the server is shared by the browser tests."""
    assert api.put(URL, json=TODAY).status_code == 200
    yield
    api.put(URL, json=TODAY)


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
    # the operator's limits, read-only, with the names of their variables, and the server's note at the defaults (R11)
    expect(sizes.locator("[data-request-bytes]")).to_have_text("8 MiB")
    expect(sizes.locator("[data-inputs-bytes]")).to_have_text("8 MiB")
    expect(sizes).to_contain_text("OPENARTIFACT_MAX_REQUEST_BYTES")
    expect(sizes).to_contain_text("OPENARTIFACT_RUN_INPUTS_MAX_BYTES")
    expect(sizes.locator("[data-size-notes] li")).to_contain_text(
        ["A whole value of 960 KiB is kept whole"]
    )

    value.fill("1024")
    expect(default).to_have_attribute(
        "max", "1024"
    )  # the default is at most the value size the form holds
    save.click()
    expect(panel.locator("[data-limits-status]")).to_contain_text("Saved")
    eventually(lambda: api.get(URL).json()["value_max_kib"], 1024)

    page.reload()
    expect(value).to_have_value("1024")
    expect(sizes.locator("[data-size-notes] li")).to_contain_text(
        ["A whole value of 1024 KiB is kept whole"]
    )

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
