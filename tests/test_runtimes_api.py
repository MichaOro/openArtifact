"""Install, update and roll back the external CLIs from the settings page (ADR-116, addendum 2): the endpoints, who may use them,
the button logic they report and what a double click does. The runner is a stand-in that keeps a small tools volume."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.agents.external import management
from openartifact.agents.external.management import RuntimeManager
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.runtime.base import Job
from openartifact.runtime.protocol import JobOutcome, StreamOutput
from tests.agent_support import HEADERS, SECURE

TOKEN = SECURE["api_token"]


class Volume:
    """A tools volume as the runner's jobs see it: ``versions`` per CLI, the active one and the previous one."""

    name = "volume"

    def __init__(self, **clis: tuple[str | None, str | None]) -> None:
        self.state = {cli: {"active": a, "previous": p} for cli, (a, p) in clis.items()}
        self.jobs: list[Job] = []
        self.release: asyncio.Event | None = None
        self.fail: str | None = None

    async def run(self, job: Job) -> JobOutcome:
        self.jobs.append(job)
        if job.policy.job_kind == "install":
            if self.release is not None:
                await self.release.wait()
            if self.fail:
                return JobOutcome(exit_code=1, stderr=StreamOutput(head=self.fail, tail=self.fail))
            cli = job.env["INSTALL_CLI"]
            entry = self.state.setdefault(cli, {"active": None, "previous": None})
            if job.env["INSTALL_ACTION"] == "install":
                entry["previous"], entry["active"] = entry["active"], job.env["INSTALL_VERSION"]
            else:
                entry["active"], entry["previous"] = entry["previous"], None
            status = {
                "active": entry["active"],
                "previous": entry["previous"],
                "installed": [{"version": v} for v in (entry["active"], entry["previous"]) if v],
            }
            text = "OA-INSTALL-RESULT " + json.dumps(status) + "\n"
            return JobOutcome(exit_code=0, stdout=StreamOutput(head=text, tail=text))
        clis = {
            cli: {
                "status": {
                    "active": e["active"],
                    "previous": e["previous"],
                    "installed": [{"version": v} for v in (e["active"], e["previous"]) if v],
                },
                "binary": e["active"],
            }
            for cli, e in self.state.items()
        }
        text = (
            "OA-TOOLS " + json.dumps({"mounted": True, "entries": list(clis), "clis": clis}) + "\n"
        )
        return JobOutcome(exit_code=0, stdout=StreamOutput(head=text, tail=text))


@pytest.fixture
def volume() -> Volume:
    return Volume(**{"claude-code": (None, None)})


@pytest.fixture
def api(
    migrated_settings: Settings, volume: Volume, monkeypatch: pytest.MonkeyPatch
) -> Generator[TestClient, None, None]:
    async def reachable(socket: Any) -> bool:
        return True

    monkeypatch.setattr(management, "runner_reachable", reachable)
    settings = migrated_settings.model_copy(
        update={
            **SECURE,
            "code_runtime": "sandbox",
            "external_agents_network_allowed": True,
            "external_claude_code_version": "2.1.326",
            "external_opencode_version": "1.19.6",
        }
    )
    with TestClient(_create_app(settings)) as client:
        client.app.state.runtimes = RuntimeManager(settings, volume)  # type: ignore[attr-defined]
        client.headers.update(HEADERS)
        yield client


def _row(client: TestClient, runtime: str = "claude_code") -> dict[str, Any]:
    found = client.get("/api/settings/runtimes")
    assert found.status_code == 200, found.text
    return next(r for r in found.json() if r["runtime"] == runtime)  # type: ignore[no-any-return]


def test_nothing_installed_offers_an_install_of_the_pinned_version(api: TestClient) -> None:
    row = _row(api)
    assert (row["state"], row["installed"], row["pinned"], row["can_install"]) == (
        "not_installed",
        None,
        "2.1.326",
        True,
    )
    assert row["reason"] is None and row["can_rollback"] is False
    assert _row(api, "opencode")["pinned"] == "1.19.6"


def test_an_install_installs_the_pinned_version_only_and_the_row_becomes_up_to_date(
    api: TestClient, volume: Volume
) -> None:
    done = api.post("/api/settings/runtimes/claude_code/install", json={"version": "9.9.9"})
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["ok"] is True and body["error"] is None
    assert (body["runtime"]["state"], body["runtime"]["installed"]) == ("up_to_date", "2.1.326")
    [job] = [j for j in volume.jobs if j.policy.job_kind == "install"]
    assert dict(job.env) == {  # the request named another version: it is not what was ordered
        "INSTALL_CLI": "claude-code",
        "INSTALL_VERSION": "2.1.326",
        "INSTALL_ACTION": "install",
    }
    assert _row(api)["can_install"] is False  # up to date: the button is off


