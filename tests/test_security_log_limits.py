"""The security log keeps the application running (ADR-080): a flood of refusals of nobody known is summed up in one event, an event that cannot be
stored never breaks the request it describes, and old events are pruned as the log grows."""

from __future__ import annotations

import logging
from collections.abc import Callable, Coroutine
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from openartifact.security_events import REFUSALS_PER_MINUTE, SecurityLog


def _log(client: TestClient) -> SecurityLog:
    log: SecurityLog = client.app.state.security_log  # type: ignore[attr-defined]
    return log


def _run[T](client: TestClient, work: Callable[[], Coroutine[Any, Any, T]]) -> T:
    assert client.portal is not None
    result: T = client.portal.call(work)
    return result


def test_refusals_of_nobody_known_beyond_the_budget_are_summed_up_by_the_next_event_of_nobody_known(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # one minute for the whole test
    monkeypatch.setattr("openartifact.security_events.time.time", lambda: 1_000_000.0)
    log = _log(client)

    async def flood() -> list[Any]:
        for _ in range(REFUSALS_PER_MINUTE + 3):
            await log.record("auth.refused", "refused", who="anonymous")
        await log.record("auth.sign_in", "ok", who="anonymous")
        return await log.list(limit=500)

    events = _run(client, flood)
    refused = [e for e in events if e.action == "auth.refused"]
    assert len(refused) == REFUSALS_PER_MINUTE  # the budget of the minute, no more
    (summary,) = [e for e in events if e.action == "events.suppressed"]
    assert (summary.actor, summary.outcome, summary.detail) == (
        "system",
        "ok",
        {"refusals_not_stored": 3},
    )
    assert not log._dropped  # the count starts again (per budget since card #288)


def test_a_known_actors_refusal_never_uses_the_budget_of_nobody_known(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("openartifact.security_events.time.time", lambda: 2_000_000.0)
    log = _log(client)

    async def work() -> int:
        for _ in range(REFUSALS_PER_MINUTE + 3):
            await log.record("credential.delete", "refused", who="token:CI")
        return len([e for e in await log.list(limit=500) if e.actor == "token:CI"])

    assert _run(client, work) == REFUSALS_PER_MINUTE + 3
    assert not log._dropped


class _Broken:
    """A session opener whose database is gone."""

    def __init__(self, error: Exception) -> None:
        self.error = error

    def __call__(self) -> Any:
        raise self.error


async def test_an_event_that_cannot_be_stored_is_logged_and_never_breaks_the_request(
    caplog: pytest.LogCaptureFixture,
) -> None:
    log = SecurityLog(_Broken(RuntimeError("disk full")))
    with caplog.at_level(logging.ERROR, logger="openartifact.security_events"):
        await log.record("credential.create", "ok", "API_KEY")  # does not raise
    assert "A security event could not be stored" in caplog.text and "disk full" in caplog.text
    assert log._written == 0


async def test_every_thousandth_stored_event_prunes_the_old_ones(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = _log(client)
    pruned: list[bool] = []

    async def prune() -> int:
        pruned.append(True)
        return 0

    monkeypatch.setattr(log, "prune", prune)
    log._written = 998

    async def work() -> None:
        await log.record("credential.create", "ok")
        assert pruned == []
        await log.record("credential.create", "ok")

    _run(client, work)
    assert pruned == [True] and log._written == 1000


async def test_pruning_before_the_database_is_migrated_deletes_nothing_and_says_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    log = SecurityLog(_Broken(OperationalError("DELETE", {}, Exception("no such table"))))
    with caplog.at_level(logging.ERROR, logger="openartifact.security_events"):
        assert await log.prune() == 0
    assert caplog.text == ""


async def test_pruning_that_fails_for_another_reason_is_logged_and_deletes_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    log = SecurityLog(_Broken(RuntimeError("locked")))
    with caplog.at_level(logging.ERROR, logger="openartifact.security_events"):
        assert await log.prune() == 0
    assert "Old security events could not be deleted" in caplog.text and "locked" in caplog.text
