"""The routes of the assistant (card #262, ADR-127 addendum): reachable from the application window only.

A Bearer header (also a valid token) is refused with 403 on every route; the browser's session cookie works; the routes are neither on
``/api/v1`` nor in the MCP server. The sessions run against the fake model.
"""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.assistant.start_grant import consume_start, has_start
from openartifact.config import Settings
from openartifact.schemas_common import BODY_MAX_LENGTH
from tests.agent_support import HEADERS, SECURE, TOKEN, FakeLlm, completion, fake_llm, make_provider
from tests.helpers import wait_until

BASE = "/api/assistant/sessions"
SETTING = "/api/settings/assistant"
REFUSED = "The assistant is only available from the application window."
TOOL_CALL: dict[str, Any] = completion("", finish="tool_calls")
TOOL_CALL["choices"][0]["message"]["tool_calls"] = [
    {
        "id": "c1",
        "type": "function",
        "function": {"name": "list_pipelines", "arguments": "{}"},
    }
]


@pytest.fixture
def llm() -> Generator[FakeLlm, None, None]:
    with fake_llm() as server:
        yield server


@pytest.fixture
def browser(migrated_settings: Settings, llm: FakeLlm) -> Generator[TestClient, None, None]:
    """A client that is a signed-in browser: the session cookie, no Authorization header (pass ``HEADERS`` for a token call)."""
    with TestClient(_create_app(migrated_settings.model_copy(update=SECURE)), headers=HEADERS) as c:
        provider = make_provider(c, llm)
        saved = c.put(
            SETTING,
            json={
                "provider_id": provider["id"],
                "model": "small",
                "enabled_tools": ["list_pipelines"],
            },
        )
        assert saved.status_code == 200, saved.text
        del c.headers["Authorization"]
        signed_in = c.post("/login", data={"token": TOKEN, "next": "/"}, follow_redirects=False)
        assert signed_in.status_code == 303 and "oa_session" in c.cookies
        yield c


def finished(client: TestClient, session_id: str) -> dict[str, Any]:
    return wait_until(
        lambda: client.get(f"{BASE}/{session_id}").json(), lambda body: body["status"] != "running"
    )


def start(client: TestClient, message: str = "What pipelines exist?") -> str:
    response = client.post(BASE, json={"message": message})
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def test_every_route_refuses_a_bearer_header_even_a_valid_token(browser: TestClient) -> None:
    session_id = start(browser)
    finished(browser, session_id)
    calls: list[tuple[str, str, dict[str, Any]]] = [
        ("POST", BASE, {"json": {"message": "hi"}}),
        ("POST", f"{BASE}/{session_id}/messages", {"json": {"message": "hi"}}),
        ("POST", f"{BASE}/{session_id}/stop", {}),
        ("POST", f"{BASE}/{session_id}/confirm-start", {}),
        ("GET", BASE, {}),
        ("GET", f"{BASE}/{session_id}", {}),
        ("DELETE", f"{BASE}/{session_id}", {}),
    ]
    for method, url, extra in calls:
        refused = browser.request(method, url, headers=HEADERS, **extra)
        assert (refused.status_code, refused.json()["detail"]) == (403, REFUSED), (method, url)
    assert browser.get(f"{BASE}/{session_id}").status_code == 200  # nothing was deleted or changed
    assert len(browser.get(BASE).json()) == 1  # and no second session started


def test_a_managed_token_is_refused_too(browser: TestClient) -> None:
    made = browser.post(
        "/api/credentials/internal",
        json={"type": "api_access_token", "name": "CI_TOKEN", "description": ""},
    )
    assert made.status_code == 201, made.text
    headers = {"Authorization": f"Bearer {made.json()['token']}"}
    refused = browser.get(BASE, headers=headers)
    assert (refused.status_code, refused.json()["detail"]) == (403, REFUSED)


def test_without_any_credential_the_gate_asks_for_a_sign_in(browser: TestClient) -> None:
    anonymous = TestClient(browser.app)  # no cookie, no header; no lifespan is started
    assert anonymous.get(BASE).status_code == 401


def test_the_refusal_is_in_the_security_events(browser: TestClient) -> None:
    browser.post(BASE, headers=HEADERS, json={"message": "hi"})
    events = browser.get("/api/security-events").json()
    assert any(e["action"] == "assistant.start" and e["outcome"] == "refused" for e in events)


