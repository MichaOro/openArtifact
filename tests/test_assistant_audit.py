"""The assistant in the security events (card #288): session id, channel and requester; refused calls; writes, never reads."""

from __future__ import annotations

import json
import time
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact import database
from openartifact.assistant import session as run
from openartifact.assistant.audit import NAME_MAX, REASONS
from openartifact.assistant.freeze import freeze_assistant
from openartifact.assistant.tool import AssistantToolError, WriteBudget
from openartifact.config import Settings
from openartifact.security_events import REFUSALS_PER_MINUTE
from tests.agent_support import HEADERS, SECURE, TOKEN, FakeLlm, completion, fake_llm, make_provider
from tests.test_assistant_session import call, finished, tool_call

URL = "/api/settings/assistant"
SECRET_TEXT = "the-private-text-4f7a9c1e"
TOOLS = ["list_pipelines", "create_artifact", "start_pipeline"]


@pytest.fixture
def llm() -> Generator[FakeLlm, None, None]:
    with fake_llm() as server:
        yield server


@pytest.fixture
def api(migrated_settings: Settings, llm: FakeLlm) -> Generator[TestClient, None, None]:
    with TestClient(_create_app_for(migrated_settings), headers=HEADERS) as c:
        provider = make_provider(c, llm)
        saved = c.put(
            URL, json={"provider_id": provider["id"], "model": "small", "enabled_tools": TOOLS}
        )
        assert saved.status_code == 200, saved.text
        del c.headers["Authorization"]  # the assistant is for the browser: a signed-in session
        assert (
            c.post("/login", data={"token": TOKEN, "next": "/"}, follow_redirects=False).status_code
            == 303
        )
        yield c


def _create_app_for(settings: Settings) -> Any:
    from openartifact.app import _create_app

    return _create_app(settings.model_copy(update=SECURE))


def _writes(client: TestClient, on: bool) -> None:
    current = client.get(URL).json()
    body = {
        "provider_id": current["provider_id"],
        "model": current["model"],
        "enabled_tools": TOOLS,
        "allow_writes": on,
    }
    assert client.put(URL, json=body).status_code == 200


def _events(client: TestClient, prefix: str = "assistant.") -> list[dict[str, Any]]:
    found = client.get("/api/security-events", params={"limit": 500}).json()
    return [e for e in found if e["action"].startswith(prefix)][::-1]


def _session(client: TestClient, llm: FakeLlm, script: list[Any]) -> str:
    llm.script = script
    response = client.post("/api/assistant/sessions", json={"message": "go"})
    assert response.status_code == 201, response.text
    session_id: str = response.json()["id"]
    assert finished(client, session_id).status == "done"
    return session_id


def test_a_refused_call_of_a_tool_that_is_off_names_the_tool_and_the_reason_only(
    api: TestClient, llm: FakeLlm
) -> None:
    session_id = _session(
        api,
        llm,
        [
            (200, tool_call("create_artifact", {"title": SECRET_TEXT, "key": SECRET_TEXT})),
            (200, completion("Not possible.")),
        ],
    )
    refused = _events(api, "assistant.tool_refused")
    assert len(refused) == 1
    event = refused[0]
    assert (event["outcome"], event["target"], event["actor"]) == ("refused", session_id, "session")
    assert event["detail"] == {
        "session_id": session_id,
        "channel": "assistant",
        "requester": "session",
        "tool": "create_artifact",
        "reason": "not_enabled",
    }
    assert SECRET_TEXT not in json.dumps(api.get("/api/security-events").json())


def test_a_name_that_is_no_tool_is_refused_and_the_name_is_cut_and_cleaned(
    api: TestClient, llm: FakeLlm
) -> None:
    odd = "drop table;" + "x" * 200
    _session(api, llm, [(200, tool_call(odd, {})), (200, completion("Done."))])
    detail = _events(api, "assistant.tool_refused")[0]["detail"]
    assert detail["reason"] == "unknown_tool"
    assert detail["tool"].startswith("drop_table_x") and len(detail["tool"]) == NAME_MAX
    assert ";" not in detail["tool"] and " " not in detail["tool"]


def test_arguments_that_are_no_json_object_are_refused_without_their_text(
    api: TestClient, llm: FakeLlm
) -> None:
    _session(
        api,
        llm,
        [(200, tool_call("list_pipelines", f"[{SECRET_TEXT}")), (200, completion("Sorry."))],
    )
    detail = _events(api, "assistant.tool_refused")[0]["detail"]
    assert (detail["tool"], detail["reason"]) == ("list_pipelines", "invalid_arguments")
    assert SECRET_TEXT not in json.dumps(api.get("/api/security-events").json())


