"""One refusal rule for every slot (ADR-131, addendum 15): a contribution of a foreign distribution that cannot be used (a router
factory that fails, a form, a navigation entry, a kind of node, an asset directory, a step or task that is none) refuses that whole
distribution and is a startup finding; the same failure in the host's own contribution is no start with one sentence and exit code 2;
a start with distribution 0 alone has no finding. A step or task that fails only when the lifespan runs is contained (the module
``test_lifecycle_slot`` has the steps)."""

from __future__ import annotations

import asyncio
import dataclasses
import json
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from pydantic_settings import BaseSettings, SettingsConfigDict

from openartifact.app import _create_app, create_app
from openartifact.config import Settings
from openartifact.distribution import FORMS_SLOT, NAV_SLOT
from openartifact.graph import kind_slots
from openartifact.navmodel import NavLinkEntry
from openartifact_core import (
    COMMANDS_SLOT,
    ROUTERS_SLOT,
    SETTINGS_SLOT,
    TASKS_SLOT,
    TEMPLATES_SLOT,
    BackgroundTask,
    Distribution,
    DistributionContext,
    EnvSettings,
    contribute_assets,
)
from openartifact_core.mcp import INSTRUCTIONS_SLOT
from openartifact_core.shell import (
    SCRIPTS_SLOT,
    STYLES_SLOT,
    ShellComponent,
    region_slot,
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


class NotesSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="OPENARTIFACT_NOTES_")
    folder: str = ""


