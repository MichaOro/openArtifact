"""A failed pass of the background cleaning is a finding of the system window (card #294, owner's decision 2026-12-02; ADR-101 and ADR-106
addenda). The same failure is one finding however often it repeats, a pass that works takes it back, an acknowledged one stays acknowledged
while the sentence is the same, and the open pages hear about it through the event ``startup_findings.changed``. No migration: the code of a
finding is a string column."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable, Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import storage
from openartifact.engine.storage import Cleaner
from openartifact.startup_findings import cleaning_failed
from openartifact.startup_findings_service import CHANGED, StartupFindings

BASE = "/api/startup-findings"
REAL_CLEAN = storage.clean


@pytest.fixture
def api(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> Generator[Callable[[], TestClient], None, None]:
    """Starts the application on the same database every time it is called (a restart)."""
    monkeypatch.chdir(migrated_settings.data_dir)
    clients: list[TestClient] = []

    def start() -> TestClient:
        client = TestClient(_create_app(migrated_settings))
        client.__enter__()
        clients.append(client)
        return client

    yield start
    for client in reversed(clients):
        client.__exit__(None, None, None)


def _passes(client: TestClient, monkeypatch: pytest.MonkeyPatch, outcome: str | None) -> None:
    """Run the loop for a moment with every pass due; ``outcome`` is the text of the error every pass fails with, ``None`` lets it work."""
    cleaner: Cleaner = client.app.state.storage  # type: ignore[attr-defined]

    async def broken(*args: Any, **kwargs: Any) -> Any:
        raise OSError(outcome)

    async def always_due(*args: Any, **kwargs: Any) -> bool:
        return True

    monkeypatch.setattr(storage, "clean", REAL_CLEAN if outcome is None else broken)
    monkeypatch.setattr(cleaner, "due", always_due)
    monkeypatch.setattr(cleaner, "_check", 0.01)

    async def loop_a_moment() -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(cleaner.loop(), timeout=0.3)

    assert client.portal is not None
    client.portal.call(loop_a_moment)


def _list(client: TestClient, acknowledged: str = "false") -> list[dict[str, Any]]:
    response = client.get(BASE, params={"acknowledged": acknowledged})
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def test_the_sentence_has_the_kind_and_the_first_line_only_and_is_the_same_for_the_same_failure() -> (
    None
):
    first = cleaning_failed(OSError("disk full\nsecond line with [parameters: ('hunter2',)]"))
    again = cleaning_failed(OSError("disk full\nanother second line"))
    assert first.message == "The automatic data cleaning failed: OSError: disk full"
    assert (first.code, first.severity) == ("cleaning_failed", "warning")
    assert first.fingerprint == again.fingerprint
    assert first.fingerprint != cleaning_failed(OSError("no space")).fingerprint


def test_a_database_error_does_not_carry_its_statement_or_parameters() -> None:
    error = OperationalError(
        "DELETE FROM x WHERE k = ?", {"k": "hunter2-secret"}, Exception("locked")
    )
    assert "hunter2-secret" not in cleaning_failed(error).message


def test_a_failing_pass_makes_one_finding_with_its_reason_however_often_it_fails(
    api: Callable[[], TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    client = api()
    _passes(client, monkeypatch, "the disk said no")
    found = _list(client)
    assert len(found) == 1  # many passes failed in that time, one finding
    assert found[0]["code"] == "cleaning_failed"
    assert found[0]["message"] == "The automatic data cleaning failed: OSError: the disk said no"
    _passes(client, monkeypatch, "the disk said no")
    assert [f["id"] for f in _list(client)] == [found[0]["id"]]


def test_a_pass_that_works_again_takes_the_finding_back(
    api: Callable[[], TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    client = api()
    _passes(client, monkeypatch, "the disk said no")
    assert len(_list(client)) == 1
    _passes(client, monkeypatch, None)
    assert _list(client, "any") == []


def test_an_acknowledged_finding_stays_acknowledged_while_the_sentence_is_the_same(
    api: Callable[[], TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    client = api()
    _passes(client, monkeypatch, "the disk said no")
    assert client.post(f"{BASE}/acknowledge", json={"all": True}).json()["acknowledged"] == 1
    _passes(client, monkeypatch, "the disk said no")
    assert _list(client) == []
    assert len(_list(client, "true")) == 1  # the one row, not a second
    _passes(client, monkeypatch, "another reason")  # another sentence is another finding
    assert [f["message"] for f in _list(client)] == [
        "The automatic data cleaning failed: OSError: another reason"
    ]


def test_a_restart_does_not_delete_a_finding_of_the_running_application(
    api: Callable[[], TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    first = api()
    _passes(first, monkeypatch, "the disk said no")
    before = _list(first)
    first.__exit__(None, None, None)
    second = api()
    assert [f["id"] for f in _list(second)] == [before[0]["id"]]


def test_raising_and_withdrawing_tell_the_open_pages_and_a_repeat_does_not(
    api: Callable[[], TestClient],
) -> None:
    client = api()
    service: StartupFindings = client.app.state.startup_findings  # type: ignore[attr-defined]
    bus = client.app.state.event_bus  # type: ignore[attr-defined]
    queue = bus.subscribe()
    finding = cleaning_failed(OSError("the disk said no"))

    async def sequence() -> list[Any]:
        seen: list[Any] = [await service.raise_one(finding), await service.raise_one(finding)]
        seen.append(await service.withdraw("cleaning_failed"))
        seen.append(await service.withdraw("cleaning_failed"))
        return seen

    try:
        assert client.portal is not None
        assert client.portal.call(sequence) == [True, False, 1, 0]
        events = []
        while not queue.empty():
            events.append(queue.get_nowait())
    finally:
        bus.unsubscribe(queue)
    assert [e.type for e in events] == [CHANGED, CHANGED]  # one for raising, one for withdrawing
