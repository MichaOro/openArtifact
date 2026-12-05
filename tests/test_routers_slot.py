"""The HTTP routes are a slot of the core (``http.routers``, ADR-131 addendum 5): distribution 0 contributes its routers in the
order the application used to include them, a distribution adds a router (or a factory) that shows in the route table and in
OpenAPI of that application only, a factory that fails refuses its distribution as a whole (fail closed, add. 15) and the application starts without it."""

from __future__ import annotations

import re
from collections.abc import Callable

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.distribution import DISTRIBUTION, build_core
from openartifact_core import (
    ROUTERS_SLOT,
    Distribution,
    DistributionContext,
    FailClosedError,
    RouterError,
    build_routers,
)
from tests.test_routes_golden import route_table


def extra_router() -> APIRouter:
    router = APIRouter(prefix="/api/extra", tags=["extra"])

    @router.get("/ping")
    async def ping() -> dict[str, str]:
        return {"pong": "yes"}

    return router


def adding(*values: object, name: str = "notes") -> Distribution:
    def register(ctx: DistributionContext) -> None:
        for i, value in enumerate(values):
            ctx.contribute(ROUTERS_SLOT, f"{name}-{i}", value, order=5000 + i)

    return Distribution(name, "0.1", register, needs=("openartifact",))


@pytest.fixture
def with_distributions(monkeypatch: pytest.MonkeyPatch) -> Callable[[list[Distribution]], None]:
    def announce(found: list[Distribution]) -> None:
        monkeypatch.setattr("openartifact.distribution.discover", lambda group: found)

    return announce


def failing(app: FastAPI) -> APIRouter:
    raise RuntimeError("the factory cannot build its router")


def test_distribution_0_contributes_its_routers_in_hundreds() -> None:
    contributions = build_core().contributions(ROUTERS_SLOT)
    assert {c.distribution for c in contributions} == {"openartifact"}
    assert [c.order for c in contributions] == [100 * i for i in range(1, len(contributions) + 1)]
    keys = [c.key for c in contributions]
    assert keys[:2] == ["public-api", "api"]  # the open health route is tried before the rest
    assert keys[-2:] == ["events", "pages"]  # the pages come last: nothing of the API is shadowed


def test_a_router_and_a_factory_are_included_in_the_order_of_the_slot() -> None:
    first, second = extra_router(), APIRouter()
    built = build_routers(build_core([adding(first, lambda app: second)]), FastAPI())
    assert [r for who, r in built if who == "notes"] == [first, second]
    assert built[-2][0] == "notes"  # after distribution 0, which has the smaller numbers


def test_a_factory_may_answer_with_several_routers() -> None:
    one, two = APIRouter(), APIRouter()
    built = build_routers(build_core([adding(lambda app: [one, two])]), FastAPI())
    assert [r for who, r in built if who == "notes"] == [one, two]


def test_a_factory_gets_the_application_and_is_called_once() -> None:
    seen: list[FastAPI] = []

    def factory(app: FastAPI) -> APIRouter:
        seen.append(app)
        return APIRouter()

    app = FastAPI()
    build_routers(build_core([adding(factory)]), app)
    assert seen == [app]


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        (failing, "notes/notes-0: its factory failed (RuntimeError"),
        (42, "notes/notes-0 is neither a router nor a factory"),
        (lambda app: "text", "notes/notes-0: the factory did not answer with routers"),
    ],
    ids=["factory-raises", "wrong-value", "wrong-answer"],
)
def test_a_failing_factory_and_a_wrong_value_raise_with_the_distribution(
    value: object, reason: str
) -> None:
    """Owner decision (add. 15): they used to be skipped with a log line; the function alone raises, the host refuses the distribution."""
    with pytest.raises(RouterError, match=re.escape(reason)) as caught:
        build_routers(build_core([adding(value, extra_router())]), FastAPI())
    assert caught.value.distribution == "notes"
    assert isinstance(caught.value, FailClosedError)


def test_the_extra_router_is_in_the_table_and_in_openapi_of_its_app_only(
    migrated_settings: Settings,
    with_distributions: Callable[[list[Distribution]], None],
) -> None:
    with_distributions([adding(extra_router()), DISTRIBUTION])
    app = _create_app(migrated_settings)
    table = route_table(app)
    assert [r["path"] for r in table[-2:]] == [
        "/api/extra/ping",
        "/static",
    ]  # after the pages, before the mount
    assert table[-2]["tags"] == ["extra"]
    assert "/api/extra/ping" in app.openapi()["paths"]
    with TestClient(app) as client:
        assert client.get("/api/extra/ping").json() == {"pong": "yes"}
    # a second app of the same process without the distribution: nothing leaked
    with_distributions([DISTRIBUTION])
    other = _create_app(migrated_settings)
    assert "/api/extra/ping" not in other.openapi()["paths"]


def test_the_application_starts_without_the_whole_distribution_of_a_failing_factory(
    migrated_settings: Settings,
    with_distributions: Callable[[list[Distribution]], None],
) -> None:
    """Owner decision (add. 15): the good router of the same distribution is not served either."""
    with_distributions([adding(failing, extra_router()), DISTRIBUTION])
    app = _create_app(migrated_settings)
    assert [r.name for r in app.state.core.refused] == ["notes"]
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/api/extra/ping").status_code == 404


def test_the_introspection_lists_the_routers_with_key_order_and_owner(
    migrated_settings: Settings,
    with_distributions: Callable[[list[Distribution]], None],
) -> None:
    with_distributions([adding(extra_router()), DISTRIBUTION])
    described = _create_app(migrated_settings).state.core.describe()
    (slot,) = [s for s in described["slots"] if s["name"] == ROUTERS_SLOT]
    assert slot["owner"] == "core"
    rows = [(c["key"], c["order"], c["distribution"]) for c in slot["contributions"]]
    assert rows[0] == ("public-api", 100, "openartifact")
    assert rows[-1] == ("notes-0", 5000, "notes")