class WrongPrefix(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NOTES_")
    folder: str = ""


class BadValue(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="OPENARTIFACT_NOTES_", validate_default=True)
    count: int = "tok-s3cr3t-in-the-value"  # type: ignore[assignment]


def _settings(
    value: Any, order: int = 500
) -> Callable[[Path], Callable[[DistributionContext], None]]:
    return lambda tmp: (
        lambda ctx: ctx.contribute(SETTINGS_SLOT, ctx.distribution, value, order=order)
    )


def _missing_part(region: str) -> Callable[[Path], Callable[[DistributionContext], None]]:
    """A part of a region of the shell whose template does not exist."""
    return lambda tmp: (
        lambda ctx: ctx.contribute(
            region_slot(region), "bad", ShellComponent(f"notes/missing_{region}.html"), order=500
        )
    )


SHELL_AND_SETTINGS: dict[str, Callable[[Path], Callable[[DistributionContext], None]]] = {
    "shell-region-navigation": _missing_part("navigation"),
    "shell-region-header": _missing_part("header"),
    "shell-region-panels": _missing_part("panels"),
    "shell-region-windows": _missing_part("windows"),
    "shell-region-no-component": lambda tmp: (
        lambda ctx: ctx.contribute(
            region_slot("header"), "bad", "components/header.html", order=500
        )
    ),
    "shell-style-wrong-value": lambda tmp: (
        lambda ctx: ctx.contribute(STYLES_SLOT, "bad", "/static/notes/notes.css", order=500)
    ),
    "shell-script-wrong-value": lambda tmp: (
        lambda ctx: ctx.contribute(SCRIPTS_SLOT, "bad", 42, order=500)
    ),
    "settings-wrong-prefix": _settings(EnvSettings(WrongPrefix)),
    "settings-no-env-settings": _settings(NotesSettings),
    "settings-wrong-value": _settings(EnvSettings(BadValue)),
    # before the host's own in the slot: the claim is still this distribution's failure, not the host's
    "settings-host-claimed": _settings(EnvSettings(NotesSettings, host=True), order=50),
    "command-no-command": lambda tmp: (
        lambda ctx: ctx.contribute(COMMANDS_SLOT, "bad", "not a command", order=500)
    ),
    "mcp-instructions-no-text": lambda tmp: (
        lambda ctx: ctx.contribute(INSTRUCTIONS_SLOT, "bad", 42, order=500)
    ),
    "static-directory": lambda tmp: lambda ctx: contribute_assets(ctx, static=tmp / "missing"),
}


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
    **SHELL_AND_SETTINGS,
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


@pytest.mark.parametrize(
    "family", ["router", "forms", "navigation", "kind", "assets", "shell", "command"]
)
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
        "shell": lambda ctx: ctx.contribute(
            region_slot("header"), "second", ShellComponent("components/missing.html"), order=9999
        ),
        "command": lambda ctx: ctx.contribute(COMMANDS_SLOT, "second", "not a command", order=9999),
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


# ── the paths that were outside the rule (review 2.0, N1): shell parts, settings, commands, discovery, migrations ──────────────


@pytest.mark.parametrize("family", sorted(SHELL_AND_SETTINGS))
def test_no_page_answers_500_for_a_foreign_shell_part_or_setting_and_the_application_starts(
    start: Callable[..., TestClient], tmp_path: Path, family: str
) -> None:
    """Probes E1, E2, E3 and E8 of the review: the application starts without the distribution, every page draws."""
    client = start(foreign("notes", SHELL_AND_SETTINGS[family](tmp_path)))
    for page in ("/", "/pipelines", "/settings/providers"):
        assert client.get(page).status_code == 200, page
    (found,) = findings(client)
    assert found["subject"] == "notes"
    assert "tok-s3cr3t" not in found["message"]


def test_a_setting_that_cannot_be_read_names_the_field_and_its_kind_never_the_value(
    start: Callable[..., TestClient], tmp_path: Path
) -> None:
    client = start(foreign("notes", SHELL_AND_SETTINGS["settings-wrong-value"](tmp_path)))
    (refusal,) = client.app.state.core.refused  # type: ignore[attr-defined]
    assert (
        "the settings of notes cannot be read (ValidationError: count int_parsing)"
        in refusal.reason
    )
    assert "tok-s3cr3t" not in refusal.reason


def test_the_settings_of_the_host_are_read_once_and_the_others_still_load(
    start: Callable[..., TestClient],
) -> None:
    client = start(foreign("notes", _settings(EnvSettings(NotesSettings))(Path())))
    state = client.app.state  # type: ignore[attr-defined]
    assert state.core.refused == []
    assert set(state.env_settings) == {"openartifact", "notes"}


def test_a_foreign_command_that_is_no_command_is_refused_on_the_command_line_and_the_others_work(
    migrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    from openartifact import cli

    monkeypatch.setattr(cli, "get_settings", lambda: migrated_settings)
    bad = foreign("notes", SHELL_AND_SETTINGS["command-no-command"](tmp_path))
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [bad])
    names = [c.name for c in cli._commands()]
    assert names == ["registry", "rekey", "backup", "restore", "external"]
    err = capsys.readouterr().err
    assert err.startswith(
        "the distribution notes 0.7 is refused: the command 'bad' of notes is no Command"
    )
    assert err.count("\n") == 1


class FakePoint:
    def __init__(self, name: str, loaded: Any, *, fail: bool = False) -> None:
        self.name, self._loaded, self._fail = name, loaded, fail
        self.dist = None

    def load(self) -> Any:
        if self._fail:
            raise ImportError("tok-s3cr3t-in-the-message")
        return self._loaded


def test_an_entry_point_that_does_not_load_is_a_refusal_with_a_finding_and_in_the_registry(
    migrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Probe E5 of the review: discovery records what it cannot load, by the entry point's name and the kind of the error."""
    from openartifact import cli
    from openartifact.distribution import ENTRY_POINT_GROUP

    points = [FakePoint("broken", None, fail=True), FakePoint("wrong", "text")]

    def entry_points(*, group: str) -> list[FakePoint]:
        assert group == ENTRY_POINT_GROUP
        return points

    monkeypatch.setattr("openartifact_core.loader.metadata.entry_points", entry_points)
    monkeypatch.chdir(migrated_settings.data_dir)
    with TestClient(_create_app(migrated_settings)) as client:
        assert client.get("/").status_code == 200
        refused = {
            r["name"]: r["reason"] for r in client.get("/api/system/registry").json()["refused"]
        }
        assert refused == {
            "broken": "its entry point 'broken' in 'openartifact.distributions' could not be loaded (ImportError)",
            "wrong": "its entry point 'wrong' in 'openartifact.distributions' gives no Distribution (str)",
        }
        assert {(f["code"], f["subject"]) for f in findings(client)} == {
            ("distribution_refused", "broken"),
            ("distribution_refused", "wrong"),
        }
        assert all("tok-s3cr3t" not in f["message"] for f in findings(client))
    monkeypatch.setattr(cli, "get_settings", lambda: migrated_settings)
    assert cli.registry_command(["--json"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert [r["name"] for r in shown["refused"]] == ["broken", "wrong"]


def test_a_command_of_the_host_that_is_no_command_stops_the_command_line_with_one_sentence(
    migrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from openartifact import cli
    from openartifact import distribution as host

    original = host.DISTRIBUTION.register

    def register(ctx: DistributionContext) -> None:
        original(ctx)
        ctx.contribute(COMMANDS_SLOT, "second", "not a command", order=9999)

    monkeypatch.setattr(
        host, "DISTRIBUTION", dataclasses.replace(host.DISTRIBUTION, register=register)
    )
    monkeypatch.setattr(cli, "get_settings", lambda: migrated_settings)
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [])
    with pytest.raises(SystemExit) as stop:
        cli._commands()
    assert stop.value.code == 2
    err = capsys.readouterr().err
    assert err.startswith(
        "OpenArtifact cannot start: the command 'second' of openartifact is no Command"
    )
    assert err.count("\n") == 1
