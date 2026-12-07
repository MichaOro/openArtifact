"""In the browser: the tokens of an answer in the assistant panel.

The assistant answers from a FAKE model server of the test (``tests/agent_support.py``) that reports the usage of each round, so the numbers
are known. While a question is worked on the number beside "Working" rises round by round and never above the real sum; under the last
answer the same sum stays, with the split of input and output as its tooltip. A provider that reports no usage gives no number at all.
With reduced motion the number jumps from round to round and does not pulse.
"""

from __future__ import annotations

import re

import httpx
from playwright.sync_api import Page, Route, expect

from tests.agent_support import FakeLlm, completion
from tests.e2e.test_agents import agents_url, api, llm, signed_in
from tests.e2e.test_assistant_chat import (
    LOG,
    PANEL,
    SLOW,
    _configure,
    _open,
    _say,
    panel,
)
from tests.test_assistant_session import tool_call

__all__ = ["agents_url", "api", "llm", "panel", "signed_in"]

LIVE = f"{PANEL} .assistant-chat__live"
FIGURE = f"{LOG} .assistant-msg__tokens"
# the rounds of one question: what each reports, the pause before the model answers it (so the page has time to show the number between)
FIRST = {"prompt_tokens": 1000, "completion_tokens": 500}
SECOND = {"prompt_tokens": 1200, "completion_tokens": 300}
LAST = {"prompt_tokens": 1500, "completion_tokens": 400}
SUM_IN, SUM_OUT = 3700, 1200

#: Records every text the live number has had, from the first frame of the page on (a page that jumps leaves only the sums of the rounds).
RECORD = """
window.__live = [];
new MutationObserver(() => {
  for (const el of document.querySelectorAll('.assistant-chat__live')) {
    const n = Number(el.textContent.replace(/[^0-9]/g, ''));
    if (n && window.__live[window.__live.length - 1] !== n) window.__live.push(n);
  }
}).observe(document, { subtree: true, childList: true, characterData: true });
"""


def _rounds(llm: FakeLlm) -> None:
    first, second = tool_call("list_pipelines", {}), tool_call("list_pipelines", {}, "c2")
    first["usage"], second["usage"] = FIRST, SECOND
    # The first round is held back for a second too: the page learns the id of the conversation from the answer to the question, and
    # the event of a round that finishes before it is dropped (the transcript makes it up later, but the sums of the events of
    # the other rounds alone would be shown in between).
    llm.script[:] = [
        (200, first, None, 1),
        (200, second, None, 2),
        (200, completion("Nothing yet.", usage=LAST), None, 2),
    ]


def test_the_number_rises_while_the_question_is_worked_on_and_stays_under_its_last_answer(
    panel: Page, api: httpx.Client, llm: FakeLlm, agents_url: str
) -> None:
    _configure(api, llm, ["list_pipelines"])
    _rounds(llm)
    page = panel
    page.add_init_script(RECORD)
    _open(page)
    _say(page, "What pipelines exist?")
    live = page.locator(LIVE)
    expect(live).to_have_text(
        "1,500 tokens", timeout=SLOW
    )  # after the first round, while the model works on the second
    expect(page.locator(FIGURE)).to_have_count(
        0
    )  # no figure under an answer of a question that goes on
    expect(live).to_have_text("3,000 tokens", timeout=SLOW)  # the second round is added to it
    expect(live).not_to_have_css("animation-name", "none")  # it pulses while the model works
    expect(page.locator(FIGURE)).to_have_text("4,900 tokens", timeout=SLOW)
    expect(live).to_be_hidden()  # the figure under the answer takes its place
    seen = page.evaluate("window.__live")
    assert seen == sorted(seen), seen  # it only ever rises
    assert max(seen) <= 4900, seen  # never above the real sum
    assert len(seen) > 3, seen  # it ticked on the way: more values than the sums of the rounds
    assert {1500, 3000} <= set(seen), seen
    used = page.request.get(f"{agents_url}/api/assistant/sessions").json()
    assert used[0]["tokens_in"] + used[0]["tokens_out"] == 4900
    figure = page.locator(FIGURE)
    expect(figure.locator("xpath=ancestor::li[1]")).to_contain_text("Nothing yet.")
    figure.hover()
    expect(page.get_by_role("tooltip")).to_have_text(f"in: {SUM_IN:,} out: {SUM_OUT:,}")
    page.reload()  # an answer of the history keeps its figure
    expect(page.locator(f"{PANEL}[data-ready][data-chat=ready]")).to_be_attached()
    if page.locator(PANEL).is_hidden():
        page.locator("[data-panel-toggle='assistant']").click()
    expect(page.locator(FIGURE)).to_have_text("4,900 tokens", timeout=SLOW)


