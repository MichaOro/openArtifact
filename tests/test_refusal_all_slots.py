"""One refusal rule for every slot (ADR-131, addendum 15): a contribution of a foreign distribution that cannot be used (a router
factory that fails, a form, a navigation entry, a kind of node, an asset directory, a step or task that is none) refuses that whole
distribution and is a startup finding; the same failure in the host's own contribution is no start with one sentence and exit code 2;
a start with distribution 0 alone has no finding. A step or task that fails only when the lifespan runs is contained (the module
``test_lifecycle_slot`` has the steps)."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import sqlite3
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import Column, MetaData, String, Table

from openartifact.app import _create_app, create_app
from openartifact.config import Settings
from openartifact.distribution import FORMS_SLOT, NAV_SLOT
from openartifact.graph import kind_slots
from openartifact.navmodel import NavLinkEntry
from openartifact_core import (
    COMMANDS_SLOT,
    MIGRATIONS_SLOT,
    ROUTERS_SLOT,
    SETTINGS_SLOT,
    TASKS_SLOT,
    TEMPLATES_SLOT,
    BackgroundTask,
    Chain,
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


# ── shell parts, settings, commands, discovery, migrations: a foreign failure in them is refused too (migrations: one sentence) ───


@pytest.mark.parametrize("family", sorted(SHELL_AND_SETTINGS))
def test_no_page_answers_500_for_a_foreign_shell_part_or_setting_and_the_application_starts(
    start: Callable[..., TestClient], tmp_path: Path, family: str
) -> None:
    """A foreign shell part, setting, command, MCP instruction or static directory that cannot be used: the application starts
    without the distribution and every page draws."""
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
    """Discovery records what it cannot load, by the entry point's name and the kind of the error."""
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
        # the package of a stand-in entry point has no version: the sentence has no gap for it
        assert next(f["message"] for f in findings(client) if f["subject"] == "broken") == (
            "The distribution broken was refused and is not active: its entry point 'broken' in "
            "'openartifact.distributions' could not be loaded (ImportError)"
        )
    monkeypatch.setattr(cli, "get_settings", lambda: migrated_settings)
    assert cli.registry_command(["--json"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert [r["name"] for r in shown["refused"]] == ["broken", "wrong"]


def test_a_discovery_refusal_is_there_once_after_the_application_is_built_again(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A foreign distribution that cannot be built makes ``_create_app`` build again (once per such distribution): each build reads
    the entry points again into a new registry, so the refusal of the entry point that does not load is there once, not per build."""
    from openartifact.distribution import ENTRY_POINT_GROUP
    from openartifact_core import SERVICES_SLOT, Service

    builds: list[str] = []

    def service(ctx: DistributionContext) -> None:
        ctx.contribute(SERVICES_SLOT, "bad", Service("bad", _boom), order=500)

    points = [
        FakePoint("broken", None, fail=True),
        FakePoint("notes", foreign("notes", service)),
        FakePoint("extra", foreign("extra", SLOTS["router-factory"](Path()))),
    ]

    def entry_points(*, group: str) -> list[FakePoint]:
        assert group == ENTRY_POINT_GROUP
        builds.append(group)
        return points

    monkeypatch.setattr("openartifact_core.loader.metadata.entry_points", entry_points)
    monkeypatch.chdir(migrated_settings.data_dir)
    with TestClient(_create_app(migrated_settings)) as client:
        # the first build, one without "notes" (its service), one without "extra" as well (its router)
        assert len(builds) == 3
        names = [r.name for r in client.app.state.core.refused]  # type: ignore[attr-defined]
        assert sorted(names) == ["broken", "extra", "notes"]
        subjects = [f["subject"] for f in findings(client)]
        assert sorted(subjects) == ["broken", "extra", "notes"]


TEMPLATE_PARTS: dict[str, tuple[str, str]] = {
    # a slot, and the page that draws it
    "page-region": ("openartifact.settings.tabs", "/settings/personal"),
    "shell-region": (region_slot("header"), "/settings/personal"),
}


@pytest.mark.parametrize("family", sorted(TEMPLATE_PARTS))
def test_a_foreign_part_whose_template_cannot_be_read_is_refused_and_the_page_draws(
    start: Callable[..., TestClient], tmp_path: Path, family: str
) -> None:
    """A template with a syntax error fails like a missing one: when the application is built, not when the page is drawn."""
    from openartifact_core.regions import PageComponent

    slot, page = TEMPLATE_PARTS[family]
    templates = tmp_path / "templates"
    (templates / "notes").mkdir(parents=True)
    (templates / "notes" / "broken.html").write_text("{% if %}tok-s3cr3t{% endif", encoding="utf-8")
    part = (
        PageComponent("notes/broken.html")
        if family == "page-region"
        else ShellComponent("notes/broken.html")
    )

    def register(ctx: DistributionContext) -> None:
        contribute_assets(ctx, templates=templates)
        ctx.contribute(slot, "broken", part, order=500)

    client = start(foreign("notes", register))
    assert client.get(page).status_code == 200
    (refusal,) = client.app.state.core.refused  # type: ignore[attr-defined]
    assert refusal.name == "notes"
    assert "the template 'notes/broken.html' cannot be read (TemplateSyntaxError)" in refusal.reason
    (found,) = findings(client)
    assert found["subject"] == "notes"
    assert "tok-s3cr3t" not in found["message"]


# ── a foreign part that compiles and fails only when a page is drawn: drawn empty, one finding, every page answers ──────────────

#: A template that loads and compiles (the build accepts it) and fails while it is drawn, after it has written some text; the kind of
#: the error each one raises. The text of the error must never reach the finding or the log.
DRAW_FAILURES: dict[str, tuple[str, str]] = {
    "missing-include": (
        '<p data-late>tok-s3cr3t {% include "notes/not_there.html" %}</p>',
        "TemplateNotFound",
    ),
    "runtime-error": ("<p data-late>tok-s3cr3t {{ 1 // 0 }}</p>", "ZeroDivisionError"),
    "undefined-attribute": ("<p data-late>tok-s3cr3t {{ nothing.at.all }}</p>", "UndefinedError"),
}
#: Words of the errors' own texts (a missing template's name, Python's and Jinja's sentences): none may be shown or logged.
ERROR_TEXTS = ("not_there", "division", "is undefined", "nothing")
SHELL_PAGES = ("/settings/personal", "/pipelines", "/")


def _late_part(
    tmp: Path, slot: str, part: Any, body: str, extra: dict[str, str] | None = None
) -> Callable[[DistributionContext], None]:
    """``part`` (its template ``notes/late.html`` holds ``body``) in ``slot`` under the key ``late``, with the templates in ``extra``."""
    templates = tmp / "templates"
    (templates / "notes").mkdir(parents=True)
    for name, text in {"notes/late.html": body, **(extra or {})}.items():
        (templates / name).write_text(text, encoding="utf-8")

    def register(ctx: DistributionContext) -> None:
        contribute_assets(ctx, templates=templates)
        ctx.contribute(slot, "late", part, order=500)

    return register


def drawn_findings(client: TestClient) -> list[dict[str, Any]]:
    """The findings once the ones the pages drawn so far raised are stored (they are written by a task of the event loop)."""
    failures = getattr(client.app.state, "part_failures", None)  # type: ignore[attr-defined]
    if failures is not None:
        client.portal.call(failures.settle)  # type: ignore[union-attr]
    return findings(client)


def _failed_sentence(slot: str, kind: str) -> str:
    return (
        f"The distribution notes 0.7 failed to draw its part late in {slot} ({kind}): it is left empty on every page until "
        "the application is restarted; fix it and restart."
    )


@pytest.mark.parametrize("failure", sorted(DRAW_FAILURES))
def test_a_foreign_shell_part_that_fails_when_drawn_is_left_empty_and_is_one_finding(
    start: Callable[..., TestClient],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    failure: str,
) -> None:
    """The build cannot see this failure (the template compiles): the page draws without the part, the other parts are there, and the
    part is one finding of its distribution with the kind of the error, never its text, however often a page is drawn."""
    body, kind = DRAW_FAILURES[failure]
    caplog.set_level(logging.INFO)
    client = start(
        foreign(
            "notes",
            _late_part(tmp_path, region_slot("header"), ShellComponent("notes/late.html"), body),
        )
    )
    assert client.app.state.core.refused == []  # type: ignore[attr-defined]
    for page in SHELL_PAGES:
        response = client.get(page)
        assert response.status_code == 200, page
        assert '<aside class="sidebar" id="sidebar"' in response.text, page  # navigation
        assert '<header class="app-header">' in response.text, page  # the header of distribution 0
        assert 'id="assistant-panel"' in response.text, page  # panels
        assert "data-late" not in response.text, page
        assert "tok-s3cr3t" not in response.text, page
    (found,) = drawn_findings(client)
    assert found["code"] == "part_draw_failed"
    assert found["subject"] == "notes"
    assert found["message"] == _failed_sentence("shell.region.header", kind)
    assert f"({kind})" in caplog.text
    for text in ("tok-s3cr3t", *ERROR_TEXTS):
        assert text not in found["message"], text
        assert text not in caplog.text, text
    # another view of every page: the part stays empty and is no second finding
    for page in SHELL_PAGES:
        assert client.get(page).status_code == 200, page
    assert [f["code"] for f in drawn_findings(client)] == ["part_draw_failed"]


#: The page regions, both ways a page draws them: a loop of includes (``region``) and ``render_region``; the slot and its page.
PAGE_PARTS: dict[str, tuple[str, str]] = {
    "region-loop": ("openartifact.settings.tabs", "/settings/personal"),
    "render-region": ("openartifact.providers.sections", "/settings/providers"),
}


@pytest.mark.parametrize("way", sorted(PAGE_PARTS))
@pytest.mark.parametrize("failure", sorted(DRAW_FAILURES))
def test_a_foreign_page_region_part_that_fails_when_drawn_is_left_empty_and_is_one_finding(
    start: Callable[..., TestClient], tmp_path: Path, way: str, failure: str
) -> None:
    from openartifact_core.regions import PageComponent

    body, kind = DRAW_FAILURES[failure]
    slot, page = PAGE_PARTS[way]
    part = PageComponent("notes/late.html", config={"panel": "notes/panel.html"})
    panel = {"notes/panel.html": "<section data-notes-panel></section>"}
    client = start(foreign("notes", _late_part(tmp_path, slot, part, body, panel)))
    assert client.app.state.core.refused == []  # type: ignore[attr-defined]
    for _ in range(2):
        response = client.get(page)
        assert response.status_code == 200
        assert '<header class="app-header">' in response.text
        assert "data-late" not in response.text
        assert "tok-s3cr3t" not in response.text
    (found,) = drawn_findings(client)
    assert found["code"] == "part_draw_failed"
    assert found["message"] == _failed_sentence(slot, kind)


def test_a_contained_foreign_part_sees_what_an_include_gives_it_and_is_drawn(
    start: Callable[..., TestClient], tmp_path: Path
) -> None:
    """A contained part keeps the context of an include: the request, the translation function, the variables of the page and the
    loop's own variable (``component`` in the shell, ``tab`` in a page region); a part that does not fail is drawn and is no finding."""
    from openartifact_core.regions import PageComponent

    shell = "<p data-probe=\"{{ request.url.path }}|{{ t('stop.banner_off') }}|{{ active_nav }}|{{ component.stylesheet }}\"></p>"
    tab = '<p data-tab-probe="{{ request.url.path }}|{{ tab.config.count }}"></p>'
    templates = tmp_path / "templates"
    (templates / "notes").mkdir(parents=True)
    for name, text in {
        "shell.html": shell,
        "tab.html": tab,
        "panel.html": "<section data-notes-panel></section>",
    }.items():
        (templates / "notes" / name).write_text(text, encoding="utf-8")

    def register(ctx: DistributionContext) -> None:
        contribute_assets(ctx, templates=templates)
        ctx.contribute(
            region_slot("header"),
            "probe",
            ShellComponent("notes/shell.html", "/static/notes/probe.css"),
            order=500,
        )
        ctx.contribute(
            "openartifact.settings.tabs",
            "probe",
            PageComponent("notes/tab.html", config={"panel": "notes/panel.html", "count": 7}),
            order=500,
        )

    client = start(foreign("notes", register))
    page = client.get("/pipelines").text
    assert (
        '<p data-probe="/pipelines|Switch emergency stop off|pipeline|/static/notes/probe.css"></p>'
        in page
    )
    personal = client.get("/settings/personal").text
    assert '<p data-tab-probe="/settings/personal|7"></p>' in personal
    assert "<section data-notes-panel></section>" in personal
    assert drawn_findings(client) == []


def test_the_parts_of_distribution_0_are_included_plainly_and_never_contained(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Distribution 0's own parts keep the plain include: none is ever contained (its pages stay what they were), and one that
    fails when it is drawn fails the page as it always did."""
    from openartifact import distribution as host
    from openartifact_core.shell import ContainedParts

    def never(*args: Any) -> Any:
        raise AssertionError("a part of distribution 0 was contained")

    monkeypatch.setattr(ContainedParts, "_contained", never)
    templates = tmp_path / "templates"
    (templates / "host").mkdir(parents=True)
    (templates / "host" / "late.html").write_text("<p>{{ 1 // 0 }}</p>", encoding="utf-8")

    def register(ctx: DistributionContext) -> None:
        original(ctx)
        ctx.contribute(TEMPLATES_SLOT, "second", templates, order=9999)
        ctx.contribute(region_slot("header"), "late", ShellComponent("host/late.html"), order=9999)

    original = host.DISTRIBUTION.register
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [])
    monkeypatch.chdir(migrated_settings.data_dir)
    with TestClient(_create_app(migrated_settings)) as client:
        for page in SHELL_PAGES:  # with only distribution 0, no part is contained
            assert client.get(page).status_code == 200, page
    monkeypatch.setattr(
        host, "DISTRIBUTION", dataclasses.replace(host.DISTRIBUTION, register=register)
    )
    with (
        TestClient(_create_app(migrated_settings)) as client,
        pytest.raises(ZeroDivisionError, match="integer division or modulo by zero"),
    ):
        client.get("/pipelines")


# ── migrations: the one exception, the run stops with one sentence ────────────────────────────────────────────────────────────────


@pytest.fixture
def _alembic_logging() -> Generator[None, None, None]:
    """The command applies ``alembic.ini`` (``fileConfig`` in ``env.py``): its handler writes to the ``sys.stderr`` of that moment, the
    stream of ``capsys`` here, which is closed after the test. Put the loggers the file configures back as they were."""
    names = ("", "sqlalchemy.engine", "alembic")
    saved = {
        n: (list(lg.handlers), lg.level, lg.propagate, lg.disabled)
        for n in names
        if (lg := logging.getLogger(n))
    }
    yield
    for name, (handlers, level, propagate, disabled) in saved.items():
        logger = logging.getLogger(name)
        for handler in [h for h in logger.handlers if h not in handlers]:
            logger.removeHandler(handler)
            handler.close()
        logger.handlers[:] = handlers
        logger.setLevel(level)
        logger.propagate = propagate
        logger.disabled = disabled


def _notes_chain(
    root: Path,
    table: str,
    *,
    failing_second: bool = False,
    also: Callable[[DistributionContext], None] = lambda ctx: None,
) -> Distribution:
    """The distribution ``notes`` with a chain of migrations in ``root`` that creates ``table``; ``also`` contributes more."""
    from tests.test_core_migrate import ENV_PY

    (root / "versions").mkdir(parents=True)
    (root / "env.py").write_text(ENV_PY)
    (root / "versions" / "n0001.py").write_text(
        f'revision = "n0001"\ndown_revision = None\nbranch_labels = None\ndepends_on = None\n'
        f"import sqlalchemy as sa\nfrom alembic import op\n\n\ndef upgrade() -> None:\n"
        f'    op.create_table("{table}", sa.Column("id", sa.String(36), primary_key=True))\n'
    )
    if failing_second:
        (root / "versions" / "n0002.py").write_text(
            'revision = "n0002"\ndown_revision = "n0001"\nbranch_labels = None\ndepends_on = None\n\n\n'
            'def upgrade() -> None:\n    raise RuntimeError("tok-s3cr3t-in-the-message")\n'
        )
    metadata = MetaData()
    Table(table, metadata, Column("id", String(36), primary_key=True))
    chain = Chain(
        "notes",
        root,
        "alembic_version_notes",
        metadata,
        only_model_tables=True,
        needs=("openartifact",),
    )

    def extra(ctx: DistributionContext) -> None:
        ctx.contribute(MIGRATIONS_SLOT, "notes", chain, order=200)
        also(ctx)

    return foreign("notes", extra)


def _tables(path: Path) -> dict[str, list[tuple[str, ...]]]:
    if not path.is_file():
        return {}
    with sqlite3.connect(path) as conn:
        names = [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'alembic_version%'"
            )
        ]
        return {n: conn.execute(f"SELECT version_num FROM {n}").fetchall() for n in names}


def test_a_foreign_chain_that_breaks_the_rules_stops_the_migration_with_one_sentence_and_nothing_is_upgraded(
    _alembic_logging: None,
    unmigrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """A table outside the prefix: no chain runs, the host's included, and the command says so."""
    from openartifact import migrate

    bad = _notes_chain(tmp_path / "notes", "items")
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [bad])
    assert migrate.main([]) == 2
    err = capsys.readouterr().err
    assert err == (
        "OpenArtifact cannot migrate: the chain 'notes' of 'notes' has tables that do not start with 'notes_': items; "
        "nothing was upgraded\n"
    )
    database = unmigrated_settings.data_dir / unmigrated_settings.database_filename
    assert _tables(database) == {}


def test_a_foreign_chain_that_fails_while_it_runs_stops_with_one_sentence_naming_what_was_upgraded(
    _alembic_logging: None,
    unmigrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """No rollback: the chains before it stay upgraded, the failing chain stays where its last good revision left it."""
    from openartifact import migrate
    from openartifact.migrations import SCRIPT_LOCATION
    from openartifact_core.migrate import chain_head

    bad = _notes_chain(tmp_path / "notes", "notes_items", failing_second=True)
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [bad])
    assert migrate.main([]) == 2
    err = capsys.readouterr().err
    # the lines before it are Alembic's own log of the revisions it ran, as in every run; the run ends with one sentence
    assert err.splitlines()[-1] == (
        "OpenArtifact cannot migrate: the migration chain 'notes' of 'notes' failed (RuntimeError); "
        "upgraded before it: openartifact"
    )
    assert "Traceback" not in err
    assert "tok-s3cr3t" not in err
    database = unmigrated_settings.data_dir / unmigrated_settings.database_filename
    host = Chain("openartifact", SCRIPT_LOCATION, "alembic_version", None)
    (head, _) = chain_head(host) or ("", frozenset())
    assert _tables(database) == {
        "alembic_version": [(head,)],
        "alembic_version_notes": [("n0001",)],
    }


def _host_head() -> str:
    from openartifact.migrations import SCRIPT_LOCATION
    from openartifact_core.migrate import chain_head

    found = chain_head(Chain("openartifact", SCRIPT_LOCATION, "alembic_version", None))
    assert found is not None
    return found[0]


def _claims_the_host(tmp: Path) -> Callable[[DistributionContext], None]:
    """Settings that claim to be the host's, before the host's own in the slot (the case ``settings-host-claimed``)."""
    return SHELL_AND_SETTINGS["settings-host-claimed"](tmp)


def test_a_foreign_claim_to_be_the_host_does_not_stop_the_migration_and_the_host_chain_runs(
    _alembic_logging: None,
    unmigrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """The application refuses a distribution that claims to be the host and starts without it. The migration before the start
    names the host itself, so the claim does not decide which chain keeps its table names: the host's chain runs to its head."""
    from openartifact import migrate

    claimer = foreign("notes", _claims_the_host(tmp_path))
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [claimer])
    assert migrate.main([]) == 0, capsys.readouterr().err
    database = unmigrated_settings.data_dir / unmigrated_settings.database_filename
    assert _tables(database) == {"alembic_version": [(_host_head(),)]}


def test_a_foreign_claim_to_be_the_host_does_not_stop_the_start_check(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from openartifact import start_check

    claimer = foreign("notes", _claims_the_host(tmp_path))
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [claimer])
    database = migrated_settings.data_dir / migrated_settings.database_filename
    assert start_check.other_chains_problem(database) is None


def test_the_chain_of_a_distribution_that_claims_to_be_the_host_is_judged_like_any_foreign_chain(
    _alembic_logging: None,
    unmigrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    from openartifact import migrate

    bad = _notes_chain(tmp_path / "notes", "items", also=_claims_the_host(tmp_path))
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [bad])
    assert migrate.main([]) == 2
    assert capsys.readouterr().err == (
        "OpenArtifact cannot migrate: the chain 'notes' of 'notes' has tables that do not start with 'notes_': items; "
        "nothing was upgraded\n"
    )
    database = unmigrated_settings.data_dir / unmigrated_settings.database_filename
    assert _tables(database) == {}


def test_the_core_takes_the_host_from_the_claims_only_when_the_caller_names_none(
    tmp_path: Path,
) -> None:
    """The core alone knows no host but the first claim in the slot; the application names its own, and then a foreign claim changes
    nothing. Without a foreign claim both give the same chains."""
    from openartifact.distribution import NAME, build_core
    from openartifact_core.migrate import MigrationError, chains_of

    plain = build_core()
    assert chains_of(plain) == chains_of(plain, host=NAME)
    claimed = build_core([foreign("notes", _claims_the_host(tmp_path))])
    with pytest.raises(
        MigrationError,
        match=r"^the chain 'openartifact' of 'openartifact' has tables that do not start with 'openartifact_': ",
    ):
        chains_of(claimed)
    assert [chain.name for _, chain in chains_of(claimed, host=NAME)] == ["openartifact"]


def _chain_of_notes(chain: Chain) -> Distribution:
    return foreign("notes", lambda ctx: ctx.contribute(MIGRATIONS_SLOT, "notes", chain, order=200))


def _good_chain(root: Path) -> Chain:
    metadata = MetaData()
    Table("notes_items", metadata, Column("id", String(36), primary_key=True))
    return Chain(
        "notes",
        root,
        "alembic_version_notes",
        metadata,
        only_model_tables=True,
        needs=("openartifact",),
    )


@pytest.mark.parametrize(
    ("field", "value", "sentence"),
    [
        pytest.param(
            "name",
            ["notes"],
            "the field 'name' of the migration chain notes/notes is no str (list)",
            id="name",
        ),
        pytest.param(
            "script_location",
            None,
            "the field 'script_location' of the migration chain notes/notes is no path (NoneType)",
            id="script_location",
        ),
        pytest.param(
            "version_table",
            7,
            "the field 'version_table' of the migration chain notes/notes is no str (int)",
            id="version_table",
        ),
        pytest.param(
            "metadata",
            None,
            "the field 'metadata' of the migration chain notes/notes is no MetaData (NoneType)",
            id="metadata",
        ),
        pytest.param(
            "needs",
            "openartifact",
            "the field 'needs' of the migration chain notes/notes is no tuple of names (str)",
            id="needs",
        ),
    ],
)
def test_a_foreign_chain_with_a_field_of_the_wrong_kind_stops_the_migration_with_one_sentence(
    _alembic_logging: None,
    unmigrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    field: str,
    value: Any,
    sentence: str,
) -> None:
    from openartifact import migrate

    bad = _chain_of_notes(dataclasses.replace(_good_chain(tmp_path / "notes"), **{field: value}))
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [bad])
    assert migrate.main([]) == 2
    assert (
        capsys.readouterr().err
        == f"OpenArtifact cannot migrate: {sentence}; nothing was upgraded\n"
    )
    database = unmigrated_settings.data_dir / unmigrated_settings.database_filename
    assert _tables(database) == {}


def test_a_foreign_chain_with_a_field_of_the_wrong_kind_is_the_sentence_of_the_start_check(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from openartifact import start_check

    bad = _chain_of_notes(dataclasses.replace(_good_chain(tmp_path / "notes"), metadata=None))
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [bad])
    database = migrated_settings.data_dir / migrated_settings.database_filename
    assert start_check.other_chains_problem(database) == (
        "The migration chains of the installed distributions cannot be run: "
        "the field 'metadata' of the migration chain notes/notes is no MetaData (NoneType)"
    )


def test_a_foreign_chain_without_its_script_directory_stops_the_migration_with_one_sentence(
    _alembic_logging: None,
    unmigrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    from openartifact import migrate

    bad = _chain_of_notes(_good_chain(tmp_path / "missing"))
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [bad])
    assert migrate.main([]) == 2
    err = capsys.readouterr().err
    # the lines before it are Alembic's own log of the host's revisions; the run ends with one sentence
    assert err.splitlines()[-1] == (
        "OpenArtifact cannot migrate: the migration chain 'notes' of 'notes' failed (CommandError); "
        "upgraded before it: openartifact"
    )
    assert "Traceback" not in err
    assert str(tmp_path) not in err


def test_a_foreign_chain_without_its_script_directory_is_the_sentence_of_the_start_check(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from openartifact import start_check

    bad = _chain_of_notes(_good_chain(tmp_path / "missing"))
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [bad])
    database = migrated_settings.data_dir / migrated_settings.database_filename
    assert start_check.other_chains_problem(database) == (
        "The migration chains of the installed distributions cannot be run: "
        "the scripts of the migration chain 'notes' of 'notes' cannot be read (CommandError)"
    )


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


# ── the guard: every slot of the core has a case of a foreign failure ─────────────────────────────────────────────────────────

_ALL = "tests/test_refusal_all_slots.py::test_a_foreign_distribution_with_a_bad_contribution_is_refused_whole"
_FINDINGS = "tests/test_refusals_as_findings.py::test_a_foreign_distribution_that_cannot_be_built_is_refused_whole"

#: Each slot the core declares, and discovery, with the test that shows what a foreign failure in it ends in: the distribution is
#: refused as a whole with a startup finding, or (migrations only) the run stops with one sentence and the exit code 2.
FOREIGN_FAILURE: dict[str, str] = {
    "shell.region.navigation": f"{_ALL}[shell-region-navigation]",
    "shell.region.header": f"{_ALL}[shell-region-header]",
    "shell.region.panels": f"{_ALL}[shell-region-panels]",
    "shell.region.windows": f"{_ALL}[shell-region-windows]",
    "shell.styles": f"{_ALL}[shell-style-wrong-value]",
    "shell.scripts": f"{_ALL}[shell-script-wrong-value]",
    "assets.locales": f"{_ALL}[translations]",
    "assets.templates": f"{_ALL}[asset-directory]",
    "assets.static": f"{_ALL}[static-directory]",
    "http.routers": f"{_ALL}[router-factory]",
    "http.middleware": f"{_FINDINGS}[middleware-factory]",
    "http.error_handlers": f"{_FINDINGS}[error-handler-factory]",
    "http.routes": "tests/test_host_stack_slots.py::test_a_stack_contribution_that_cannot_be_built_refuses_the_foreign_distribution",
    "lifecycle.steps": "tests/test_lifecycle_slot.py::test_a_contribution_that_is_no_step_refuses_its_distribution_as_a_whole",
    "lifecycle.tasks": f"{_ALL}[background-task]",
    "db.migrations": "tests/test_refusal_all_slots.py::test_a_foreign_chain_that_breaks_the_rules_stops_the_migration_with_one_sentence_and_nothing_is_upgraded",
    "settings.env": f"{_ALL}[settings-wrong-prefix]",
    "app.services": f"{_FINDINGS}[service]",
    "cli.commands": f"{_ALL}[command-no-command]",
    "mcp.tools": "tests/test_mcp_slots.py::test_a_tool_that_cannot_be_made_refuses_its_distribution_and_the_rest_works",
    "mcp.instructions": f"{_ALL}[mcp-instructions-no-text]",
    "mcp.gate": "tests/test_mcp_slots.py::test_a_gate_that_is_no_function_or_fails_is_refused_as_a_whole",
    "events.types": "tests/test_event_catalogue_slot.py::test_a_name_of_another_space_or_a_claim_on_the_browser_refuses_the_distribution",
    "discovery": "tests/test_refusal_all_slots.py::test_an_entry_point_that_does_not_load_is_a_refusal_with_a_finding_and_in_the_registry",
}


def test_every_slot_of_the_core_and_discovery_has_a_foreign_failure_case() -> None:
    """A slot the core declares later fails here until a case of a foreign failure in it is written and named above."""
    from openartifact_core import new_registry

    slots = {slot.name for slot in new_registry().slots()}
    assert slots | {"discovery"} == set(FOREIGN_FAILURE), (
        "every slot of the core needs a test of a foreign failure in FOREIGN_FAILURE"
    )
    root = Path(__file__).parent.parent
    for slot, test_id in FOREIGN_FAILURE.items():
        path, _, name = test_id.partition("::")
        function, _, case = name.partition("[")
        source = (root / path).read_text(encoding="utf-8")
        assert f"def {function}(" in source, f"{slot}: {test_id} does not exist"
        if case:
            assert f'"{case.rstrip("]")}"' in source, f"{slot}: the case {case} does not exist"
