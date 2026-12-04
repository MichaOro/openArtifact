"""One refusal rule for every slot (ADR-131, addendum 15): a contribution of a foreign distribution that cannot be used (a router
factory that fails, a form, a navigation entry, a kind of node, an asset directory, a step or task that is none) refuses that whole
distribution and is a startup finding; the same failure in the host's own contribution is no start with one sentence and exit code 2;
a start with distribution 0 alone has no finding. A step or task that fails only when the lifespan runs is contained (the module
``test_lifecycle_slot`` has the steps)."""

from __future__ import annotations

import asyncio
import dataclasses
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from openartifact.app import _create_app, create_app
from openartifact.config import Settings
from openartifact.distribution import FORMS_SLOT, NAV_SLOT
from openartifact.graph import kind_slots
from openartifact.navmodel import NavLinkEntry
from openartifact_core import (
    ROUTERS_SLOT,
    TASKS_SLOT,
    TEMPLATES_SLOT,
    BackgroundTask,
    Distribution,
    DistributionContext,
    contribute_assets,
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


def foreign(name: str, extra: Callable[[DistributionContext], None]) -> Distribution:
    """A distribution with a working router and whatever ``extra`` adds."""

    def register(ctx: DistributionContext) -> None:
        ctx.contribute(ROUTERS_SLOT, "notes", _router(), order=500)
        extra(ctx)

    return Distribution(name, "0.7", register, needs=("openartifact",))


def bad_forms(tmp: Path) -> Callable[[DistributionContext], None]:
    directory = tmp / "forms"
    directory.mkdir()
    (directory / "broken.yaml").write_text("- not a mapping\n", encoding="utf-8")
    return lambda ctx: ctx.contribute(FORMS_SLOT, "notes", directory, order=500)


def bad_kind(tmp: Path) -> Callable[[DistributionContext], None]:
    directory = tmp / "kinds"
    directory.mkdir()
    (directory / "agent.yaml").write_text(yaml.safe_dump({"kind": "agent"}), encoding="utf-8")
    return lambda ctx: ctx.contribute(kind_slots.MANIFESTS_SLOT, "notes", directory, order=500)


def bad_locale(tmp: Path) -> Callable[[DistributionContext], None]:
    directory = tmp / "locales"
    directory.mkdir()
    (directory / "en.json").write_text("[1, 2]", encoding="utf-8")
    return lambda ctx: contribute_assets(ctx, locales=directory)


def bad_directory(tmp: Path) -> Callable[[DistributionContext], None]:
    return lambda ctx: contribute_assets(ctx, templates=tmp / "missing")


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


def test_the_golden_case_has_no_finding(start: Callable[..., TestClient]) -> None:
    client = start()
    assert client.app.state.core.refused == []  # type: ignore[attr-defined]
    assert findings(client) == []


SLOTS: dict[str, Callable[[Path], Callable[[DistributionContext], None]]] = {
    "router-factory": lambda tmp: lambda ctx: ctx.contribute(ROUTERS_SLOT, "bad", _boom, order=600),
    "router-wrong-value": lambda tmp: (
        lambda ctx: ctx.contribute(ROUTERS_SLOT, "bad", 42, order=600)
    ),
    "forms": bad_forms,
    "navigation-no-entry": lambda tmp: (
        lambda ctx: ctx.contribute(NAV_SLOT, "bad", "not an entry", order=500)
    ),
    "navigation-key-taken": lambda tmp: (
        lambda ctx: ctx.contribute(NAV_SLOT, "bad", NavLinkEntry("board", "board", "/x"), order=500)
    ),
    "node-kind": bad_kind,
    "executor-without-kind": lambda tmp: (
        lambda ctx: ctx.contribute(
            kind_slots.EXECUTORS_SLOT, "extra_kind", lambda *a: None, order=500
        )
    ),
    "translations": bad_locale,
    "asset-directory": bad_directory,
    "background-task": lambda tmp: (
        lambda ctx: ctx.contribute(TASKS_SLOT, "bad", "not a task", order=500)
    ),
}


@pytest.mark.parametrize("family", sorted(SLOTS))
def test_a_foreign_distribution_with_a_bad_contribution_is_refused_whole(
    start: Callable[..., TestClient], tmp_path: Path, family: str
) -> None:
    client = start(foreign("notes", SLOTS[family](tmp_path)))
    assert client.get("/notes").status_code == 404  # none of its routes either
    assert [r.name for r in client.app.state.core.refused] == ["notes"]  # type: ignore[attr-defined]
    (found,) = findings(client)
    assert found["code"] == "distribution_refused"
    assert found["subject"] == "notes"
    assert "fail closed" in found["message"]
    assert "tok-s3cr3t" not in found["message"]


def test_the_same_slots_with_a_good_contribution_are_no_finding(
    start: Callable[..., TestClient],
) -> None:
    client = start(
        foreign(
            "notes",
            lambda ctx: ctx.contribute(
                NAV_SLOT, "notes", NavLinkEntry("notes", "board", "/notes"), order=250
            ),
        )
    )
    assert client.get("/notes").json() == {"notes": "here"}
    assert findings(client) == []


def test_a_foreign_background_task_that_fails_at_the_start_is_contained(
    start: Callable[..., TestClient],
) -> None:
    """The lifespan runs after the build: the task of ``notes`` fails when it is created, its distribution is stopped (a task it
    had started before is cancelled), the others run on, and a finding says so."""
    started: list[str] = []

    async def loop(app: FastAPI) -> None:
        started.append("first")
        await asyncio.sleep(3600)

    def cannot_start(app: FastAPI) -> Any:
        raise RuntimeError("tok-s3cr3t-in-the-message")

    async def other(app: FastAPI) -> None:
        started.append("other")
        await asyncio.sleep(3600)

    def register(ctx: DistributionContext) -> None:
        ctx.contribute(TASKS_SLOT, "a-first", BackgroundTask("first", loop), order=500)
        ctx.contribute(TASKS_SLOT, "b-bad", BackgroundTask("bad", cannot_start), order=501)

    bad = Distribution("notes", "0.7", register, needs=("openartifact",))
    fine = Distribution(
        "other",
        "1.0",
        lambda ctx: ctx.contribute(TASKS_SLOT, "o", BackgroundTask("other", other), order=600),
        needs=("openartifact",),
    )
    client = start(bad, fine)
    state = client.app.state  # type: ignore[attr-defined]
    assert client.get("/health").status_code == 200
    alive = [t for t in state.background_tasks if not t.done()]
    assert len(alive) >= 1
    assert all(t.done() for d, t in state.background_task_owners if d == "notes")
    assert any(d == "other" and not t.done() for d, t in state.background_task_owners)
    (found,) = [f for f in findings(client) if f["subject"] == "notes"]
    assert found["code"] == "distribution_start_failed"
    assert "its background task 'bad' failed to start (RuntimeError)" in found["message"]
    assert "tok-s3cr3t" not in found["message"]


@pytest.mark.parametrize("family", ["router", "forms", "navigation", "kind", "assets"])
def test_the_host_failing_does_not_start_with_one_sentence_and_exit_code_2(
    migrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    family: str,
) -> None:
    """The same bad contributions, made by distribution 0 itself: no application, no traceback."""
    from openartifact import distribution as host

    extras: dict[str, Callable[[DistributionContext], None]] = {
        "router": SLOTS["router-factory"](tmp_path),
        "forms": bad_forms(tmp_path),
        "navigation": SLOTS["navigation-no-entry"](tmp_path),
        "kind": bad_kind(tmp_path),
        "assets": lambda ctx: ctx.contribute(
            TEMPLATES_SLOT, "second", tmp_path / "missing", order=9999
        ),
    }

    def register(ctx: DistributionContext) -> None:
        original(ctx)
        extras[family](ctx)

    original = host.DISTRIBUTION.register
    monkeypatch.setattr(
        host, "DISTRIBUTION", dataclasses.replace(host.DISTRIBUTION, register=register)
    )
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [])
    with pytest.raises(SystemExit) as stop:
        create_app(migrated_settings)
    assert stop.value.code == 2
    err = capsys.readouterr().err
    assert err.startswith("OpenArtifact cannot start: ")
    assert "made by openartifact" in err
    assert err.count("\n") == 1