def test_the_paths_are_not_on_v1_nor_in_the_mcp_server(browser: TestClient) -> None:
    schema = browser.get("/openapi.json").json()
    assert [p for p in schema["paths"] if "assistant" in p and not p.startswith("/api/assistant/")]
    assert [p for p in schema["paths"] if p.startswith("/api/assistant/")]
    assert not [p for p in schema["paths"] if p.startswith("/api/v1/") and "assistant" in p]
    assert browser.get("/api/v1/assistant/sessions", headers=HEADERS).status_code == 404
    listed = browser.post(
        "/mcp",
        headers={**HEADERS, "Accept": "application/json, text/event-stream"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
    )
    assert listed.status_code == 200, listed.text
    names = {t["name"] for t in listed.json()["result"]["tools"]}
    assert names  # the server answers, and none of its tools is the assistant
    assert not [n for n in names if "assistant" in n]
    assert browser.get("/mcp/assistant/sessions", headers=HEADERS).status_code in (404, 405)


def test_a_session_runs_with_the_fake_model_and_is_read(browser: TestClient, llm: FakeLlm) -> None:
    llm.script = [(200, TOOL_CALL), (200, completion("There are none yet."))]
    session_id = start(browser)
    done = finished(browser, session_id)
    assert done["status"] == "done" and done["error"] is None
    assert done["title"] == "What pipelines exist?"
    assert [m["role"] for m in done["messages"]] == ["user", "assistant", "tool", "assistant"]
    assert done["messages"][0]["text"] == "What pipelines exist?"
    assert done["messages"][1]["tool_calls"] == [
        {"name": "list_pipelines", "arguments": "{}", "ok": True}
    ]
    assert done["messages"][3]["text"] == "There are none yet."
    assert done["tokens_in"] > 0 or done["tokens_out"] >= 0
    listed = browser.get(BASE).json()
    assert [(s["id"], s["status"]) for s in listed] == [(session_id, "done")]
    assert "messages" not in listed[0]


def test_the_transcript_carries_the_split_of_each_round_for_the_page(
    browser: TestClient, llm: FakeLlm
) -> None:
    llm.script = [
        (200, TOOL_CALL),
        (
            200,
            completion("There are none yet.", usage={"prompt_tokens": 40, "completion_tokens": 5}),
        ),
    ]
    done = finished(browser, start(browser))
    rounds = [m for m in done["messages"] if m["role"] == "assistant"]
    assert [(m["prompt_tokens"], m["completion_tokens"]) for m in rounds] == [(11, 7), (40, 5)]
    assert [m["role"] for m in done["messages"] if m["prompt_tokens"] is not None] == [
        "assistant",
        "assistant",
    ]
    user = done["messages"][0]
    assert (user["prompt_tokens"], user["completion_tokens"]) == (None, None)


def test_a_message_continues_a_finished_session(browser: TestClient, llm: FakeLlm) -> None:
    llm.script = [(200, completion("first answer")), (200, completion("second answer"))]
    session_id = start(browser)
    finished(browser, session_id)
    sent = browser.post(f"{BASE}/{session_id}/messages", json={"message": "and more?"})
    assert (sent.status_code, sent.json()) == (202, {"id": session_id, "status": "running"})
    done = finished(browser, session_id)
    assert [m["text"] for m in done["messages"] if m["role"] != "tool"] == [
        "What pipelines exist?",
        "first answer",
        "and more?",
        "second answer",
    ]
    missing = browser.post(f"{BASE}/nope/messages", json={"message": "hi"})
    assert (missing.status_code, missing.json()["detail"]) == (404, "No such session")


def test_a_second_start_while_one_runs_is_409_and_a_message_too(
    browser: TestClient, llm: FakeLlm
) -> None:
    llm.script = [(200, completion("slow"), None, 1.5)]
    session_id = start(browser)
    busy = browser.post(BASE, json={"message": "another"})
    assert (busy.status_code, busy.json()["detail"]) == (
        409,
        "A session of the assistant is running already",
    )
    running = browser.post(f"{BASE}/{session_id}/messages", json={"message": "more"})
    assert (running.status_code, running.json()["detail"]) == (
        409,
        "A session of the assistant is running already",
    )
    assert finished(browser, session_id)["status"] == "done"


@pytest.mark.parametrize(
    ("message", "reason"),
    [
        ("", "at least 1 character"),
        ("   ", "The message is empty"),
        ("x" * (BODY_MAX_LENGTH + 1), f"at most {BODY_MAX_LENGTH} characters"),
    ],
)
def test_an_empty_or_too_long_message_is_422(
    browser: TestClient, message: str, reason: str
) -> None:
    response = browser.post(BASE, json={"message": message})
    assert response.status_code == 422
    assert reason in str(response.json()["detail"])
    assert browser.get(BASE).json() == []
    assert start(browser, "x" * BODY_MAX_LENGTH)  # the limit itself is allowed


def test_the_limit_of_a_message_is_the_limit_of_a_card_body_and_a_comment(
    browser: TestClient,
) -> None:
    """One value for all three (card #429), and the window reads it from the options instead of keeping its own copy."""
    from openartifact.api.assistant_chat import MESSAGE_MAX
    from openartifact.comments import schemas as comments
    from openartifact.tasks import schemas as tasks

    assert MESSAGE_MAX == tasks.BODY_MAX_LENGTH == comments.BODY_MAX_LENGTH == BODY_MAX_LENGTH
    assert BODY_MAX_LENGTH > 14_531  # the comment of card #264 fits
    options = browser.get("/api/settings/assistant/options").json()
    assert options["message_max"] == BODY_MAX_LENGTH
    session_id = start(browser)
    finished(browser, session_id)
    follow_up = browser.post(
        f"{BASE}/{session_id}/messages", json={"message": "x" * (BODY_MAX_LENGTH + 1)}
    )
    assert follow_up.status_code == 422
    assert f"at most {BODY_MAX_LENGTH} characters" in str(follow_up.json()["detail"])


def test_a_long_message_arrives_whole_at_the_model(browser: TestClient, llm: FakeLlm) -> None:
    text = "".join(f"{n % 10}" for n in range(14_531))  # the length of the comment of card #264
    session_id = start(browser, text)
    assert finished(browser, session_id)["status"] == "done"
    sent = llm.hits[-1]["json"]["messages"]
    assert sent[-1] == {"role": "user", "content": text}


def test_an_assistant_that_is_not_set_up_says_why(browser: TestClient) -> None:
    provider_id = browser.get(SETTING).json()["provider_id"]
    removed = browser.delete(f"/api/providers/{provider_id}")  # the saved choice now points nowhere
    assert removed.status_code == 204, removed.text
    response = browser.post(BASE, json={"message": "hi"})
    assert response.status_code == 422
    assert response.json()["detail"].startswith("Provider: ")
    assert browser.get(BASE).json() == []


def test_the_open_instance_has_no_bearer_to_refuse(migrated_settings: Settings) -> None:
    with TestClient(_create_app(migrated_settings)) as open_client:
        response = open_client.post(BASE, json={"message": "hi"})
        assert response.status_code == 422  # past the gate, stopped by the missing provider
        assert response.json()["detail"].startswith("Provider: ")


def test_stop_ends_a_running_session_and_refuses_a_finished_one(
    browser: TestClient, llm: FakeLlm
) -> None:
    llm.script = [(200, TOOL_CALL), (200, completion("late"), None, 5)]
    session_id = start(browser)
    wait_until(lambda: len(llm.completions()), lambda n: n == 2)
    stopped = browser.post(f"{BASE}/{session_id}/stop")
    assert (stopped.status_code, stopped.json()) == (200, {"id": session_id, "status": "stopped"})
    again = browser.post(f"{BASE}/{session_id}/stop")
    assert (again.status_code, again.json()["detail"]) == (409, "The session is not running")
    assert browser.post(f"{BASE}/nope/stop").status_code == 404


def test_delete_refuses_a_running_session_and_removes_a_finished_one(
    browser: TestClient, llm: FakeLlm
) -> None:
    llm.script = [(200, completion("slow"), None, 1.5)]
    session_id = start(browser)
    refused = browser.delete(f"{BASE}/{session_id}")
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "The session is running: stop it first",
    )
    finished(browser, session_id)
    assert browser.delete(f"{BASE}/{session_id}").status_code == 204
    assert browser.get(f"{BASE}/{session_id}").status_code == 404
    assert browser.delete(f"{BASE}/{session_id}").status_code == 404


