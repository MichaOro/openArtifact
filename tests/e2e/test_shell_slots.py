"""The tools of the header and the modules of every page in the browser (ADR-131, addendum 24): a module of another distribution runs on every
page, and an installation whose layout file hides the assistant gets pages without console errors, with the header, the STOP banner and the
system window still working."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from playwright.sync_api import ConsoleMessage, Page, expect

from tests.e2e.conftest import BACKEND_DIR, _serve

EXAMPLE = BACKEND_DIR / "examples" / "notes-distribution"


@pytest.fixture
def with_example(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Iterator[str]:
    """A server that has the example distribution: its source path and a minimal entry-point record are on the server's path."""
    info = tmp_path_factory.mktemp("site") / "openartifact_notes_example-0.1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: openartifact-notes-example\nVersion: 0.1.0\n"
    )
    (info / "entry_points.txt").write_text(
        "[openartifact.distributions]\nnotes = openartifact_notes_example:distribution\n"
    )
    monkeypatch.setenv("PYTHONPATH", f"{info.parent}:{EXAMPLE}")
    yield from _serve(tmp_path_factory.mktemp("data-shell-example"))


@pytest.fixture
def without_assistant(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """A server whose layout file hides the assistant: its module, its panel and its entry in the navigation."""
    layout = tmp_path_factory.mktemp("layout") / "layout.yaml"
    layout.write_text(
        "hide:\n"
        "  openartifact.shell.modules: [assistant]\n"
        "  shell.region.panels: [assistant]\n"
        "  openartifact.nav: [assistant, div-assistant]\n"
    )
    yield from _serve(tmp_path_factory.mktemp("data-no-assistant"), layout=str(layout))


def watch(page: Page) -> list[str]:
    problems: list[str] = []
    page.on("pageerror", lambda error: problems.append(str(error)))

    def on_console(message: ConsoleMessage) -> None:
        if message.type == "error":
            problems.append(message.text)

    page.on("console", on_console)
    return problems


def test_the_module_of_a_distribution_runs_on_every_page_after_the_built_in_ones(
    page: Page, with_example: str
) -> None:
    problems = watch(page)
    for path in ("/", "/pipelines", "/executions", "/settings/personal"):
        page.goto(f"{with_example}{path}")
        expect(page.locator("html")).to_have_attribute("data-notes-seen", "notes")
        expect(page.locator("[data-assistant-panel]")).to_have_attribute("data-ready", "true")
    assert problems == []


def test_a_page_of_distribution_0_alone_runs_the_shell_modules_without_a_manifest(
    page: Page, base_url: str
) -> None:
    problems = watch(page)
    page.goto(base_url)
    expect(page.locator("#page-modules")).to_have_count(0)
    expect(page.locator("[data-assistant-panel]")).to_have_attribute("data-ready", "true")
    expect(page.locator("[data-stop-banner]")).to_be_hidden()
    page.locator("[data-theme-toggle]").click()
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    page.locator("[data-theme-toggle]").click()
    page.locator("[data-language-toggle]").click()
    expect(page.get_by_role("menu")).to_be_visible()
    assert problems == []


def test_a_hidden_assistant_leaves_no_console_error_and_the_rest_of_the_shell_works(
    page: Page, without_assistant: str
) -> None:
    """The assistant's user interface is gone; the header tools, the STOP banner and the system window do their work, on the board and elsewhere."""
    problems = watch(page)
    for path in ("/", "/pipelines", "/executions", "/settings/personal"):
        page.goto(f"{without_assistant}{path}")
        expect(page.locator("[data-assistant-panel]")).to_have_count(0)
        expect(page.locator("[data-panel-toggle='assistant']")).to_have_count(0)
        expect(page.locator("#page-modules")).to_have_count(1)
        # the header tools and the shell's windows still work
        page.locator("[data-theme-toggle]").click()
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        page.locator("[data-theme-toggle]").click()
        expect(page.locator("html")).to_have_attribute("data-theme", "light")
        page.locator("[data-language-toggle]").click()
        expect(page.get_by_role("menu")).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.locator("[data-stop-banner]")).to_be_hidden()
    assert problems == []
