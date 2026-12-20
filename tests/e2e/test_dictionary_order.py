"""The dictionary is there before any module runs, and no module waits for it (ADR-190, ADR-056).

Safari 15 to 26 runs the importers of a module that has a top-level ``await`` out of order when several entry scripts import it
(WebKit bug 242740), so a module must never wait at its top level. The dictionary is a deferred classic script in the head instead;
deferred classic scripts and module scripts run in document order after parsing in every browser. Chromium follows the specification
for a top-level ``await`` as well, so these tests do not show the Safari failure itself: they show that no module waits (``i18n.js``
settles while the dictionary is held back) and that nothing runs before the dictionary does."""

from __future__ import annotations

import json
import re
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import ConsoleMessage, Page, Route
from playwright.sync_api import Error as PlaywrightError

from tests.e2e.helpers import eventually

LOCALES = Path(__file__).resolve().parents[2] / "openartifact" / "i18n" / "locales"
DICTIONARY = re.compile(r".*/static/v[0-9a-f]{12}/i18n/(en|de)\.(json|js)$")
MODULE = re.compile(r".*/static/v[0-9a-f]{12}/js/.*\.js$")
#: What every module appends to itself when it has run: its URL and whether the dictionary had been let through by then.
MARK = "\n;(globalThis.__ran ??= []).push([import.meta.url, globalThis.__released === true]);\n"


def _build(base_url: str) -> str:
    found = re.search(r"/static/(v[0-9a-f]{12})/", httpx.get(base_url).text)
    assert found
    return f"{base_url}/static/{found[1]}"


class Held:
    """The dictionary requests of a page, held back until :meth:`release`, and the modules that were fetched meanwhile."""

    def __init__(self, page: Page, base_url: str) -> None:
        self.page = page
        html = httpx.get(base_url).text
        self.classic = {base_url + url for url in re.findall(r'<script src="([^"]+)"', html)}
        self.dictionary: list[Route] = []
        self.fetched: list[str] = []
        self.open = False
        page.route(DICTIONARY, self._hold)
        page.route(MODULE, self._mark)

    def _hold(self, route: Route) -> None:
        if self.open:
            route.continue_()
        else:
            self.dictionary.append(route)

    def _mark(self, route: Route) -> None:
        if route.request.url in self.classic:
            return route.fallback()  # a classic script (the theme, the bindings) is no module: it takes no ``import.meta``
        try:
            response = route.fetch()
            headers = {
                k: v
                for k, v in response.headers.items()
                if k.lower() not in ("content-length", "content-encoding")
            }
            body = response.body() + MARK.encode()
            route.fulfill(status=response.status, headers=headers, body=body)
        except PlaywrightError as error:
            if "disposed" not in str(error) and "closed" not in str(error):
                raise
            return (
                None  # the test is over and the page is gone while a module was still being fetched
            )
        self.fetched.append(route.request.url)
        return None

    def fetched_all(self, *names: str) -> bool:
        return all(any(url.endswith(name) for url in self.fetched) for name in names)

    def release(self) -> None:
        self.page.evaluate("globalThis.__released = true")
        self.open = True
        for route in self.dictionary:
            route.continue_()


def test_i18n_js_does_not_wait_for_the_dictionary(page: Page, base_url: str) -> None:
    """With the dictionary held back, ``import("i18n.js")`` settles: the module has no top-level ``await`` on it. The module is
    fetched already, so a module the page does not know yet (it needs a round trip of its own) is the order to read the answer by."""
    held = Held(page, base_url)
    build = _build(base_url)
    page.goto(base_url, wait_until="commit")
    eventually(lambda: held.fetched_all("/js/i18n.js", "/js/tasks/main.js"), True, page=page)
    eventually(lambda: page.evaluate("document.readyState !== 'loading'"), True, page=page)
    settled = page.evaluate(
        """async ({ i18n, leaf }) => {
            let settled = false;
            import(i18n).then(() => { settled = true; });
            await import(leaf);
            return settled;
        }""",
        {"i18n": f"{build}/js/i18n.js", "leaf": f"{build}/js/limits.js?leaf"},
    )
    held.release()
    assert settled, (
        "i18n.js did not finish while the dictionary was held back: its importers wait inside it"
    )