def test_clearing_the_history_removes_every_finished_session_and_never_a_running_one(
    browser: TestClient, llm: FakeLlm
) -> None:
    older = start(browser, "first")
    finished(browser, older)
    newer = start(browser, "second")
    finished(browser, newer)
    llm.script = [(200, completion("slow"), None, 1.5)]
    running = start(browser, "third")

    cleared = browser.delete(BASE)

    assert (cleared.status_code, cleared.json()) == (200, {"deleted": 2})
    assert [s["id"] for s in browser.get(BASE).json()] == [running]
    assert browser.get(f"{BASE}/{older}").status_code == 404
    assert browser.get(f"{BASE}/{running}").status_code == 200
    finished(browser, running)
    assert browser.delete(BASE).json() == {"deleted": 1}, "the one that ended meanwhile goes now"
    assert browser.delete(BASE).json() == {"deleted": 0}
    assert browser.get(BASE).json() == []


def test_clearing_the_history_is_refused_for_a_bearer_header_and_changes_nothing(
    browser: TestClient,
) -> None:
    session_id = start(browser)
    finished(browser, session_id)
    refused = browser.delete(BASE, headers=HEADERS)
    assert (refused.status_code, refused.json()["detail"]) == (403, REFUSED)
    assert [s["id"] for s in browser.get(BASE).json()] == [session_id]


