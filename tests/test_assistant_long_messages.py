"""A very long message to the assistant (card #429): what the limits of the session do with it.

The chat takes as much as a card body or a comment (100,000 characters, about 25,000 tokens). Nothing trims the history and nothing
shortens the message: it goes to the model whole, on every turn. When the model cannot take it, the session must END, with the reason
in the window, never answer from a part of the text. The sessions run against the fake model.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.agent_support import FakeLlm, completion
from tests.test_assistant_routes import BASE, browser, finished, llm, start

__all__ = ["browser", "llm"]

CONTEXT_FULL = (
    "This model's maximum context length is 128000 tokens, but the request has 180000 tokens"
)


def test_a_message_the_model_cannot_take_fails_with_the_providers_reason(
    browser: TestClient, llm: FakeLlm
) -> None:
    llm.script[:] = [(400, {"error": {"message": CONTEXT_FULL}})]
    done = finished(browser, start(browser, "word " * 20_000))
    assert done["status"] == "failed"
    assert CONTEXT_FULL in done["error"]
    assert [m["role"] for m in done["messages"]] == ["user"]  # no answer was made up


def test_the_whole_history_goes_to_the_model_on_a_follow_up_and_a_full_context_fails_loudly(
    browser: TestClient, llm: FakeLlm
) -> None:
    first = "a" * 30_000
    session_id = start(browser, first)
    assert finished(browser, session_id)["status"] == "done"
    llm.script[:] = [(413, {"error": {"message": CONTEXT_FULL}})]
    second = "b" * 30_000
    sent = browser.post(f"{BASE}/{session_id}/messages", json={"message": second})
    assert sent.status_code == 202, sent.text
    done = finished(browser, session_id)
    contents = [m["content"] for m in llm.hits[-1]["json"]["messages"] if m["role"] == "user"]
    assert contents == [first, second]  # nothing was trimmed away to make it fit
    assert done["status"] == "failed"
    assert CONTEXT_FULL in done["error"]


def test_an_answer_cut_at_the_token_limit_is_said(browser: TestClient, llm: FakeLlm) -> None:
    llm.script[:] = [(200, completion("The first half of an ans", finish="length"))]
    done = finished(browser, start(browser, "Write a very long answer"))
    assert done["status"] == "done"
    assert done["error"] and "token limit" in done["error"]
