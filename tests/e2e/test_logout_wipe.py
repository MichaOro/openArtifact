"""What the page keeps in the browser and what takes it away (ADR-194): nothing before the sign-in, only registered keys after it, no
content in any storage, and a wipe of every session key (never a preference) on a sign-out, a 401 and a session that was lost while the
page was open or restored from the back/forward cache. One browser tab here; the tests of several tabs come with the channel between tabs."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import Browser, Page, Playwright, Route, expect

from tests.e2e.conftest import SECURED_TOKEN
from tests.e2e.helpers import echo_pipeline

SENTINEL = "Sentinel-card-7c1f"
SESSION_KEYS = {
    "oa-node-clipboard": '{"nodes":[]}',
    "oa-board-groups": '["open"]',
    "oa-last-pipeline": '{"slug":"echo-flow"}',
    "oa-dry-run-card-g1": '"t1"',
    "oa.assistant.open": "1",
}
STORAGE = "JSON.stringify({local: {...localStorage}, session: {...sessionStorage}})"


@pytest.fixture
def secured_api(secured_url: str) -> Iterator[httpx.Client]:
    """REST client with the bearer token; the secured server holds one card with a sentinel title for the test."""
    with httpx.Client(
        base_url=secured_url, headers={"Authorization": f"Bearer {SECURED_TOKEN}"}
    ) as client:
        for task in client.get("/api/tasks").json():
            assert client.delete(f"/api/tasks/{task['id']}").status_code == 204
        client.post("/api/tasks", json={"title": SENTINEL}).raise_for_status()
        yield client


def _sign_in(page: Page, secured_url: str) -> None:
    page.goto(secured_url)
    page.fill("#token", SECURED_TOKEN)
    page.click("button[type=submit]")
    expect(page.locator(".lane")).to_have_count(3)
    page.wait_for_load_state("networkidle")


def _seed(page: Page) -> None:
    """The keys of every class the person's own use writes, through the registry."""
    page.evaluate(
        "(keys) => { for (const [k, v] of Object.entries(keys)) OpenArtifact.storage.write(k, v); "
        "OpenArtifact.storage.write('openartifact-theme', 'dark'); }",
        SESSION_KEYS,
    )


def _stored(page: Page) -> dict[str, dict[str, str]]:
    return json.loads(page.evaluate(STORAGE))  # type: ignore[no-any-return]


# ── nothing before the sign-in (T3) ─────────────────────────────────────────────────────────────────────────────────────────────────────────

SPIES = """
window.__spied = [];
const note = (what) => window.__spied.push(what);
const setItem = Storage.prototype.setItem;
Storage.prototype.setItem = function (k, v) { note('setItem ' + k); return setItem.call(this, k, v); };
const open = indexedDB.open.bind(indexedDB);
indexedDB.open = (...a) => { note('indexedDB.open'); return open(...a); };
if (window.caches) { const co = caches.open.bind(caches); caches.open = (...a) => { note('caches.open'); return co(...a); }; }
if (navigator.serviceWorker) { navigator.serviceWorker.register = () => { note('serviceWorker.register'); return Promise.reject(new Error('spied')); }; }
const desc = Object.getOwnPropertyDescriptor(Document.prototype, 'cookie');
Object.defineProperty(document, 'cookie', { get() { return desc.get.call(document); }, set(v) { note('cookie ' + v); desc.set.call(document, v); } });
const channel = window.BroadcastChannel;
window.BroadcastChannel = class extends channel { constructor(n) { super(n); note('BroadcastChannel ' + n); } };
"""


def test_the_login_page_stores_nothing_and_asks_the_server_for_nothing(
    browser: Browser, secured_url: str
) -> None:
    context = browser.new_context()
    page = context.new_page()
    page.add_init_script(SPIES)
    requests: list[str] = []
    page.on("request", lambda request: requests.append(request.url))
    page.goto(f"{secured_url}/login")
    expect(page.locator("#token")).to_be_visible()
    page.wait_for_load_state("networkidle")
    assert page.evaluate("window.__spied") == []
    assert _stored(page) == {"local": {}, "session": {}}
    assert [url for url in requests if "/api/" in url] == []
    assert [c["name"] for c in context.cookies() if c["name"] == "oa_session"] == []
    context.close()