def test_a_round_that_finishes_before_the_answer_to_the_question_still_counts(
    panel: Page, api: httpx.Client, llm: FakeLlm
) -> None:
    """The first round ends while the page still waits for the id of the conversation. The transcript is held empty while the run goes on,
    so the number can only come from the events: it must be the sum of all rounds so far, not of the rounds after the first."""
    _configure(api, llm, ["list_pipelines"])
    first, second = tool_call("list_pipelines", {}), tool_call("list_pipelines", {}, "c2")
    first["usage"], second["usage"] = FIRST, SECOND
    llm.script[:] = [
        (200, first, None, 0),
        (200, second, None, 2),
        (200, completion("Nothing yet.", usage=LAST), None, 2),
    ]
    page = panel

    def late_answer(route: Route) -> None:
        if route.request.method != "POST":
            route.continue_()
            return
        answer = route.fetch()
        page.wait_for_timeout(1500)  # the first round has finished by now
        route.fulfill(response=answer)

    def empty_transcript(route: Route) -> None:
        answer = route.fetch()
        body = answer.json()
        if body.get("status") == "running":
            body["messages"] = []
        route.fulfill(response=answer, json=body)

    page.route("**/api/assistant/sessions", late_answer)
    page.route(re.compile(r".*/api/assistant/sessions/[^/?]+$"), empty_transcript)
    page.add_init_script(RECORD)
    _open(page)
    _say(page, "What pipelines exist?")
    live = page.locator(LIVE)
    expect(live).to_have_text(
        "3,000 tokens", timeout=SLOW
    )  # rounds 1 and 2: the first one was kept until the id was known
    page.wait_for_timeout(
        700
    )  # longer than a climb takes: a number that is on its way to a wrong sum would have passed 3,000 by now
    expect(live).to_have_text("3,000 tokens")
    expect(page.locator(FIGURE)).to_have_text("4,900 tokens", timeout=SLOW)
    seen = page.evaluate("window.__live")
    assert seen == sorted(seen), seen
    assert max(seen) <= 4900, seen


def test_with_reduced_motion_the_number_jumps_from_round_to_round_and_does_not_pulse(
    panel: Page, api: httpx.Client, llm: FakeLlm
) -> None:
    _configure(api, llm, ["list_pipelines"])
    _rounds(llm)
    page = panel
    page.emulate_media(reduced_motion="reduce")
    page.add_init_script(RECORD)
    _open(page)
    _say(page, "What pipelines exist?")
    live = page.locator(LIVE)
    expect(live).to_have_text("1,500 tokens", timeout=SLOW)
    expect(live).to_have_css("animation-name", "none")
    expect(live).to_have_text("3,000 tokens", timeout=SLOW)
    expect(page.locator(FIGURE)).to_have_text("4,900 tokens", timeout=SLOW)
    # Nothing between: the number jumped from the sum of a round to the next, it never ticked. The last round is a round too: its sum
    # (4,900) shows from its event until the poll reads the finished run and the figure under the answer takes its place, and not at
    # all when that read comes first.
    assert page.evaluate("window.__live") in ([1500, 3000], [1500, 3000, 4900])


def test_an_answer_without_usage_has_no_number_at_all(
    panel: Page, api: httpx.Client, llm: FakeLlm
) -> None:
    _configure(api, llm, ["list_pipelines"])
    llm.script[:] = [(200, completion("No numbers here.", usage=None), None, 1)]
    page = panel
    page.add_init_script(RECORD)
    _open(page)
    _say(page, "Anything?")
    expect(page.locator(f"{LOG} .assistant-msg--assistant")).to_contain_text(
        "No numbers here.", timeout=SLOW
    )
    expect(page.locator(".assistant-chat__working")).to_be_hidden()
    expect(page.locator(FIGURE)).to_have_count(0)
    expect(page.locator(LIVE)).to_be_hidden()
    assert page.evaluate("window.__live") == []