def test_an_older_installed_version_is_an_update_and_the_old_one_stays_for_a_rollback(
    api: TestClient, volume: Volume
) -> None:
    volume.state["claude-code"] = {"active": "2.1.300", "previous": None}
    assert (_row(api)["state"], _row(api)["can_install"]) == ("update_available", True)
    api.post("/api/settings/runtimes/claude_code/install")
    row = _row(api)
    assert (row["state"], row["installed"], row["previous"], row["can_rollback"]) == (
        "up_to_date",
        "2.1.326",
        "2.1.300",
        True,
    )
    back = api.post("/api/settings/runtimes/claude_code/rollback").json()
    assert back["ok"] is True and back["runtime"]["installed"] == "2.1.300"
    assert back["runtime"]["state"] == "update_available"


def test_a_failed_install_answers_with_the_reason_and_changes_nothing(
    api: TestClient, volume: Volume
) -> None:
    volume.fail = "The signature of the manifest does not match"
    body = api.post("/api/settings/runtimes/claude_code/install").json()
    assert body["ok"] is False and body["error"] == "The signature of the manifest does not match"
    assert body["runtime"]["state"] == "not_installed"


def test_while_an_install_runs_a_second_order_is_a_409_and_the_row_says_installing(
    api: TestClient, volume: Volume
) -> None:
    manager: RuntimeManager = api.app.state.runtimes  # type: ignore[attr-defined]
    outcome: dict[str, Any] = {}

    async def scenario() -> None:
        volume.release = asyncio.Event()
        first = asyncio.create_task(manager.install("claude_code"))
        await asyncio.sleep(0.05)
        assert manager.busy
        status = (await manager.status())[0]
        outcome["installing"] = (status.installing, status.can_install)
        try:
            await manager.install("opencode")
        except management.BusyError as busy:
            outcome["second"] = str(busy)
        volume.release.set()
        outcome["first"] = (await first).ok

    asyncio.run(scenario())
    assert outcome == {
        "installing": (True, False),
        "second": "An install is running: wait until it is done",
        "first": True,
    }


def test_the_endpoint_turns_a_busy_manager_into_a_409(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def busy(self: RuntimeManager, runtime: str) -> Any:
        raise management.BusyError("An install is running: wait until it is done")

    monkeypatch.setattr(RuntimeManager, "install", busy)
    response = api.post("/api/settings/runtimes/opencode/install")
    assert response.status_code == 409
    assert response.json()["detail"] == {
        "code": "busy",
        "message": "An install is running: wait until it is done",
    }


def test_the_row_says_why_an_install_is_not_possible_and_names_the_setting(
    migrated_settings: Settings, volume: Volume, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def reachable(socket: Any) -> bool:
        return True

    monkeypatch.setattr(management, "runner_reachable", reachable)
    settings = migrated_settings.model_copy(
        update={**SECURE, "code_runtime": "sandbox", "external_agents_network_allowed": False}
    )
    with TestClient(_create_app(settings)) as client:
        client.app.state.runtimes = RuntimeManager(settings, volume)  # type: ignore[attr-defined]
        client.headers.update(HEADERS)
        row = _row(client)
        assert row["can_install"] is False
        assert "OPENARTIFACT_EXTERNAL_AGENTS_NETWORK_ALLOWED" in row["reason"]
        assert row["reason_code"] == "network_off"
        refused = client.post("/api/settings/runtimes/claude_code/install").json()
        assert (
            refused["ok"] is False
            and "OPENARTIFACT_EXTERNAL_AGENTS_NETWORK_ALLOWED" in refused["error"]
        )
        assert [j for j in volume.jobs if j.policy.job_kind == "install"] == []


def test_without_a_reachable_runner_the_row_names_the_socket(
    migrated_settings: Settings, volume: Volume
) -> None:
    settings = migrated_settings.model_copy(
        update={**SECURE, "code_runtime": "sandbox", "external_agents_network_allowed": True}
    )
    with TestClient(_create_app(settings)) as client:
        client.app.state.runtimes = RuntimeManager(settings, volume)  # type: ignore[attr-defined]
        client.headers.update(HEADERS)
        row = _row(client)
        assert row["can_install"] is False and row["state"] == "not_installed"
        assert "The runner is not reachable" in row["reason"]
        assert row["reason_code"] == "runner_unreachable"


def test_an_unknown_runtime_is_a_404(api: TestClient) -> None:
    assert api.post("/api/settings/runtimes/internal/install").status_code == 404
    assert api.post("/api/settings/runtimes/nope/rollback").status_code == 404
