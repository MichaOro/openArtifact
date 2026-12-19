"""The services of distribution 0 on ``app.state``, as contributions to the slot ``app.services`` of the core (ADR-131, addendum on
services).

They were written out in ``_create_app`` (``app.py``); the wiring is the same, moved here, and the order of the slot is the order
they were made in, 100 apart: a service of another distribution takes a number between two of them. A builder reads the services
before it from ``app.state``; what it hands on as a function (the board tools, the artifacts of a node) reads the later ones when it
is called, not when it is built. The host sets ``app.state.settings`` and ``app.state.core`` before the slot runs.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import FastAPI

from openartifact import card_watch, database
from openartifact.activity.service import ActivityService
from openartifact.agents.external.management import RuntimeManager
from openartifact.agents.providers import ProviderService
from openartifact.agents.service import AgentService
from openartifact.api.board_tools import BoardTools
from openartifact.api.status_cache import CachedCleaner
from openartifact.artifact_fields.service import ArtifactFieldService
from openartifact.assistant.notices import NoticeBoard
from openartifact.cache import TtlCache
from openartifact.card_watch import CardWatch
from openartifact.comments.service import CommentService
from openartifact.credentials.service import CredentialService
from openartifact.credentials.store import SecretStore
from openartifact.engine.agent_turns import TurnStore
from openartifact.engine.cards_gateway import SqlCardsGateway
from openartifact.engine.executors import Limits
from openartifact.engine.limits import LimitsSource
from openartifact.engine.runner import RunEngine
from openartifact.engine.storage import Cleaner
from openartifact.engine.telemetry import Telemetry
from openartifact.engine.workbench import Workbench
from openartifact.event_catalogue import HOST
from openartifact.graph.observe_service import ObserveService
from openartifact.guards.monitor import GuardSettings
from openartifact.guards.service import GuardService
from openartifact.oidc import Oidc
from openartifact.security_events import SecurityLog
from openartifact.sessions import SessionService
from openartifact.startup_findings_service import StartupFindings
from openartifact.tasks.node_gateway import NodeArtifacts
from openartifact.tasks.service import ArtifactService
from openartifact.tasks.wakes import CardWakes, children_progress
from openartifact_core import (
    SERVICES_SLOT,
    DistributionContext,
    EventBus,
    Service,
    build_event_bus,
    build_mcp_app,
)


def _event_bus(app: FastAPI) -> EventBus:
    # the core's bus; in debug mode it says when a name is published that the catalogue does not declare (the behaviour is the same)
    return build_event_bus(
        app.state.core,
        host=HOST,
        debug=app.state.settings.debug,
        max_subscribers=app.state.settings.max_sse_subscribers,
    )


def _cache(app: FastAPI) -> TtlCache:
    # the server cache of answers that are costly to make and the same for a while (ADR-192): one per application, never a module global.
    # Bound: only changes made inside this process drop an entry. `openartifact external install` (external_cli.py) runs in another
    # process and cannot drop the cached tools status of the runtimes, so the server may show the old status until the 30 s TTL ends.
    return TtlCache()


def _security_log(app: FastAPI) -> SecurityLog:
    # The security events (WP-06): a row per event and a JSON line on the logger ``openartifact.security``.
    return SecurityLog(database.new_session, app.state.settings.security_events_keep_days)


def _startup_findings(app: FastAPI) -> StartupFindings:
    return StartupFindings(database.new_session, app.state.security_log, app.state.event_bus)


def _handbook_lock(app: FastAPI) -> asyncio.Lock:
    return asyncio.Lock()  # one handbook sync at a time (card #283)


def _secret_store(app: FastAPI) -> SecretStore:
    return SecretStore(database.new_session, app.state.settings)


def _credentials(app: FastAPI) -> CredentialService:
    service = CredentialService(
        database.new_session, app.state.secret_store, app.state.settings, app.state.event_bus
    )
    service.audit = app.state.security_log.record
    return service


def _comments(app: FastAPI) -> CommentService:
    return CommentService(database.new_session, app.state.event_bus)


def _activity(app: FastAPI) -> ActivityService:
    return ActivityService(database.new_session)


def _card_watch(app: FastAPI) -> CardWatch:
    # watching a card (ADR-149): the hooks where a history entry is written and an execution ends get the bus from here
    card_watch.bind(app.state.event_bus)
    return CardWatch(database.new_session, app.state.event_bus)


def _observe(app: FastAPI) -> ObserveService:
    return ObserveService(database.new_session, app.state.event_bus)


def _telemetry(app: FastAPI) -> Telemetry:
    # What the agents of a running execution do, in memory: the ``agent.*`` facts of the guards (ADR-060 addendum).
    return Telemetry()


def _engine(app: FastAPI) -> RunEngine:
    settings = app.state.settings

    def publish(event_type: str, data: dict[str, Any]) -> object:
        app.state.telemetry.record(event_type, data)  # what the guards read ...
        return app.state.event_bus.publish(event_type, data)  # ... and what the pages show

    limits = Limits.from_settings(
        settings,
        secrets=app.state.secret_store.resolve,
        comments=app.state.comments,
        credential_settings=app.state.credentials.settings_of,
        publish=publish,
        cards=SqlCardsGateway(database.new_session),
        # the board tools of an agent node (ADR-079): made when a run asks, the services come after the engine; the run and the
        # agent are the engine's, never the caller's (ADR-111)
        board=lambda run=None, agent=None: BoardTools(
            app.state.artifacts,
            app.state.artifact_fields,
            app.state.comments,
            app.state.activity,
            channel="run",
            run=run,
            agent=agent,
        ),
        # what the Artifact node does to artifacts (ADR-111), through the same service as the API and MCP
        # (the wake service is built after the engine, so the node reaches it when it runs, ADR-182)
        artifacts=lambda: NodeArtifacts(
            app.state.artifacts,
            app.state.artifact_fields,
            settings.public_url,
            lambda: app.state.wakes,
        ),
        # every run of code is a security event (WP-06); the run's actor is the engine
        audit=lambda action, outcome, target, detail: app.state.security_log.record(
            action, outcome, target, detail, who="engine"
        ),
        # the files a Workbench node keeps for the card (ADR-123)
        workbench=Workbench(database.new_session),
        # the rounds of an agent step, written while it works (card #430)
        turns=TurnStore(database.new_session),
        # how far the children of a card are, for the node Wait for children (ADR-182)
        children_progress=children_progress(database.new_session),
    )
    # what the check of code syntax reads (the runtime that runs code and the operator's limits): the engine does not hand it out
    app.state.code_limits = limits
    return RunEngine(
        app.state.event_bus,
        database.new_session,
        max_runs=settings.max_concurrent_runs,
        limits=limits,
        history_default_keep=settings.execution_history_default_keep,
        guards=GuardSettings(
            min_interval_seconds=settings.guard_min_interval_seconds,
            max_firings=settings.guard_max_firings,
            timeout_seconds=settings.guard_timeout_seconds,
            heartbeat_spacing_seconds=settings.heartbeat_min_spacing_seconds,
        ),
        telemetry=app.state.telemetry,
    )


def _assistant_board(app: FastAPI) -> Any:
    # the board tools of an assistant session (card #268): channel ``assistant``, no run; the domain code gets them from here
    return lambda agent: BoardTools(
        app.state.artifacts,
        app.state.artifact_fields,
        app.state.comments,
        app.state.activity,
        channel="assistant",
        agent=agent,
    )


def _assistant_notices(app: FastAPI) -> NoticeBoard:
    # the small notices of the assistant window (card #290), e.g. GitHub's limit without a token
    return NoticeBoard(app.state.event_bus)


def _storage(app: FastAPI) -> Cleaner:
    # The data storage pass, the shrink and the numbers the Data storage section shows (ADR-084).
    # Bound: a clean, a shrink or saving the rules by hand drops the cached storage status at once. The automatic retention cleanup the
    # engine runs after a run (engine/history.py apply_rules) does not, as the engine must not depend on the API layer's cache: after a
    # run the shown storage figures may be up to the cache's TTL old.
    settings = app.state.settings
    return CachedCleaner(
        database.new_session,
        app.state.engine.history,
        settings.data_dir / settings.database_filename,
        app.state.event_bus,
        findings=app.state.startup_findings,
        cache=lambda: (
            app.state.cache
        ),  # built after it (the order of the slot): read when a pass is over
    )


def _guards(app: FastAPI) -> GuardService:
    return GuardService(
        database.new_session, app.state.event_bus, app.state.settings.guard_min_interval_seconds
    )


def _artifacts(app: FastAPI) -> ArtifactService:
    return ArtifactService(
        database.new_session,
        app.state.event_bus,
        app.state.engine,
        findings=app.state.startup_findings,
    )


def _artifact_fields(app: FastAPI) -> ArtifactFieldService:
    return ArtifactFieldService(database.new_session, app.state.event_bus)


def _agents(app: FastAPI) -> AgentService:
    return AgentService(database.new_session, app.state.event_bus)


def _providers(app: FastAPI) -> ProviderService:
    return ProviderService(
        database.new_session, app.state.event_bus, app.state.settings, app.state.secret_store
    )


def _runtimes(app: FastAPI) -> RuntimeManager:
    # the external coding-agent CLIs: status, install, rollback (ADR-116)
    return RuntimeManager(app.state.settings)


def _oidc(app: FastAPI) -> Oidc | None:
    return Oidc(app.state.settings) if app.state.settings.oidc_enabled else None


def _sessions(app: FastAPI) -> SessionService:
    # browser sessions kept on the server (WP-05); an SSO session is checked against the list of who may sign in at every use
    return SessionService(
        database.new_session,
        app.state.settings,
        app.state.oidc.allowed if app.state.oidc else None,
    )


def _mcp_app(app: FastAPI) -> Any:
    # The MCP server belongs to the core (ADR-131, add. 28): it is built from the slot mcp.tools, so after every service it reads.
    # It is not served here: the host mounts it at /mcp behind the gates of mcp.gate (app.py, install_mcp).
    return build_mcp_app(app, app.state.core)


def _wakes(app: FastAPI) -> CardWakes:
    # a child wakes the card above it and a card that waits for its children goes on (ADR-182): it tells the engine to look at the wakes
    # remembered for a card when a run of it is over, so it is built after the engine and the artifact service
    return CardWakes(
        database.new_session, app.state.event_bus, app.state.engine, app.state.artifacts
    )


def _size_limits(app: FastAPI) -> LimitsSource:
    # the sizes stored now (ADR-178): read at the start (lifecycle, step recover), read again by a change of the run limits; a request reads
    # them through the middleware size-limits, the background through the lifespan
    return LimitsSource()


#: ``(name, build)`` in the order they are built, 100 apart. ``settings`` and ``core`` are the host's and come before all of them.
SERVICES = [
    ("event_bus", _event_bus),
    ("security_log", _security_log),
    ("startup_findings", _startup_findings),
    ("handbook_lock", _handbook_lock),
    ("secret_store", _secret_store),
    ("credentials", _credentials),
    ("comments", _comments),
    ("activity", _activity),
    ("observe", _observe),
    ("telemetry", _telemetry),
    ("engine", _engine),
    ("assistant_board", _assistant_board),
    ("assistant_notices", _assistant_notices),
    ("storage", _storage),
    ("guards", _guards),
    ("artifacts", _artifacts),
    ("artifact_fields", _artifact_fields),
    ("agents", _agents),
    ("providers", _providers),
    ("runtimes", _runtimes),
    ("oidc", _oidc),
    ("sessions", _sessions),
    ("card_watch", _card_watch),
    ("mcp_app", _mcp_app),
    ("size_limits", _size_limits),
    ("cache", _cache),
    ("wakes", _wakes),
]


#: The services behind the credentials, the sessions and sign-in, the security log and the start findings: never hidden or replaced.
LOCKED_SERVICES = (
    "security_log",
    "startup_findings",
    "secret_store",
    "credentials",
    "oidc",
    "sessions",
)


def contribute_services(ctx: DistributionContext) -> None:
    """Contribute the services, 100 apart: a service of another distribution fits between two with a number like 250."""
    for position, (name, build) in enumerate(SERVICES, start=1):
        ctx.contribute(
            SERVICES_SLOT,
            name,
            Service(name, build),
            order=position * 100,
            adapt="locked" if name in LOCKED_SERVICES else "ordered",
        )