# ── after the sign-in: only registered keys, no content (T4) ────────────────────────────────────────────────────────────────────────────────


def test_every_page_stores_only_registered_keys_and_none_of_the_content(
    page: Page, secured_url: str, secured_api: httpx.Client
) -> None:
    pipeline = echo_pipeline(secured_api)
    cookies: list[str] = []
    page.on("response", lambda r: cookies.append(r.headers.get("set-cookie", "")))
    _sign_in(page, secured_url)
    expect(page.locator(".task-card__title", has_text=SENTINEL)).to_be_visible()
    for path in (
        "/",
        "/pipelines",
        f"/pipelines/{pipeline['slug']}",
        "/settings/providers",
    ):
        page.goto(f"{secured_url}{path}")
        page.wait_for_load_state("networkidle")
        page.evaluate("OpenArtifact.Sidebar.toggle()")  # a preference
        stored = _stored(page)
        assert SENTINEL not in json.dumps(stored), path
        for key in [*stored["local"], *stored["session"]]:
            assert page.evaluate("(k) => OpenArtifact.storage.kindOf(k)", key), (
                f"{path}: {key} is not registered"
            )
        assert not set(stored["local"]) & set(SESSION_KEYS), (
            f"{path}: a session key is in localStorage"
        )
    assert not [c for c in cookies if "oa_prefs" in c]


