"""A refused distribution is a startup finding, and a fail-closed slot that a foreign distribution cannot build refuses that whole
distribution (ADR-131, add. 10; card #295). The host's own failure is no start with one sentence and the exit code 2."""

from __future__ import annotations

from collections.abc import Callable, Generator
from typing import Any

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from openartifact.app import _create_app, create_app
from openartifact.config import Settings
from openartifact.distribution import DISTRIBUTION
from openartifact_core import (
    ERROR_HANDLERS_SLOT,
    MIDDLEWARE_SLOT,
    ROUTERS_SLOT,
    SERVICES_SLOT,
    Distribution,
    DistributionContext,
    ErrorHandler,
    Middleware,
    Service,
)

BASE = "/api/startup-findings"


def _router() -> APIRouter:
    router = APIRouter()

    @router.get("/notes")
    async def notes() -> dict[str, str]:
        return {"notes": "here"}

    return router


def _boom(app: FastAPI) -> Any:
    raise RuntimeError("tok-s3cr3t-in-the-message")


class Noop:
    def __init__(self, app: Any, **options: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        await self.app(scope, receive, send)


def foreign(
    name: str = "notes", *, extra: Callable[[DistributionContext], None] = lambda ctx: None
) -> Distribution:
    """A distribution with a router, a service and whatever ``extra`` adds."""

    def register(ctx: DistributionContext) -> None:
        ctx.contribute(ROUTERS_SLOT, "notes", _router(), order=500)
        ctx.contribute(
            SERVICES_SLOT, "notes_box", Service("notes_box", lambda app: object()), order=500
        )
        extra(ctx)

    return Distribution(name, "0.7", register, needs=("openartifact",))


@pytest.fixture
def start(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> Generator[Callable[..., TestClient], None, None]:
    def make(*found: Distribution) -> TestClient:
        monkeypatch.setattr("openartifact.distribution.discover", lambda group: list(found))
        monkeypatch.chdir(migrated_settings.data_dir)
        client = TestClient(_create_app(migrated_settings))
        client.__enter__()
        started.append(client)
        return client

    started: list[TestClient] = []
    yield make
    for client in reversed(started):
        client.__exit__(None, None, None)


def findings(client: TestClient) -> list[dict[str, Any]]:
    response = client.get(BASE)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def test_a_distribution_that_works_is_no_finding(start: Callable[..., TestClient]) -> None:
    client = start(foreign())
    assert client.get("/notes").json() == {"notes": "here"}
    assert findings(client) == []


@pytest.mark.parametrize(
    ("slot", "value"),
    [
        (MIDDLEWARE_SLOT, Middleware(Noop, _boom)),
        (MIDDLEWARE_SLOT, "not a middleware"),
        (ERROR_HANDLERS_SLOT, ErrorHandler(ValueError, _boom)),
        (SERVICES_SLOT, Service("broken", _boom)),
    ],
    ids=["middleware-factory", "middleware-wrong-value", "error-handler-factory", "service"],
)
def test_a_foreign_distribution_that_cannot_be_built_is_refused_whole(
    start: Callable[..., TestClient], slot: str, value: Any
) -> None:
    bad = foreign(extra=lambda ctx: ctx.contribute(slot, "bad", value, order=500))
    client = start(bad)
    assert client.get("/notes").status_code == 404  # none of its routes
    state = client.app.state  # type: ignore[attr-defined]
    assert not hasattr(state, "notes_box")  # nor its services
    assert [r.name for r in state.core.refused] == ["notes"]
    (found,) = findings(client)
    assert found["code"] == "distribution_refused"
    assert found["severity"] == "warning"
    assert found["subject"] == "notes"
    assert "notes 0.7" in found["message"]
    assert "fail closed" in found["message"]
    assert "tok-s3cr3t" not in found["message"]


def test_the_others_stay_and_the_ones_that_need_it_follow(start: Callable[..., TestClient]) -> None:
    bad = foreign(
        extra=lambda ctx: ctx.contribute(
            ERROR_HANDLERS_SLOT, "bad", ErrorHandler(ValueError, _boom), order=500
        )
    )
    follower = Distribution(
        "extra",
        "1.0",
        lambda ctx: ctx.contribute(ROUTERS_SLOT, "x", APIRouter(), order=1),
        needs=("notes",),
    )
    fine = foreign("fine")
    client = start(bad, follower, fine)
    assert (
        client.get("/notes").status_code == 200
    )  # the router of "fine" is the same path: it works, "notes" has none
    refused = {r.name: r.reason for r in client.app.state.core.refused}  # type: ignore[attr-defined]
    assert set(refused) == {"notes", "extra"}
    assert "which was refused" in refused["extra"]
    assert {f["subject"] for f in findings(client)} == {"notes", "extra"}


def test_a_refusal_for_another_reason_is_a_finding_too(start: Callable[..., TestClient]) -> None:
    def duplicate(ctx: DistributionContext) -> None:
        ctx.contribute(SERVICES_SLOT, "same", Service("a", lambda app: 1), order=1)
        ctx.contribute(SERVICES_SLOT, "same", Service("b", lambda app: 2), order=2)

    client = start(Distribution("dup", "0.1", duplicate, needs=("openartifact",)))
    (found,) = findings(client)
    assert found["subject"] == "dup"
    assert "already" in found["message"]


def test_the_finding_goes_away_with_the_refusal(
    start: Callable[..., TestClient], monkeypatch: pytest.MonkeyPatch, migrated_settings: Settings
) -> None:
    bad = foreign(extra=lambda ctx: ctx.contribute(MIDDLEWARE_SLOT, "bad", Middleware(Noop, _boom)))
    first = start(bad)
    assert len(findings(first)) == 1
    first.__exit__(None, None, None)
    second = start(
        foreign()
    )  # fixed: the next start has no refusal and the unacknowledged finding is gone
    assert findings(second) == []


def test_the_host_failing_does_not_start_with_one_sentence_and_exit_code_2(
    migrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [])

    def failing(self: Middleware, app: FastAPI) -> Any:
        raise RuntimeError("no way")

    monkeypatch.setattr(Middleware, "options_for", failing)
    with pytest.raises(SystemExit) as stop:
        create_app(migrated_settings)
    assert stop.value.code == 2
    err = capsys.readouterr().err
    assert err.startswith("OpenArtifact cannot start: ")
    assert "RuntimeError" in err
    assert f"made by {DISTRIBUTION.name}" in err
    assert err.count("\n") == 1  # one sentence, no traceback


def test_the_golden_case_has_no_finding(start: Callable[..., TestClient]) -> None:
    client = start()
    assert client.app.state.core.refused == []  # type: ignore[attr-defined]
    assert findings(client) == []
