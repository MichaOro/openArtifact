"""The HTTP routers of distribution 0, contributed to the slot ``http.routers`` of the core (ADR-131, addendum 5).

The order numbers are hundreds and reproduce the order in which ``app.py`` used to include the routers: Starlette tries routes in
the order they were included, so a path that two routers could answer goes to the earlier one. Leave a gap when a router is
added between two (150 between 100 and 200). The routers are looked up when the factory runs, not when this module is imported:
several API modules import the application or the distribution themselves.
"""

from __future__ import annotations

from collections.abc import Callable
from importlib import import_module

from fastapi import APIRouter, Depends, FastAPI

from openartifact_core import DistributionContext
from openartifact_core.routers import ROUTERS_SLOT

#: ``(app) -> router(s)``: what the slot takes besides a ready router.
Factory = Callable[[FastAPI], APIRouter | list[APIRouter]]


def _module(path: str, name: str = "router") -> Factory:
    """The router ``name`` of the module ``path`` (imported when the factory is called)."""

    def factory(app: FastAPI) -> APIRouter:
        router = getattr(import_module(path), name)
        assert isinstance(router, APIRouter)
        return router

    return factory


def _built(path: str, name: str, *args: object, **options: object) -> Factory:
    """The router ``<path>.<name>(*args)`` builds, for a router that is made with a prefix and tags."""

    def factory(app: FastAPI) -> APIRouter:
        router = getattr(import_module(path), name)(*args, **options)
        assert isinstance(router, APIRouter)
        return router

    return factory


def _guards(app: FastAPI) -> APIRouter:
    from openartifact.api.contract import GATED
    from openartifact.api.guards import build_guards_router

    outer = APIRouter(
        responses=GATED
    )  # the answers of a gated route, added to every route of the guards
    outer.include_router(build_guards_router("/api", ["guards"], editor=True))
    return outer


def _agents(app: FastAPI) -> list[APIRouter]:
    from openartifact.api.agents import routers
    from openartifact.security import require_api_token

    return list(routers([Depends(require_api_token)]))


def _api_v1(path: str, name: str, *args: object) -> Factory:
    """A router of the integration API: the token is its dependency (``/api/v1``)."""

    def factory(app: FastAPI) -> APIRouter:
        from openartifact.security import require_api_token

        router = getattr(import_module(path), name)(*args, [Depends(require_api_token)])
        assert isinstance(router, APIRouter)
        return router

    return factory


def _routers() -> list[tuple[str, Factory]]:
    """``(key, factory)`` in the order of inclusion."""
    return [
        ("public-api", _module("openartifact.api.routes", "public_router")),
        ("api", _module("openartifact.api.routes")),
        ("tasks", _module("openartifact.api.tasks")),
        ("lanes", _module("openartifact.api.lanes")),
        ("board-manifest", _module("openartifact.api.board_manifest")),
        (
            "states",
            _built(
                "openartifact.api.states",
                "build_states_router",
                "/api/board/states",
                ["states"],
                gated=True,
            ),
        ),
        (
            "sort",
            _built(
                "openartifact.api.sort",
                "build_sort_router",
                "/api/board/sort",
                ["sort"],
                gated=True,
            ),
        ),
        (
            "lane-header",
            _built(
                "openartifact.api.lane_header",
                "build_lane_header_router",
                "/api/board/lane-header",
                ["lane header"],
                gated=True,
            ),
        ),
        (
            "labels",
            _built(
                "openartifact.api.labels",
                "build_labels_router",
                "/api/board/labels",
                ["labels"],
                gated=True,
            ),
        ),
        (
            "page-tags",
            _built(
                "openartifact.api.page_tags",
                "build_page_tags_router",
                "/api",
                ["tags"],
                gated=True,
            ),
        ),
        ("card-rules", _module("openartifact.api.card_rules")),
        ("artifact-fields", _module("openartifact.api.artifact_fields")),
        ("executions", _module("openartifact.api.executions")),
        ("node-types", _module("openartifact.api.graphs", "node_types_router")),
        (
            "observe",
            _built(
                "openartifact.api.observe",
                "build_observe_router",
                "/api",
                ["pipelines"],
                "user",
                gated=True,
            ),
        ),
        ("pipelines", _module("openartifact.api.graphs", "pipelines_router")),
        ("actions", _module("openartifact.api.graphs", "actions_router")),
        ("runs", _module("openartifact.api.runs")),
        ("workbench", _module("openartifact.api.workbench")),
        ("rules", _module("openartifact.api.rules")),
        ("forms", _module("openartifact.api.forms")),
        ("guards", _guards),
        ("secrets", _module("openartifact.api.secrets")),
        ("credentials", _module("openartifact.api.credentials")),
        ("sessions", _module("openartifact.api.sessions")),
        ("session-check", _module("openartifact.api.session_check")),
        ("security-events", _module("openartifact.api.security_events")),
        ("startup-findings", _module("openartifact.api.startup_findings")),
        ("system", _module("openartifact.api.system")),
        ("v1", _module("openartifact.api.v1")),
        ("agents", _agents),
        (
            "settings",
            _built("openartifact.api.settings", "build_settings_router", "/api", ["settings"]),
        ),
        # the three that follow are for the browser only (ADR-125, card #283, card #262: a Bearer is refused)
        (
            "assistant",
            _built(
                "openartifact.api.assistant_settings",
                "build_assistant_router",
                "/api",
                ["settings"],
            ),
        ),
        (
            "handbook",
            _built(
                "openartifact.api.handbook_settings", "build_handbook_router", "/api", ["settings"]
            ),
        ),
        (
            "assistant-chat",
            _built(
                "openartifact.api.assistant_chat",
                "build_assistant_chat_router",
                "/api",
                ["assistant"],
            ),
        ),
        (
            "ui-layouts",
            _built(
                "openartifact.api.ui_layouts", "build_ui_layouts_router", "/api", ["ui-layouts"]
            ),
        ),
        (
            "settings-v1",
            _api_v1(
                "openartifact.api.settings", "build_settings_router", "/api/v1", ["integration API"]
            ),
        ),
        (
            "notifications",
            _built(
                "openartifact.api.notifications",
                "build_notifications_router",
                "/api",
                ["notifications"],
            ),
        ),
        (
            "notifications-v1",
            _api_v1(
                "openartifact.api.notifications",
                "build_notifications_router",
                "/api/v1",
                ["integration API"],
            ),
        ),
        (
            "ui-layouts-v1",
            _api_v1(
                "openartifact.api.ui_layouts",
                "build_ui_layouts_router",
                "/api/v1",
                ["integration API"],
            ),
        ),
        ("events", _module("openartifact.api.events")),
        ("pages", _module("openartifact.web.routes")),
    ]


#: The routers of the credentials, the sessions, the security events, the start findings and the system: never hidden or replaced.
LOCKED_ROUTERS = (
    "secrets",
    "credentials",
    "sessions",
    "session-check",
    "security-events",
    "startup-findings",
    "system",
)


def contribute_routers(ctx: DistributionContext) -> None:
    """Contribute the routers in the order ``app.py`` included them, 100 apart."""
    for position, (key, factory) in enumerate(_routers(), start=1):
        ctx.contribute(
            ROUTERS_SLOT,
            key,
            factory,
            order=position * 100,
            adapt="locked" if key in LOCKED_ROUTERS else "ordered",
        )