def test_confirm_start_grants_exactly_one_start_to_a_running_session(
    browser: TestClient, llm: FakeLlm
) -> None:
    llm.script = [(200, completion("slow"), None, 1.5)]
    session_id = start(browser)
    assert consume_start(session_id) is False  # nothing before the click
    confirmed = browser.post(f"{BASE}/{session_id}/confirm-start")
    assert (confirmed.status_code, confirmed.json()) == (
        200,
        {"id": session_id, "status": "running"},
    )
    assert (
        browser.post(f"{BASE}/{session_id}/confirm-start").status_code == 200
    )  # a second click is no second start
    assert consume_start(session_id) is True
    assert consume_start(session_id) is False
    finished(browser, session_id)


def test_confirm_start_refuses_a_finished_or_unknown_session(
    browser: TestClient, llm: FakeLlm
) -> None:
    llm.script = [(200, completion("done"))]
    session_id = start(browser)
    finished(browser, session_id)
    over = browser.post(f"{BASE}/{session_id}/confirm-start")
    assert (over.status_code, over.json()["detail"]) == (409, "The session is not running")
    assert consume_start(session_id) is False
    unknown = browser.post(f"{BASE}/nope/confirm-start")
    assert (unknown.status_code, unknown.json()["detail"]) == (404, "No such session")
    assert consume_start("nope") is False


def test_start_and_confirm_start_are_security_events(browser: TestClient, llm: FakeLlm) -> None:
    llm.script = [(200, completion("slow"), None, 1.5)]
    session_id = start(browser)
    browser.post(f"{BASE}/{session_id}/confirm-start")
    finished(browser, session_id)
    events = browser.get("/api/security-events").json()
    seen = [
        (e["action"], e["outcome"], e["target"])
        for e in events
        if e["action"].startswith("assistant.")
    ]
    assert ("assistant.start", "ok", "") in seen
    assert ("assistant.confirm_start", "ok", session_id) in seen


def test_a_message_with_confirm_start_holds_a_token_for_its_run_only(
    browser: TestClient, llm: FakeLlm
) -> None:
    llm.script = [(200, completion("first")), (200, completion("slow"), None, 1.5)]
    session_id = start(browser)
    finished(browser, session_id)
    sent = browser.post(
        f"{BASE}/{session_id}/messages", json={"message": "Yes, start it.", "confirm_start": True}
    )
    assert (sent.status_code, sent.json()) == (202, {"id": session_id, "status": "running"})
    seen = [(e["action"], e["target"]) for e in browser.get("/api/security-events").json()]
    assert ("assistant.confirm_start", session_id) in seen
    assert (
        has_start(session_id) is True
    )  # granted before the first model turn, the model is still answering
    finished(browser, session_id)
    assert has_start(session_id) is False  # revoked with the end of the run
    # a plain message, and one with the flag explicitly off, carry no token
    llm.script = [(200, completion("slow"), None, 1.0), (200, completion("slow"), None, 1.0)]
    browser.post(f"{BASE}/{session_id}/messages", json={"message": "No, do not start it."})
    assert has_start(session_id) is False
    finished(browser, session_id)
    browser.post(f"{BASE}/{session_id}/messages", json={"message": "again", "confirm_start": False})
    assert has_start(session_id) is False
    finished(browser, session_id)


def test_confirm_start_in_a_message_is_a_boolean_and_not_for_a_bearer(
    browser: TestClient, llm: FakeLlm
) -> None:
    llm.script = [(200, completion("done"))]
    session_id = start(browser)
    finished(browser, session_id)
    bad = browser.post(
        f"{BASE}/{session_id}/messages", json={"message": "x", "confirm_start": "maybe"}
    )
    assert bad.status_code == 422
    assert has_start(session_id) is False
    refused = browser.post(
        f"{BASE}/{session_id}/messages",
        json={"message": "x", "confirm_start": True},
        headers=HEADERS,
    )
    assert (refused.status_code, refused.json()["detail"]) == (403, REFUSED)
    assert has_start(session_id) is False
    # a confirmation for a session that is busy is refused and leaves nothing behind
    llm.script = [(200, completion("slow"), None, 1.0)]
    browser.post(f"{BASE}/{session_id}/messages", json={"message": "go"})
    busy = browser.post(
        f"{BASE}/{session_id}/messages", json={"message": "Yes", "confirm_start": True}
    )
    assert busy.status_code == 409 and has_start(session_id) is False
    finished(browser, session_id)