@pytest.mark.parametrize("language", ["en", "de"])
def test_no_module_runs_before_the_dictionary_and_every_text_is_translated_after(
    page: Page, base_url: str, language: str
) -> None:
    """The texts the modules build when they are imported (``LABELS`` of ``components/origin.js``, ``NOT_EMPTY`` of
    ``tasks/lane-rules.js``) are translated, and no module ran before the dictionary was let through."""
    page.context.add_cookies([{"name": "oa_lang", "value": language, "url": base_url}])
    held = Held(page, base_url)
    build = _build(base_url)
    page.goto(base_url, wait_until="commit")
    needed = (
        "/js/i18n.js",
        "/js/tasks/main.js",
        "/js/components/origin.js",
        "/js/tasks/lane-rules.js",
    )
    eventually(lambda: held.fetched_all(*needed) and bool(held.dictionary), True, page=page)
    eventually(lambda: page.evaluate("document.readyState !== 'loading'"), True, page=page)
    held.release()
    eventually(
        lambda: page.evaluate(
            "(globalThis.__ran ?? []).some(([url]) => url.endsWith('/js/tasks/main.js'))"
        ),
        True,
        page=page,
    )
    ran = page.evaluate("globalThis.__ran")
    assert ran and all(released for _, released in ran), [
        url for url, released in ran if not released
    ]
    texts = json.loads((LOCALES / f"{language}.json").read_text(encoding="utf-8"))
    seen = page.evaluate(
        """async (build) => {
            const origin = await import(`${build}/js/components/origin.js`);
            const rules = await import(`${build}/js/tasks/lane-rules.js`);
            return [origin.originLabel("user"), rules.NOT_EMPTY];
        }""",
        build,
    )
    assert seen == [texts["common.user"], texts["tasks.lane_rules.lane_can_only_be_deleted"]]


def test_a_missing_dictionary_script_leaves_the_keys_and_logs_one_error_that_names_the_file(
    page: Page, base_url: str
) -> None:
    """The page does not break: texts show as their keys, and the console says which file is missing."""
    errors: list[str] = []

    def console(message: ConsoleMessage) -> None:
        if message.type == "error" and message.text.startswith("i18n.js:"):
            errors.append(message.text)

    page.on("console", console)
    page.route(DICTIONARY, lambda route: route.fulfill(status=404, body="missing"))
    page.goto(base_url)
    eventually(lambda: page.evaluate("document.readyState"), "complete", page=page)
    build = _build(base_url)
    label = page.evaluate(
        "async (build) => (await import(`${build}/js/components/origin.js`)).originLabel('user')",
        build,
    )
    assert label == "common.user"
    assert len(errors) == 1 and re.search(r"/i18n/en\.js\b", errors[0]), errors


@pytest.mark.parametrize("path", ["/", "/pipelines/any"])
def test_the_dictionary_script_is_asked_for_at_high_priority(
    page: Page, base_url: str, path: str
) -> None:
    """Chromium fetches a deferred classic script at Low priority unless the tag says otherwise, and every module waits for it in
    document order. The page before the script (``<link rel="preload" as="fetch">``) asked at High; the script must as well, or on a
    slow link the dictionary arrives after the modules and the styles and holds the first content back."""
    cdp = page.context.new_cdp_session(page)
    cdp.send("Network.enable")
    cdp.send("Network.setCacheDisabled", {"cacheDisabled": True})
    asked: dict[str, str] = {}
    cdp.on(
        "Network.requestWillBeSent",
        lambda event: asked.__setitem__(
            event["request"]["url"], event["request"].get("initialPriority", "")
        ),
    )
    page.goto(base_url + path, wait_until="commit")
    eventually(lambda: any(DICTIONARY.match(url) for url in asked), True, page=page)
    priorities = {url: p for url, p in asked.items() if DICTIONARY.match(url)}
    assert set(priorities.values()) == {"High"}, priorities
