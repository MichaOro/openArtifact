"""The shell's state is in the first HTML (web/shell_state.py, templates/components/shell_state.html): the emergency stop as a visible banner, and
what was missed on watched cards and the unseen findings of the start as a block the page reads without asking. Each part is the answer of its own
route; a part that does not apply to the request is left out so the page asks as before."""

from __future__ import annotations

import html
import json
import re
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact import identity
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.identity import ActingPerson, Evidence
from openartifact.startup_findings import cleaning_failed
from tests.helpers import make_task

TOKEN = "shell-state-token-" + "x" * 20
ADMIN = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json, text/event-stream"}
PAGES = ["/", "/pipelines", "/actions", "/guards", "/executions", "/agents", "/settings/personal"]


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=ADMIN) as c:
        yield c


def _block(page: str) -> dict[str, Any] | None:
    found = re.search(
        r'<script type="application/json" id="shell-state">(.*?)</script>', page, re.S
    )
    return json.loads(found.group(1)) if found else None


def _banner(page: str) -> str:
    found = re.search(r"<div class=\"stop-banner\"[^>]*>", page)
    assert found, "the banner is on every page"
    return found.group(0)


def _stop(client: TestClient, active: bool) -> None:
    client.put("/api/settings/personal", json={"show_stop_switch": True}).raise_for_status()
    client.put("/api/settings/stop", json={"active": active}).raise_for_status()


def _finding(client: TestClient) -> None:
    service = client.app.state.startup_findings  # type: ignore[attr-defined]
    assert client.portal is not None
    client.portal.call(service.raise_one, cleaning_failed(OSError("the disk said no")))


def _miss(client: TestClient) -> None:
    task = make_task(client, "One")
    client.put(f"/api/tasks/{task['id']}/watch", json={"types": ["title"]}).raise_for_status()
    client.patch(f"/api/tasks/{task['id']}", json={"title": "One!"}).raise_for_status()


def test_the_banner_is_visible_in_the_first_html_while_stop_is_on_and_hidden_while_it_is_off(
    api: TestClient,
) -> None:
    for path in PAGES:
        assert " hidden" in _banner(api.get(path).text), path
    _stop(api, True)
    for path in PAGES:
        page = api.get(path).text
        assert "hidden" not in _banner(page).replace("aria-live", ""), path
        assert "data-stopped" in page.split("<body>")[0], "the root says it too"
        assert "data-stop-off hidden" not in page, "the switch is offered, so the button is"
    _stop(api, False)
    assert "data-stopped" not in api.get("/").text


def test_the_button_is_not_there_when_the_switch_is_not_offered(api: TestClient) -> None:
    _stop(api, True)
    assert api.put("/api/settings/personal", json={"show_stop_switch": True}).status_code == 200
    page = api.get("/").text
    assert "data-stop-off>" in page  # offered
    api.put("/api/settings/stop", json={"active": False}).raise_for_status()
    api.put("/api/settings/personal", json={"show_stop_switch": False}).raise_for_status()
    assert "data-stop-off hidden>" in api.get("/").text


def test_each_part_of_the_block_equals_the_answer_of_its_own_route(api: TestClient) -> None:
    _stop(api, True)
    _finding(api)
    _miss(api)
    block = _block(api.get("/").text)
    assert block is not None
    assert block["stop"] == api.get("/api/settings/stop").json()
    assert block["missed"] == api.get("/api/notifications/missed").json()
    assert block["findings"] == api.get("/api/startup-findings").json()
    assert block["missed"]["total"] == 1
    assert "cleaning_failed" in {f["code"] for f in block["findings"]}
    assert block["stop"]["active"] is True


def test_the_block_is_safe_for_a_script_element(api: TestClient) -> None:
    _finding(api)
    page = api.get("/").text
    inside = re.search(r'id="shell-state">(.*?)</script>', page, re.S)
    assert inside and "<" not in inside.group(1) and "&" not in inside.group(1)
    assert html.unescape(inside.group(1)) == inside.group(1)


def test_a_request_without_an_acting_person_gets_no_missed_part(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def nobody(evidence: Evidence) -> ActingPerson | None:
        return None

    monkeypatch.setattr(identity, "default_resolver", nobody)
    block = _block(api.get("/").text)
    assert block is not None and "missed" not in block and "stop" in block


def test_a_managed_token_is_not_the_operator_and_gets_no_findings(api: TestClient) -> None:
    _finding(api)
    made = api.post(
        "/api/credentials/internal",
        json={"type": "api_access_token", "name": "CI_TOKEN", "description": ""},
    )
    assert made.status_code == 201, made.text
    page = api.get("/", headers={"Authorization": f"Bearer {made.json()['token']}"})
    assert (
        api.get(
            "/api/startup-findings", headers={"Authorization": f"Bearer {made.json()['token']}"}
        ).status_code
        == 403
    )
    block = _block(page.text)
    assert block is not None and "findings" not in block


def test_the_sign_in_page_carries_no_shell_state(migrated_settings: Settings) -> None:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings)) as bare:
        page = bare.get("/login")
        assert page.status_code == 200
        assert "shell-state" not in page.text and "stop-banner" not in page.text


def test_the_pages_stay_no_store(api: TestClient) -> None:
    assert api.get("/").headers["cache-control"] == "no-store"


def test_the_block_carries_the_mark_of_the_switch_and_it_changes_with_the_state(
    api: TestClient,
) -> None:
    off = _block(api.get("/").text)
    assert off is not None
    _stop(api, True)
    on = _block(api.get("/").text)
    assert on is not None
    assert off["stop_mark"] != on["stop_mark"]


async def test_the_stream_opened_with_a_stale_mark_starts_with_the_state_and_with_the_current_one_does_not(
    api: TestClient,
) -> None:
    from types import SimpleNamespace

    from openartifact.api.events import _opening

    app: Any = api.app
    request = SimpleNamespace(app=app)
    current = (await app.state.artifacts.stop_switch_state()).mark()
    assert await _opening(request, current)() is None  # type: ignore[arg-type, misc]
    assert _opening(request, None) is None  # type: ignore[arg-type]
    api.put("/api/settings/personal", json={"show_stop_switch": True}).raise_for_status()
    api.put("/api/settings/stop", json={"active": True}).raise_for_status()
    frame = await _opening(request, current)()  # type: ignore[arg-type, misc]
    assert frame is not None and frame.startswith("event: settings.changed\n")
    sent = json.loads(frame.split("data: ")[1])
    assert sent == {"stop": api.get("/api/settings/stop").json()}
