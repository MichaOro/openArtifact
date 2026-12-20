"""What the browser keeps after a logout (ADR-194): the answer to ``POST /logout`` tells Chromium to drop its HTTP cache, no other
answer says so, and every page and API answer outside ``/static/`` is ``no-store``."""

from __future__ import annotations

from playwright.sync_api import Page, Response, expect

from tests.e2e.conftest import SECURED_TOKEN


def _signed_in(page: Page, secured_url: str) -> None:
    page.goto(secured_url)
    page.fill("#token", SECURED_TOKEN)
    page.click("button[type=submit]")
    expect(page.locator(".lane")).to_have_count(3)


def test_only_the_logout_clears_the_cache_and_every_private_answer_is_no_store(
    page: Page, secured_url: str
) -> None:
    seen: list[Response] = []
    page.on("response", lambda response: seen.append(response))
    _signed_in(page, secured_url)
    page.wait_for_load_state("networkidle")
    assert seen
    for response in seen:
        headers = response.all_headers()
        assert "clear-site-data" not in headers, response.url
        if "/static/" not in response.url:
            # the event stream keeps its no-transform beside the one no-store (ADR-194 5.2)
            stream = response.url.split("?")[0].endswith("/api/events")
            expected = "no-store, no-transform" if stream else "no-store"
            assert headers.get("cache-control") == expected, response.url

    with page.expect_response(lambda r: r.url.endswith("/logout")) as logout:
        page.locator("form[action='/logout'] button").first.click(force=True)
    assert logout.value.request.method == "POST"
    assert logout.value.all_headers()["clear-site-data"] == '"cache"'
    expect(page).to_have_url(f"{secured_url}/login")


def test_a_page_seen_before_the_logout_is_not_shown_from_the_cache_after_it(
    page: Page, secured_url: str
) -> None:
    _signed_in(page, secured_url)
    page.goto(f"{secured_url}/pipelines")
    # the logout and the visit after it go through a second tab of the same browser (one cache, one cookie jar) that asks for nothing else: the first page is still
    # asking for its data, those answers are 401 after the logout, and a page that gets one leaves for the sign-in page by itself, which
    # destroys the context a fetch is awaited in (http.js, signIn)
    other = page.context.new_page()
    other.goto(f"{secured_url}/health")
    with other.expect_response(lambda r: r.url.endswith("/logout")) as logout:
        other.evaluate("fetch('/logout', {method: 'POST', redirect: 'manual'})")
    assert logout.value.all_headers()["clear-site-data"] == '"cache"'
    assert page.request.get(f"{secured_url}/api/session").status == 401
    # not the first page: it may be on its way to the sign-in page, and a navigation of its own would be cut
    other.goto(f"{secured_url}/pipelines")
    expect(other).to_have_url(f"{secured_url}/login?next=%2Fpipelines")
