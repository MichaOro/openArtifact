"""The lifecycle is a slot of the core (``lifecycle.steps``, ADR-131 addendum 6): distribution 0 contributes eight named steps in
hundreds, a distribution adds a step between two of them and it shows in the order of the calls, a step of the host that fails at the start is
treated as the application always treated a failure (nothing before it is stopped) and is logged by name, a foreign one is contained
(ADR-131, add. 15), the steps show in the
introspection."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import openartifact.database as db_mod
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.distribution import DISTRIBUTION, build_core
from openartifact_core import LIFECYCLE_SLOT, Distribution, DistributionContext, Step

NAMES = ["warnings", "database", "security", "recover", "guard_views", "handbook", "tasks", "mcp"]


def adding(*steps: tuple[str, int, Step | object], name: str = "notes") -> Distribution:
    def register(ctx: DistributionContext) -> None:
        for key, order, value in steps:
            ctx.contribute(LIFECYCLE_SLOT, key, value, order=order)

    return Distribution(name, "0.1", register, needs=("openartifact",))


@pytest.fixture
def with_distributions(monkeypatch: pytest.MonkeyPatch) -> Callable[[list[Distribution]], None]:
    def announce(found: list[Distribution]) -> None:
        monkeypatch.setattr("openartifact.distribution.discover", lambda group: found)

    return announce


@pytest.fixture
def calls(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> tuple[list[str], Callable[[], FastAPI]]:
    """The calls of some of the real steps, recorded and passed on, and the maker of the application."""
    seen: list[str] = []

    def record(owner: object, name: str, label: str) -> None:
        real = getattr(owner, name)

        async def wrapped(*args: Any, **kwargs: Any) -> Any:
            seen.append(label)
            return await real(*args, **kwargs)

        def plain(*args: Any, **kwargs: Any) -> Any:
            seen.append(label)
            return real(*args, **kwargs)

        monkeypatch.setattr(owner, name, wrapped if asyncio.iscoroutinefunction(real) else plain)

    def make() -> FastAPI:
        app = _create_app(migrated_settings)
        record(db_mod, "build_engine", "database.start")
        record(db_mod, "dispose_engine", "database.stop")
        record(app.state.security_log, "prune", "security.start")
        record(app.state.engine, "recover", "recover.start")
        record(app.state.engine, "shutdown", "recover.stop")
        return app

    return seen, make


def step(label: str, seen: list[str], *, fail: str = "") -> Step:
    async def start(app: FastAPI) -> None:
        seen.append(f"{label}.start")
        if fail == "start":
            raise RuntimeError(f"{label} cannot start")

    async def stop(app: FastAPI) -> None:
        seen.append(f"{label}.stop")
        if fail == "stop":
            raise RuntimeError(f"{label} cannot stop")

    return Step(label, start, stop)


def test_distribution_0_contributes_eight_named_steps_in_hundreds() -> None:
    contributions = build_core().contributions(LIFECYCLE_SLOT)
    assert [c.key for c in contributions] == NAMES
    assert [c.order for c in contributions] == [100 * i for i in range(1, 9)]
    assert {c.distribution for c in contributions} == {"openartifact"}
    assert all(isinstance(c.value, Step) for c in contributions)


def test_the_steps_show_in_the_introspection() -> None:
    (slot,) = [s for s in build_core().describe()["slots"] if s["name"] == LIFECYCLE_SLOT]
    assert slot["owner"] == "core" and slot["kind"] == "additive"
    assert [c["key"] for c in slot["contributions"]] == NAMES
    assert {c["value"] for c in slot["contributions"]} == {"Step"}
    assert [c["order"] for c in slot["contributions"]] == [100 * i for i in range(1, 9)]


def test_a_step_of_another_distribution_runs_between_two_and_stops_in_reverse(
    calls: tuple[list[str], Callable[[], FastAPI]],
    with_distributions: Callable[[list[Distribution]], None],
) -> None:
    seen, make = calls
    extra = adding(("between", 250, step("between", seen)), ("last", 900, step("last", seen)))
    with_distributions([DISTRIBUTION, extra])
    with TestClient(make()):
        seen.append("-- serving --")
    assert seen == [
        "database.start",
        "between.start",  # after the database (200), before the security events (300)
        "security.start",
        "recover.start",
        "last.start",  # after the MCP server (800): the last to start ...
        "-- serving --",
        "last.stop",  # ... the first to stop
        "recover.stop",
        "between.stop",  # the database is still open here; disposed right after
        "database.stop",
    ]


def test_a_step_of_the_host_that_fails_at_the_start_stops_nothing_and_is_logged_by_name(
    calls: tuple[list[str], Callable[[], FastAPI]],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen, make = calls
    app = make()

    async def broken() -> None:
        raise RuntimeError("security cannot start")

    monkeypatch.setattr(app.state.security_log, "prune", broken)
    with (
        caplog.at_level(logging.ERROR, logger="openartifact_core.lifecycle"),
        pytest.raises(RuntimeError, match="security cannot start"),
        TestClient(app),
    ):
        pytest.fail("the application must not serve")  # pragma: no cover
    # as before: what started stays as it is, the later steps do not start, nothing is stopped or disposed
    assert seen == ["database.start"]
    assert db_mod._engine is not None
    asyncio.run(db_mod.dispose_engine())
    assert any(
        "lifecycle step openartifact/security failed to start (RuntimeError: security cannot start)"
        in m
        and "the steps before it are not stopped" in m
        for m in (r.getMessage() for r in caplog.records)
    )


def test_a_foreign_step_that_fails_at_the_start_stops_its_distribution_and_the_others_go_on(
    calls: tuple[list[str], Callable[[], FastAPI]],
    with_distributions: Callable[[list[Distribution]], None],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Owner decision (add. 15): it used to end the application. The lifespan runs after the build, so the distribution is stopped,
    not left out: its started steps are stopped at once, its later steps do not start, the others and the host are not affected."""
    seen, make = calls
    bad = adding(
        ("before", 250, step("before", seen)),
        ("boom", 260, step("boom", seen, fail="start")),
        ("after", 270, step("after", seen)),
    )
    other = adding(("fine", 280, step("fine", seen)), name="other")
    with_distributions([DISTRIBUTION, bad, other])
    with (
        caplog.at_level(logging.ERROR, logger="openartifact_core.lifecycle"),
        TestClient(make()) as client,
    ):
        seen.append("-- serving --")
        assert client.get("/health").status_code == 200
        (finding,) = [
            f for f in client.get("/api/startup-findings").json() if f["subject"] == "notes"
        ]
    assert seen == [
        "database.start",
        "before.start",
        "boom.start",  # fails: the steps of notes that started are stopped now, at once
        "before.stop",
        "fine.start",  # another distribution is not affected
        "security.start",
        "recover.start",
        "-- serving --",
        "recover.stop",
        "fine.stop",
        "database.stop",
    ]  # nothing of notes is stopped twice or started later
    assert finding["code"] == "distribution_start_failed"
    assert "its step 'boom' failed to start (RuntimeError)" in finding["message"]
    assert "boom cannot start" not in finding["message"]  # the kind of the error, never its text
    assert any(
        "lifecycle step notes/boom failed to start (RuntimeError: boom cannot start)"
        in r.getMessage()
        for r in caplog.records
    )