def test_a_start_without_the_confirmation_is_a_refused_event(api: TestClient, llm: FakeLlm) -> None:
    _writes(api, True)
    session_id = _session(
        api,
        llm,
        [(200, tool_call("start_pipeline", {"artifact": "1"})), (200, completion("Ask first."))],
    )
    detail = _events(api, "assistant.tool_refused")[0]["detail"]
    assert detail["tool"] == "start_pipeline" and detail["reason"] == "needs_confirmation"
    assert detail["session_id"] == session_id


def test_the_write_limit_is_a_refusal_with_its_reason() -> None:
    budget = WriteBudget(1)
    budget.spend()
    with pytest.raises(AssistantToolError, match="write limit") as caught:
        budget.spend()
    assert caught.value.reason == "write_limit" and "write_limit" in REASONS


def test_a_successful_write_carries_the_session_id_and_a_read_leaves_nothing(
    api: TestClient, llm: FakeLlm
) -> None:
    _writes(api, True)
    session_id = _session(
        api,
        llm,
        [
            (200, tool_call("list_pipelines", {}, "c1")),
            (200, tool_call("create_artifact", {"title": SECRET_TEXT}, "c2")),
            (200, completion("Made it.")),
        ],
    )
    events = _events(api, "assistant.tool_")
    assert [(e["action"], e["outcome"], e["target"]) for e in events] == [
        ("assistant.tool_write", "ok", session_id)
    ]
    assert events[0]["detail"] == {
        "session_id": session_id,
        "channel": "assistant",
        "requester": "session",
        "tool": "create_artifact",
    }
    assert SECRET_TEXT not in json.dumps(api.get("/api/security-events").json())


def test_a_loop_of_refused_calls_is_throttled_in_the_table(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def work() -> None:
        async with database.new_session() as db:
            frozen = await freeze_assistant(db)
        box = run.build_toolbox(api.app, frozen, session_id="loop", requester="session")  # type: ignore[arg-type]
        for number in range(REFUSALS_PER_MINUTE + 10):
            await box.call(f"c{number}", "nothing_like_it", "{}")

    # the budget is one per minute of the clock: a loop that runs across a minute boundary would get a second one
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now)
    call(api, work)
    stored = [e for e in _events(api) if e["action"] == "assistant.tool_refused"]
    assert len(stored) == REFUSALS_PER_MINUTE
    # the first refusal of the next minute is stored and says how many were not stored
    later = now + 120
    monkeypatch.setattr(time, "time", lambda: later)
    call(api, lambda: _one_more(api))
    summary = [e for e in _events(api, "events.") if e["action"] == "events.suppressed"]
    assert summary and summary[-1]["detail"] == {"refusals_not_stored": 10, "source": "assistant"}


async def _one_more(api: TestClient) -> None:
    async with database.new_session() as db:
        frozen = await freeze_assistant(db)
    box = run.build_toolbox(api.app, frozen, session_id="loop", requester="session")  # type: ignore[arg-type]
    await box.call("c", "nothing_like_it", "{}")


def test_the_existing_events_keep_their_names_and_gain_the_session_fields(
    api: TestClient, llm: FakeLlm
) -> None:
    created = api.post("/api/assistant/sessions", json={"message": "hello"})
    session_id = created.json()["id"]
    llm.script = [(200, completion("Hi."))]
    finished(api, session_id)
    sent = api.post(
        f"/api/assistant/sessions/{session_id}/messages",
        json={"message": "again", "confirm_start": True},
    )
    assert sent.status_code == 202, sent.text
    finished(api, session_id)
    confirm = [e for e in _events(api) if e["action"] == "assistant.confirm_start"]
    assert confirm and confirm[0]["target"] == session_id and confirm[0]["outcome"] == "ok"
    assert confirm[0]["detail"]["with_message"] is True
    assert confirm[0]["detail"]["session_id"] == session_id
    assert confirm[0]["detail"]["channel"] == "assistant"
    start = next(e for e in _events(api) if e["action"] == "assistant.start")
    assert start["detail"]["session_id"] == session_id and start["detail"]["status"] == 201
    # the settings event of the fixture's PUT is as before: no session fields, because there is no session
    settings = _events(api, "settings.assistant")
    assert settings and settings[0]["detail"] == {"status": 200, "path": URL}
