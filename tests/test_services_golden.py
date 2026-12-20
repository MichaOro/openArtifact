"""The attributes on ``app.state`` after ``_create_app`` with the default settings: their names, the qualified names of their types
and the order they are first set in (ADR-131, add. 12). Written before the services became a slot of the core."""

from __future__ import annotations

import pytest
from starlette.datastructures import State

from openartifact.app import _create_app
from openartifact.config import Settings

EXPECTED: list[tuple[str, str]] = [
    # the host's own, before the slot of the services runs (it moved from the middle: the settings and the registry come first)
    ("settings", "openartifact.config.Settings"),
    ("core", "openartifact_core.registry.Registry"),
    ("env_settings", "builtins.dict"),
    ("forms", "builtins.dict"),
    # the pages other distributions add to the handbook (ADR-131, addendum 23): read once when the application is built
    ("handbook_documents", "builtins.list"),
    ("navigation", "openartifact.web.navigation.NavigationRegistry"),
    # the services, in the order they were made in before they became a slot
    ("event_bus", "openartifact_core.events.EventBus"),
    ("security_log", "openartifact.security_events.SecurityLog"),
    ("startup_findings", "openartifact.startup_findings_service.StartupFindings"),
    ("handbook_lock", "asyncio.locks.Lock"),
    ("secret_store", "openartifact.credentials.store.SecretStore"),
    ("credentials", "openartifact.credentials.service.CredentialService"),
    ("comments", "openartifact.comments.service.CommentService"),
    ("activity", "openartifact.activity.service.ActivityService"),
    ("observe", "openartifact.graph.observe_service.ObserveService"),
    ("telemetry", "openartifact.engine.telemetry.Telemetry"),
    ("code_limits", "openartifact.engine.executors.Limits"),
    ("engine", "openartifact.engine.runner.RunEngine"),
    ("assistant_board", "builtins.function"),
    ("assistant_notices", "openartifact.assistant.notices.NoticeBoard"),
    ("storage", "openartifact.api.status_cache.CachedCleaner"),
    ("guards", "openartifact.guards.service.GuardService"),
    ("artifacts", "openartifact.tasks.service.ArtifactService"),
    ("artifact_fields", "openartifact.artifact_fields.service.ArtifactFieldService"),
    ("agents", "openartifact.agents.service.AgentService"),
    ("providers", "openartifact.agents.providers.ProviderService"),
    ("runtimes", "openartifact.agents.external.management.RuntimeManager"),
    ("oidc", "builtins.NoneType"),
    ("sessions", "openartifact.sessions.SessionService"),
    ("card_watch", "openartifact.card_watch.CardWatch"),
    ("mcp_app", "starlette.applications.Starlette"),
    # the sizes stored now (ADR-178): built after the MCP server, which does not read it when it is built
    ("size_limits", "openartifact.engine.limits.LimitsSource"),
    # the server cache of costly answers (ADR-192): built before the wakes, read by the storage service when a pass is over
    ("cache", "openartifact.cache.ttl_cache.TtlCache"),
    # the wakes of the children for the cards above them (ADR-182): built last, it reads the engine and the artifact service
    ("wakes", "openartifact.tasks.wakes.CardWakes"),
]


def record(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    seen: dict[str, str] = {}
    original = State.__setattr__

    def spy(self: State, name: str, value: object) -> None:
        original(self, name, value)
        seen.setdefault(name, "")

    monkeypatch.setattr(State, "__setattr__", spy)
    app = _create_app(settings)
    monkeypatch.undo()
    return [(name, qualified(getattr(app.state, name))) for name in seen]


def qualified(value: object) -> str:
    kind = type(value)
    return f"{kind.__module__}.{kind.__qualname__}"


def test_the_attributes_of_app_state_in_order(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    found = record(migrated_settings, monkeypatch)
    assert found == EXPECTED