def test_without_an_access_token_what_the_person_chose_stays_from_page_to_page(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """Open mode has no login and no identity to protect: the session keys are not wiped on a page load (ADR-194 5.3)."""
    pipeline = echo_pipeline(api)
    page.goto(f"{base_url}/pipelines/{pipeline['slug']}")
    page.wait_for_load_state("networkidle")
    page.evaluate("OpenArtifact.storage.write('oa-board-groups', '[\"keep\"]')")
    assert _stored(page)["session"]["oa-last-pipeline"]
    page.goto(base_url)
    page.wait_for_load_state("networkidle")
    stored = _stored(page)
    assert stored["session"]["oa-board-groups"] == '["keep"]'
    assert json.loads(stored["session"]["oa-last-pipeline"])["slug"] == pipeline["slug"]


# ── a sign-out (T5b) ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────


def test_a_sign_out_leaves_only_preferences_and_back_shows_only_the_sign_in(
    page: Page, secured_url: str, secured_api: httpx.Client
) -> None:
    _sign_in(page, secured_url)
    _seed(page)
    assert set(SESSION_KEYS) <= set(_stored(page)["session"])
    page.click('button[aria-label="Sign out"]')
    expect(page).to_have_url(f"{secured_url}/login")
    stored = _stored(page)
    assert stored["session"] == {}
    assert stored["local"] == {"openartifact-theme": "dark"}  # a preference survives
    page.go_back()
    expect(page).to_have_url(re.compile(r"/login\?next="))
    assert SENTINEL not in page.content()
    assert page.locator(".lane").count() == 0
    assert _stored(page)["session"] == {}


OWN_UNKNOWN = {"oa-old-thing": "1", "oa.old.thing": "2", "openartifact-old-thing": "3"}
FOREIGN = {"other-app-token": "x", "oauth": "y", "theme": "z"}


def test_a_sign_out_removes_every_own_key_that_is_not_a_preference_and_no_other_application_key(
    page: Page, secured_url: str, secured_api: httpx.Client
) -> None:
    """The name space rule (ADR-194 5.4): keys an older version wrote are not in the registry, yet they go; names outside the name
    space (another application on the same origin) stay."""
    _sign_in(page, secured_url)
    _seed(page)
    page.evaluate(
        "([own, foreign]) => { for (const area of [localStorage, sessionStorage]) for (const [k, v] of Object.entries({...own, ...foreign})) area.setItem(k, v); }",
        [OWN_UNKNOWN, FOREIGN],
    )
    page.click('button[aria-label="Sign out"]')
    expect(page).to_have_url(f"{secured_url}/login")
    stored = _stored(page)
    assert stored["session"] == FOREIGN
    assert stored["local"] == {"openartifact-theme": "dark", **FOREIGN}


def test_the_load_of_a_page_removes_own_keys_nobody_knows_but_keeps_what_the_tab_made(
    page: Page, secured_url: str, secured_api: httpx.Client
) -> None:
    _sign_in(page, secured_url)
    _seed(page)
    page.evaluate(
        "([own, foreign]) => { for (const area of [localStorage, sessionStorage]) for (const [k, v] of Object.entries({...own, ...foreign})) area.setItem(k, v); }",
        [OWN_UNKNOWN, FOREIGN],
    )
    page.reload()
    page.wait_for_load_state("networkidle")
    stored = _stored(page)
    assert set(SESSION_KEYS) <= set(stored["session"])  # a reload keeps what this tab made
    assert not set(OWN_UNKNOWN) & set(stored["session"]) and not set(OWN_UNKNOWN) & set(
        stored["local"]
    )
    assert (
        FOREIGN.items() <= stored["session"].items() and FOREIGN.items() <= stored["local"].items()
    )
    assert stored["local"]["openartifact-theme"] == "dark"


def test_the_login_page_removes_what_an_earlier_person_left(
    page: Page, secured_url: str, secured_api: httpx.Client
) -> None:
    _sign_in(page, secured_url)
    _seed(page)
    page.context.clear_cookies()  # the session is gone without a sign-out (a browser restart that kept sessionStorage)
    page.goto(f"{secured_url}/login")
    assert _stored(page)["session"] == {}
    assert _stored(page)["local"] == {"openartifact-theme": "dark"}


# ── a 401 and a session lost while the page is open ─────────────────────────────────────────────────────────────────────────────────────────


LEAVING = """
window.addEventListener('beforeunload', () => { window.name = JSON.stringify({...sessionStorage}); });
"""


def _watch_leaving(page: Page) -> None:
    """Take the session keys at the moment the page is left (before the new page starts: both share the tab's storage), into ``window.name`` (it outlives the navigation): the login page wipes by itself,
    so what it finds says nothing about what the page that sent the tab there did."""
    page.add_init_script(LEAVING)


def _left_with(page: Page) -> str:
    return str(page.evaluate("window.name"))


def test_a_401_wipes_the_session_keys_before_the_page_leaves(
    page: Page, secured_url: str, secured_api: httpx.Client
) -> None:
    _watch_leaving(page)
    _sign_in(page, secured_url)
    _seed(page)
    # the question of the session check is left unanswered: what wipes here is the 401 of the request alone
    page.route("**/api/session", lambda route: route.abort())
    page.context.clear_cookies()
    page.locator(".task-card", has_text=SENTINEL).hover()
    page.locator(".task-card", has_text=SENTINEL).locator("[data-delete-task]").click()
    page.locator("#delete-task-modal [data-confirm]").click()
    expect(page).to_have_url(re.compile(r"/login\?next=%2F$"))
    assert _left_with(page) == "{}"
    assert _stored(page)["local"] == {"openartifact-theme": "dark"}


def test_a_stream_that_is_refused_asks_the_session_once_and_a_401_there_signs_the_tab_out(
    page: Page, secured_url: str, secured_api: httpx.Client
) -> None:
    _watch_leaving(page)
    asked: list[str] = []
    page.route("**/api/events*", lambda route: route.fulfill(status=401, body="{}"))
    page.on("request", lambda r: asked.append(r.url) if r.url.endswith("/api/session") else None)
    _sign_in(
        page, secured_url
    )  # the session is good: the stream is refused by the stand-in, the question is answered 204
    page.wait_for_load_state("networkidle")
    assert len(asked) == 1  # one question however many callers of the stream the page has
    assert page.url == f"{secured_url}/"
    _seed(page)
    page.route("**/api/session", lambda route: route.fulfill(status=401))
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")  # visible: ask again
    expect(page).to_have_url(re.compile(r"/login\?next=%2F$"))
    assert _left_with(page) == "{}"


def test_a_tab_that_becomes_visible_with_a_good_session_stays_as_it_is(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    page.goto(base_url)
    page.wait_for_load_state("networkidle")
    page.evaluate("OpenArtifact.storage.write('oa-board-groups', '[\"keep\"]')")
    with page.expect_response("**/api/session") as answer:
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    assert answer.value.status == 204
    assert page.url == f"{base_url}/"
    assert _stored(page)["session"]["oa-board-groups"] == '["keep"]'


# ── a page restored from the back/forward cache (T12) ───────────────────────────────────────────────────────────────────────────────────────

RESTORE = """() => {
  window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }));
  return document.documentElement.hidden;
}"""


def test_the_guard_of_a_restored_page_is_in_the_blocking_script_of_the_head(
    page: Page, secured_url: str, secured_api: httpx.Client
) -> None:
    _sign_in(page, secured_url)
    html = page.request.get(secured_url + "/").text()
    head = html[: html.index("</head>")]
    scripts = re.findall(r"<script\b[^>]*>", html)
    theme = next(i for i, tag in enumerate(scripts) if "js/theme.js" in tag)
    assert not re.search(r"\b(?:async|defer|type=\"module\")", scripts[theme])
    assert "js/theme.js" in head
    assert all('type="module"' not in tag for tag in scripts[:theme]), (
        "no module runs before the guard exists"
    )
    theme_url = re.search(r'src="([^"]*js/theme\.js)"', head)
    assert theme_url is not None
    theme_source = page.request.get(secured_url + theme_url.group(1)).text()
    assert '"pageshow"' in theme_source and "root.hidden = true" in theme_source


def test_a_restored_page_is_hidden_before_the_answer_and_shown_after_a_204(
    page: Page, secured_url: str, secured_api: httpx.Client
) -> None:
    _sign_in(page, secured_url)
    held: list[Route] = []
    page.route("**/api/session", lambda route: held.append(route))
    assert page.evaluate(RESTORE) is True  # hidden in the same task, the question still on its way
    page.wait_for_function("() => document.documentElement.hidden === true")
    while not held:
        page.wait_for_timeout(
            0
        )  # let the request reach the route (no waiting for time: the loop ends when it has)
    held[0].fulfill(status=204)
    page.wait_for_function("() => document.documentElement.hidden === false")
    assert page.url == f"{secured_url}/"


def test_a_restored_page_of_a_lost_session_is_wiped_and_sent_to_the_sign_in(
    page: Page, secured_url: str, secured_api: httpx.Client
) -> None:
    _watch_leaving(page)
    _sign_in(page, secured_url)
    _seed(page)
    page.context.clear_cookies()
    assert page.evaluate(RESTORE) is True
    expect(page).to_have_url(re.compile(r"/login\?next=%2F$"))
    assert _left_with(page) == "{}"


def test_a_restored_page_that_gets_no_answer_stays_hidden(
    page: Page, secured_url: str, secured_api: httpx.Client
) -> None:
    _sign_in(page, secured_url)
    asked: list[Route] = []

    def answer(route: Route) -> None:
        asked.append(route)
        if len(asked) == 1:
            route.abort()  # the first question fails at once; the second is held, so it has no answer yet

    page.route("**/api/session", answer)
    page.evaluate("window.__marker = 1")
    # The clock of the page stands still, so the limit of the question (ASK_LIMIT_MS) cannot end the held question by itself.
    page.clock.install(time=0)
    page.clock.pause_at(1000)
    assert page.evaluate(RESTORE) is True  # hidden synchronously, before any answer
    while len(asked) < 2:  # the first question failed and the guard asked again: the second is held
        page.wait_for_timeout(0)
    # The guard waits for the second question: the page is still the first load and is still hidden.
    assert page.evaluate("[window.__marker, document.documentElement.hidden]") == [1, True]
    asked[1].abort()  # the second failure: now the page is loaded again
    page.wait_for_function(
        "() => window.__marker === undefined"
    )  # the page of the first load is gone
    assert len(asked) == 2


def test_a_restored_page_whose_check_never_answers_asks_again_and_then_loads_again(
    page: Page, secured_url: str, secured_api: httpx.Client
) -> None:
    """A question that is never answered is a network error after the time limit: a second try, then a reload."""
    _sign_in(page, secured_url)
    asked: list[str] = []
    page.route("**/api/session", lambda route: asked.append(route.request.url))  # never answered
    page.evaluate("window.__marker = 1")
    page.clock.install()
    assert page.evaluate(RESTORE) is True
    page.wait_for_function("() => document.documentElement.hidden === true")
    page.clock.run_for(5000)  # the limit of the first question
    while len(asked) < 2:  # the second try is on its way
        page.wait_for_timeout(0)
    assert page.evaluate("window.__marker") == 1  # not loaded again yet
    page.clock.run_for(5000)  # the limit of the second question
    page.wait_for_function("() => window.__marker === undefined")  # the page was loaded again
    assert len(asked) == 2


# ── a late write after the wipe (T13, tombstone) ────────────────────────────────────────────────────────────────────────────────────────────


def test_an_answer_that_arrives_after_the_wipe_cannot_fill_the_storage_again(
    page: Page, secured_url: str, secured_api: httpx.Client
) -> None:
    _sign_in(page, secured_url)
    held: list[Route] = []
    page.route("**/api/tasks", lambda route: held.append(route))
    page.evaluate(
        "() => { window.__late = fetch('/api/tasks').then(() => OpenArtifact.storage.write('oa-board-groups', 'late')); }"
    )
    page.evaluate("OpenArtifact.storage.wipe()")
    while not held:
        page.wait_for_timeout(0)
    held[0].continue_()
    page.evaluate("window.__late")
    assert _stored(page)["session"] == {}


# ── the HTTP cache on disk (T8) ─────────────────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def profile(tmp_path: Path) -> Path:
    return tmp_path / "profile"


def test_the_disk_cache_of_the_browser_holds_no_page_and_no_answer_of_the_api(
    playwright: Playwright, profile: Path, secured_url: str, secured_api: httpx.Client
) -> None:
    context = playwright.chromium.launch_persistent_context(str(profile), headless=True)
    page = context.pages[0] if context.pages else context.new_page()
    urls: list[str] = []
    page.on("response", lambda r: urls.append(r.url))
    _sign_in(page, secured_url)
    for path in ("/", "/pipelines", "/executions"):
        page.goto(f"{secured_url}{path}")
        page.wait_for_load_state("networkidle")
    assert page.evaluate("fetch('/api/tasks').then(r => r.text())") != ""
    api_urls = sorted({u for u in urls if "/api/" in u and not u.endswith("/api/events")})
    html_urls = [f"{secured_url}{p}" for p in ("/", "/pipelines", "/executions")]
    asset = next(u for u in urls if "/static/" in u and u.endswith(".js"))
    context.close()

    needle = SENTINEL.encode()
    found = [
        p
        for p in profile.rglob("*")
        if p.is_file() and needle in p.read_bytes() and "Cache" in p.parts[-3:]
    ]
    assert found == []

    context = playwright.chromium.launch_persistent_context(str(profile), headless=True)
    page = context.pages[0] if context.pages else context.new_page()
    page.goto(f"{secured_url}/health")
    probe = "(u) => fetch(u, {cache: 'only-if-cached', mode: 'same-origin'}).then(r => r.status, () => 'miss')"
    for url in [*html_urls, *api_urls]:
        assert page.evaluate(probe, url) == "miss", url
    assert page.evaluate(probe, asset) == 200, (
        "the static files are kept: they hold nothing of the person"
    )
    context.close()
