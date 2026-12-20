"""The middleware, the error handlers, the single routes and the background tasks are slots of the core (ADR-131, addendum 10):
distribution 0 contributes its own in hundreds, a distribution adds a middleware (visible in a header of every answer), a handler,
a route and a task (started and cancelled in order), the slots show in the introspection, and a contribution that cannot be built
stops the start instead of leaving the stack without it (fail closed)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.testclient import TestClient
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.distribution import build_core
from openartifact_core import (
    ERROR_HANDLERS_SLOT,
    MIDDLEWARE_SLOT,
    ROUTES_SLOT,
    TASKS_SLOT,
    BackgroundTask,
    Distribution,
    DistributionContext,
    ErrorHandler,
    Middleware,
)

MIDDLEWARE = [
    "security-headers",
    "compression",  # ADR-188: gzip for pages and JSON, at 150
    "host-check",
    "body-limit",
    "cross-site-guard",
    "access-gate",
    "size-limits",  # ADR-178: the sizes a request reads, at 550
    "audit-trail",
]


class Stamp:
    """Adds a header to every answer, so a test sees that the middleware ran and where it sits."""

    def __init__(self, app: ASGIApp, name: str) -> None:
        self.app = app
        self.name = name

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def stamped(message: Any) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = [*message["headers"], (b"x-stamp", self.name.encode())]
            await send(message)

        await self.app(scope, receive, stamped)


class TeapotError(Exception):
    pass


def adding(*contributions: tuple[str, str, object, int]) -> Distribution:
    def register(ctx: DistributionContext) -> None:
        for slot, key, value, order in contributions:
            ctx.contribute(slot, key, value, order=order)

    return Distribution("notes", "0.1", register, needs=("openartifact",))


@pytest.fixture
def make(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> Callable[[Distribution], FastAPI]:
    def build(extra: Distribution) -> FastAPI:
        monkeypatch.setattr("openartifact.distribution.discover", lambda group: [extra])
        return _create_app(migrated_settings.model_copy(update={"allowed_hosts": "testserver"}))

    return build


def test_distribution_0_contributes_its_stack_in_hundreds() -> None:
    core = build_core()
    middleware = core.contributions(MIDDLEWARE_SLOT)
    assert [c.key for c in middleware] == MIDDLEWARE
    assert [c.order for c in middleware] == [100, 150, 200, 300, 400, 500, 550, 600]
    handlers = core.contributions(ERROR_HANDLERS_SLOT)
    assert [c.key for c in handlers] == [
        "validation",
        "refusal",
        "application",
        "configuration",
        "unexpected",
    ]
    # distribution 0 contributes no route any more: /mcp is the core's, mounted behind its gate (addendum 28)
    assert core.contributions(ROUTES_SLOT) == []
    tasks = core.contributions(TASKS_SLOT)
    assert [(c.key, c.order) for c in tasks] == [
        ("storage", 100),
        ("queue_watch", 200),
        ("sweeper", 300),
        ("wake_watch", 400),  # ADR-182: delivers the wakes that are still remembered for a card
    ]
    for contributions in (middleware, handlers, tasks):
        assert {c.distribution for c in contributions} == {"openartifact"}


def test_the_four_slots_show_in_the_introspection() -> None:
    slots = {s["name"]: s for s in build_core().describe()["slots"]}
    for name, value, count in (
        (MIDDLEWARE_SLOT, "Middleware", 8),
        (ERROR_HANDLERS_SLOT, "ErrorHandler", 5),
        (TASKS_SLOT, "BackgroundTask", 4),
    ):
        slot = slots[name]
        assert slot["owner"] == "core" and slot["kind"] == "additive" and slot["description"]
        assert len(slot["contributions"]) == count
        assert {c["value"] for c in slot["contributions"]} == {value}


def test_a_middleware_of_another_distribution_wraps_the_stack_where_its_number_says(
    make: Callable[[Distribution], FastAPI],
) -> None:
    extra = adding(
        (MIDDLEWARE_SLOT, "outer", Middleware(Stamp, {"name": "outer"}), 50),
        (MIDDLEWARE_SLOT, "inner", Middleware(Stamp, lambda app: {"name": "inner"}), 650),
    )
    app = make(extra)
    names = [getattr(m.cls, "__name__", "") for m in app.user_middleware]
    assert names == [
        "Stamp",
        "SecurityHeaders",
        "CompressResponses",  # ADR-188: at 150
        "HostCheck",
        "BodyLimit",
        "CrossSiteGuard",
        "AccessGate",
        "InEffect",  # ADR-178: at 550
        "AuditTrail",
        "Stamp",
    ]
    assert [
        m.kwargs["name"] for m in app.user_middleware if getattr(m.cls, "__name__", "") == "Stamp"
    ] == ["outer", "inner"]
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.headers.get_list("x-stamp") == [
        "inner",
        "outer",
    ]  # the inner one answers first, the outer one last
    assert "content-security-policy" in response.headers  # the shipped middleware is still there


def test_an_outermost_middleware_also_stamps_what_the_host_check_refuses(
    make: Callable[[Distribution], FastAPI],
) -> None:
    app = make(adding((MIDDLEWARE_SLOT, "outer", Middleware(Stamp, {"name": "outer"}), 50)))
    with TestClient(app) as client:
        refused = client.get("/api/tasks", headers={"host": "evil.example"})
    assert refused.status_code == 400
    assert refused.headers["x-stamp"] == "outer"


def test_an_error_handler_and_a_route_of_another_distribution_are_installed(
    make: Callable[[Distribution], FastAPI],
) -> None:
    async def teapot(request: Any, exc: TeapotError) -> JSONResponse:
        return JSONResponse(status_code=418, content={"detail": "short and stout"})

    async def brew(request: Any) -> PlainTextResponse:
        raise TeapotError

    extra = adding(
        (ERROR_HANDLERS_SLOT, "teapot", ErrorHandler(TeapotError, lambda app: teapot), 500),
        (ROUTES_SLOT, "brew", lambda app: Route("/brew", brew), 200),
    )
    app = make(extra)
    paths = [getattr(r, "path", "") for r in app.router.routes]
    assert paths.index("/mcp") < paths.index(
        "/brew"
    )  # /mcp is installed before the routes of the slot
    first_router = next(
        i for i, r in enumerate(app.router.routes) if hasattr(r, "effective_candidates")
    )
    assert paths.index("/brew") < first_router  # both before every router
    with TestClient(app) as client:
        response = client.get("/brew")
    assert (response.status_code, response.json()) == (418, {"detail": "short and stout"})


def test_background_tasks_of_another_distribution_start_after_the_steps_before_and_are_cancelled_in_order(
    make: Callable[[Distribution], FastAPI],
) -> None:
    seen: list[str] = []

    def loop(name: str) -> Callable[[FastAPI], Any]:
        async def forever() -> None:
            seen.append(f"{name} begins")
            try:
                await asyncio.sleep(3600)
            except asyncio.CancelledError:
                seen.append(f"{name} cancelled")
                raise

        return lambda app: forever()

    extra = adding(
        (TASKS_SLOT, "first", BackgroundTask("first", loop("first")), 50),
        (TASKS_SLOT, "last", BackgroundTask("last", loop("last")), 900),
        (TASKS_SLOT, "off", BackgroundTask("off", loop("off"), lambda app: False), 950),
    )
    app = make(extra)
    with TestClient(app) as client:
        client.get("/health")  # the tasks run once the service answers
        seen.append("-- serving --")
    assert seen == [
        "first begins",
        "last begins",
        "-- serving --",
        "first cancelled",
        "last cancelled",
    ]
    assert app.state.background_tasks and all(t.done() for t in app.state.background_tasks)


def test_a_task_that_is_no_background_task_refuses_the_foreign_distribution(
    make: Callable[[Distribution], FastAPI],
) -> None:
    # owner decision (ADR-131 add. 15): it used to be logged and skipped, the distribution stays in
    app = make(adding((TASKS_SLOT, "odd", "not a task", 50)))
    (refusal,) = app.state.core.refused
    assert refusal.name == "notes"
    assert "is no BackgroundTask" in refusal.reason


@pytest.mark.parametrize(
    ("slot", "value", "message"),
    [
        (MIDDLEWARE_SLOT, "not a middleware", "is no Middleware"),
        (ERROR_HANDLERS_SLOT, "not a handler", "is no ErrorHandler"),
        (ROUTES_SLOT, "not a route", "is no route"),
    ],
)
def test_a_stack_contribution_that_cannot_be_built_refuses_the_foreign_distribution(
    make: Callable[[Distribution], FastAPI], slot: str, value: object, message: str
) -> None:
    # fail closed for its traffic (ADR-131 add. 10): the application starts without the whole distribution, and says so
    app = make(adding((slot, "odd", value, 50)))
    (refusal,) = app.state.core.refused
    assert refusal.name == "notes"
    assert message in refusal.reason


def test_a_middleware_whose_options_cannot_be_made_refuses_the_foreign_distribution(
    make: Callable[[Distribution], FastAPI],
) -> None:
    def broken(app: FastAPI) -> dict[str, Any]:
        raise RuntimeError("no options")

    app = make(adding((MIDDLEWARE_SLOT, "broken", Middleware(Stamp, broken), 50)))
    (refusal,) = app.state.core.refused
    assert "cannot be built (RuntimeError)" in refusal.reason
    assert "no options" not in refusal.reason  # the text of the error stays in the log
    assert "x-stamp" not in {k.lower() for k in TestClient(app).get("/health").headers}