def test_a_golden_start_has_no_start_finding(
    calls: tuple[list[str], Callable[[], FastAPI]],
) -> None:
    _, make = calls
    with TestClient(make()) as client:
        assert client.get("/api/startup-findings").json() == []


def test_a_step_that_fails_at_the_stop_leaves_the_steps_before_it_unstopped(
    calls: tuple[list[str], Callable[[], FastAPI]],
    with_distributions: Callable[[list[Distribution]], None],
    caplog: pytest.LogCaptureFixture,
) -> None:
    seen, make = calls
    with_distributions([DISTRIBUTION, adding(("late", 650, step("late", seen, fail="stop")))])
    with (
        caplog.at_level(logging.ERROR, logger="openartifact_core.lifecycle"),
        pytest.raises(RuntimeError, match="late cannot stop"),
        TestClient(make()),
    ):
        pass
    assert seen[-1] == "late.stop"  # the engine was not shut down, the database not disposed
    assert "recover.stop" not in seen and "database.stop" not in seen
    assert "lifecycle step notes/late failed to stop" in caplog.text
    asyncio.run(db_mod.dispose_engine())


def test_a_contribution_that_is_no_step_refuses_its_distribution_as_a_whole(
    calls: tuple[list[str], Callable[[], FastAPI]],
    with_distributions: Callable[[list[Distribution]], None],
) -> None:
    # owner decision (add. 15): it used to be logged and skipped, the rest of the distribution stayed in
    seen, make = calls
    with_distributions(
        [DISTRIBUTION, adding(("odd", 250, "not a step"), ("good", 260, step("good", seen)))]
    )
    with TestClient(make()) as client:
        assert [r.name for r in client.app.state.core.refused] == ["notes"]  # type: ignore[attr-defined]
        (found,) = client.get("/api/startup-findings").json()
        assert found["code"] == "distribution_refused"
        assert "is no Step" in found["message"]
    assert seen == [
        "database.start",
        "security.start",
        "recover.start",
        "recover.stop",
        "database.stop",
    ]
