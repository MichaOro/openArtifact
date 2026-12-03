"""The application factory: settings in, a FastAPI app out (middleware, services, routes, lifespan)."""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from starlette.routing import Route

from openartifact import database, process_lock
from openartifact.activity.service import ActivityService
from openartifact.agents.external.management import RuntimeManager
from openartifact.agents.providers import ProviderService
from openartifact.agents.service import AgentService
from openartifact.api.agents import routers as agent_routers
from openartifact.api.artifact_fields import router as artifact_fields_router
from openartifact.api.assistant_chat import build_assistant_chat_router
from openartifact.api.assistant_settings import build_assistant_router
from openartifact.api.audit import AuditTrail
from openartifact.api.board_tools import BoardTools
from openartifact.api.card_rules import router as card_rules_router
from openartifact.api.contract import GATED
from openartifact.api.credentials import router as credentials_router
from openartifact.api.events import router as events_router
from openartifact.api.executions import router as executions_router
from openartifact.api.forms import router as forms_router
from openartifact.api.graphs import actions_router, node_types_router, pipelines_router
from openartifact.api.guards import build_guards_router
from openartifact.api.handbook_settings import build_handbook_router
from openartifact.api.hardening import (
    BodyLimit,
    CrossSiteGuard,
    HeaderPolicy,
    HostCheck,
    SecurityHeaders,
)
from openartifact.api.labels import build_labels_router
from openartifact.api.lane_header import build_lane_header_router
from openartifact.api.lanes import router as lanes_router
from openartifact.api.mcp import build_mcp
from openartifact.api.observe import build_observe_router
from openartifact.api.routes import public_router as public_api_router
from openartifact.api.routes import router as api_router
from openartifact.api.rules import router as rules_router
from openartifact.api.runs import router as runs_router
from openartifact.api.secrets import router as secrets_router
from openartifact.api.security_events import router as security_events_router
from openartifact.api.sessions import router as sessions_router
from openartifact.api.settings import build_settings_router
from openartifact.api.sort import build_sort_router
from openartifact.api.startup_findings import router as startup_findings_router
from openartifact.api.states import build_states_router
from openartifact.api.tasks import router as tasks_router
from openartifact.api.ui_layouts import build_ui_layouts_router
from openartifact.api.v1 import router as v1_router
from openartifact.api.workbench import router as workbench_router
from openartifact.artifact_fields.service import ArtifactFieldService
from openartifact.assistant import session as assistant_session
from openartifact.assistant.notices import NoticeBoard
from openartifact.comments.service import CommentService
from openartifact.config import DEFAULT_SECRET_KEY, Settings, get_settings
from openartifact.credentials.service import CredentialService
from openartifact.credentials.store import SecretStore
from openartifact.engine import guard_views
from openartifact.engine.agent_turns import TurnStore
from openartifact.engine.cards_gateway import SqlCardsGateway
from openartifact.engine.executors import Limits
from openartifact.engine.runner import RunEngine
from openartifact.engine.storage import Cleaner
from openartifact.engine.telemetry import Telemetry
from openartifact.engine.workbench import Workbench
from openartifact.events import EventBus
from openartifact.exceptions import (
    ArtifactError,
    ConfigurationError,
    OpenArtifactError,
)
from openartifact.graph.observe_service import ObserveService
from openartifact.guards.monitor import GuardSettings
from openartifact.guards.service import GuardService
from openartifact.handbook import store as handbook_store
from openartifact.logging_config import configure_logging
from openartifact.oidc import Oidc
from openartifact.security import AccessGate, TokenProtected, require_api_token
from openartifact.security_events import SecurityLog
from openartifact.sessions import SessionService
from openartifact.startup_findings import collect as collect_startup_findings
from openartifact.startup_findings_service import StartupFindings
from openartifact.tasks.node_gateway import NodeArtifacts
from openartifact.tasks.service import ArtifactService
from openartifact.version import __version__
from openartifact.web.navigation import build_registry
from openartifact.web.routes import router as web_router
from openartifact.web.static import RevalidatingStaticFiles

logger = logging.getLogger(__name__)


def _create_app(settings: Settings) -> FastAPI:
    """Create and configure the FastAPI application (middleware, services, handlers, routes)."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        """Application lifespan: the data directory's lock around startup, serving and shutdown.

        The lock comes first, so a second process on the same data directory is refused before it
        recovers runs (ADR-094); it is released however the rest ends.
        """
        with process_lock.hold(settings.data_dir):
            async with serve(app):
                yield

    @asynccontextmanager
    async def serve(app: FastAPI) -> AsyncGenerator[None, None]:
        """Startup and shutdown events."""
        # ── Startup ──────────────────────────────────────────
        logger.info(
            "Starting OpenArtifact %s on %s:%d",
            __version__,
            settings.host,
            settings.port,
        )
        logger.info("Environment: %s", "production" if settings.is_production else "development")
        logger.info("Logging level: %s", settings.log_level)

        if not settings.secret_key or settings.secret_key == DEFAULT_SECRET_KEY:
            logger.warning("Using default SECRET_KEY — not suitable for production")
        if not settings.api_token:
            logger.warning(
                "No OPENARTIFACT_API_TOKEN: the web interface and the browser API are open to "
                "everyone who can reach port %d; set a token before exposing the application",
                settings.port,
            )
            if settings.code_nodes_enabled and settings.code_nodes_without_token:
                logger.warning(
                    "OPENARTIFACT_CODE_NODES_WITHOUT_TOKEN is on and no API token is set: everyone who "
                    "can reach port %d can run code as the application's user",
                    settings.port,
                )
        for warning in settings.security_warnings():
            logger.warning(warning)
        if settings.code_scripts_enabled and settings.code_runtime == "unsandboxed":
            logger.warning(
                "OPENARTIFACT_CODE_RUNTIME is unsandboxed: Code nodes (Python without commands) do not run, they need the runner (ADR-118)"
            )
        if settings.code_nodes_enabled and settings.code_runtime == "unsandboxed":
            logger.warning(
                "OPENARTIFACT_CODE_RUNTIME is unsandboxed: Execute Command runs as a child of the application, with its "
                "rights over the database, the network and its processes (ADR-113); use it for development only"
            )

        # ── Database initialization ──────────────────────────
        try:
            engine = database.build_engine(settings)
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            logger.info("Database connected at %s", settings.data_dir / settings.database_filename)
        except ConfigurationError:
            raise
        except Exception as exc:
            logger.error("Database connection failed: %s", exc)
            raise ConfigurationError(f"Cannot connect to database: {exc}") from exc

        await app.state.security_log.prune()  # the events older than the retention (WP-06)
        try:
            # what is wrong or weak in the configuration: logged, written to the security events, shown in a window until acknowledged (card #295)
            await app.state.startup_findings.record(collect_startup_findings(settings))
        except OperationalError:
            logger.warning("Startup findings skipped: the database is not migrated yet")
        try:
            await app.state.engine.recover()  # no run survives a restart as "running"
            await assistant_session.recover()  # nor does a session of the assistant (card #268)
            await (
                app.state.engine.refresh_parallel_limit()
            )  # the user's limit of parallel executions (ADR-100)
            await app.state.engine.refresh_quota()  # the weighted quota and its weights (ADR-128)
        except OperationalError:
            logger.warning("Run recovery skipped: the database is not migrated yet")

        try:
            # the views a guard action reads the application's data through, made again so they follow the tables (ADR-068)
            await asyncio.to_thread(
                guard_views.install, settings.data_dir / settings.database_filename
            )
        except sqlite3.Error:
            logger.warning(
                "The views for guard actions could not be made: the database is not migrated yet"
            )

        # search_docs and read_doc read the handbook from the database (empty until the user updates it, ADR-124)
        handbook_store.bind(settings.data_dir / settings.database_filename)

        async def sweeper() -> None:
            while True:
                await asyncio.sleep(settings.card_sweep_interval_seconds)
                try:
                    await app.state.artifacts.sweep()
                except Exception:  # a failed pass must not end the loop
                    logger.exception("The card rules could not be applied")

        sweeping = (
            asyncio.create_task(sweeper()) if settings.card_sweep_interval_seconds > 0 else None
        )
        cleaning = asyncio.create_task(
            app.state.storage.loop()
        )  # runs a pass when the user's interval has passed
        # the queue of executions (ADR-129): what waited through the restart begins, and every 30 seconds it is looked at again
        queue_watch = asyncio.create_task(app.state.engine.watch_queue())
        async with app.state.mcp_app.router.lifespan_context(app.state.mcp_app):
            yield
        cleaning.cancel()
        queue_watch.cancel()
        if sweeping is not None:
            sweeping.cancel()
        # wait for what was cancelled: a loop that is still in a database call when the engine is disposed leaves its connection open
        await asyncio.gather(
            cleaning,
            queue_watch,
            *([sweeping] if sweeping is not None else []),
            return_exceptions=True,
        )

        # ── Shutdown ─────────────────────────────────────────
        handbook_store.bind(None)
        await assistant_session.shutdown(app)  # its transcript is stored while the database is open
        await app.state.engine.shutdown()
        app.state.event_bus.close()

        logger.info("Shutting down OpenArtifact %s", __version__)
        await database.dispose_engine()
        logger.info("Shutdown complete")

    if problems := settings.security_problems():
        raise ConfigurationError("; ".join(problems))

    app = FastAPI(
        title="OpenArtifact",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
    )
    app.state.event_bus = EventBus(max_subscribers=settings.max_sse_subscribers)
    #: The security events (WP-06): a row per event and a JSON line on the logger ``openartifact.security``.
    app.state.security_log = SecurityLog(database.new_session, settings.security_events_keep_days)
    app.state.startup_findings = StartupFindings(
        database.new_session, app.state.security_log, app.state.event_bus
    )
    app.state.handbook_lock = asyncio.Lock()  # one handbook sync at a time (card #283)
    app.state.secret_store = SecretStore(database.new_session, settings)
    app.state.credentials = CredentialService(
        database.new_session, app.state.secret_store, settings, app.state.event_bus
    )
    app.state.credentials.audit = app.state.security_log.record
    app.state.comments = CommentService(database.new_session, app.state.event_bus)
    app.state.navigation = (
        build_registry()
    )  # the sidebar and the rail of the artifact dialog (ADR-066)
    app.state.activity = ActivityService(database.new_session)
    app.state.observe = ObserveService(database.new_session, app.state.event_bus)
    #: What the agents of a running execution do, in memory: the ``agent.*`` facts of the guards (ADR-060 addendum).
    app.state.telemetry = Telemetry()

    def publish(event_type: str, data: dict[str, Any]) -> object:
        app.state.telemetry.record(event_type, data)  # what the guards read ...
        return app.state.event_bus.publish(event_type, data)  # ... and what the pages show

    app.state.engine = RunEngine(
        app.state.event_bus,
        database.new_session,
        max_runs=settings.max_concurrent_runs,
        limits=Limits.from_settings(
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
            artifacts=lambda: NodeArtifacts(
                app.state.artifacts, app.state.artifact_fields, settings.public_url
            ),
            # every run of code is a security event (WP-06); the run's actor is the engine
            audit=lambda action, outcome, target, detail: app.state.security_log.record(
                action, outcome, target, detail, who="engine"
            ),
            # the files a Workbench node keeps for the card (ADR-123)
            workbench=Workbench(database.new_session),
            # the rounds of an agent step, written while it works (card #430)
            turns=TurnStore(database.new_session),
        ),
        history_default_keep=settings.execution_history_default_keep,
        guards=GuardSettings(
            min_interval_seconds=settings.guard_min_interval_seconds,
            max_firings=settings.guard_max_firings,
            timeout_seconds=settings.guard_timeout_seconds,
            heartbeat_spacing_seconds=settings.heartbeat_min_spacing_seconds,
        ),
        telemetry=app.state.telemetry,
    )
    # the board tools of an assistant session (card #268): channel ``assistant``, no run; the domain code gets them from here
    app.state.assistant_board = lambda agent: BoardTools(
        app.state.artifacts,
        app.state.artifact_fields,
        app.state.comments,
        app.state.activity,
        channel="assistant",
        agent=agent,
    )
    # the small notices of the assistant window (card #290), e.g. GitHub's limit without a token
    app.state.assistant_notices = NoticeBoard(app.state.event_bus)
    #: The data storage pass, the shrink and the numbers the Data storage section shows (ADR-084).
    app.state.storage = Cleaner(
        database.new_session,
        app.state.engine.history,
        settings.data_dir / settings.database_filename,
        app.state.event_bus,
        findings=app.state.startup_findings,
    )
    app.state.guards = GuardService(
        database.new_session, app.state.event_bus, settings.guard_min_interval_seconds
    )
    app.state.artifacts = ArtifactService(
        database.new_session,
        app.state.event_bus,
        app.state.engine,
        findings=app.state.startup_findings,
    )
    app.state.artifact_fields = ArtifactFieldService(database.new_session, app.state.event_bus)
    app.state.agents = AgentService(database.new_session, app.state.event_bus)
    app.state.providers = ProviderService(
        database.new_session, app.state.event_bus, settings, app.state.secret_store
    )
    app.state.settings = settings
    app.state.runtimes = RuntimeManager(
        settings
    )  # the external coding-agent CLIs: status, install, rollback (ADR-116)
    app.state.oidc = Oidc(settings) if settings.oidc_enabled else None
    #: Browser sessions kept on the server (WP-05); an SSO session is checked against the list of who may sign in at every use.
    app.state.sessions = SessionService(
        database.new_session, settings, app.state.oidc.allowed if app.state.oidc else None
    )
    # Added innermost first: a request meets the headers, the host check, the body limit and the
    # cross-site guard before the access gate.
    app.add_middleware(
        AuditTrail
    )  # innermost: it knows who asks (the gate set it) and how the answer ended (WP-06)
    app.add_middleware(AccessGate, settings=settings)
    app.add_middleware(CrossSiteGuard)
    app.add_middleware(BodyLimit, limit=settings.max_request_bytes)
    app.add_middleware(HostCheck, allowed=settings.effective_host_list)
    app.add_middleware(SecurityHeaders, settings=settings)
    # The MCP server (Streamable HTTP, stateless) answers at /mcp; it is open only with the API token.
    # host="0.0.0.0" switches the SDK's own DNS-rebinding check off: the bearer token (TokenProtected)
    # and the HostCheck middleware above are the protection, and HostCheck also covers /mcp.
    app.state.mcp_app = build_mcp(
        app.state.artifacts,
        app.state.secret_store,
        app.state.artifact_fields,
        app.state.agents,
        app.state.providers,
        app.state.comments,
        app.state.activity,
        app.state.guards,
        app.state.engine,
        app.state.storage,
        app.state.observe,
    ).streamable_http_app(stateless_http=True, json_response=True, host="0.0.0.0")
    app.router.routes.append(Route("/mcp", endpoint=TokenProtected(app.state.mcp_app, settings)))

    # ── Exception handlers ─────────────────────────────────────────

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        # FastAPI's default echoes the rejected input, which cannot always be sent as JSON (Infinity)
        detail = [{k: v for k, v in e.items() if k not in ("input", "ctx")} for e in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": detail})

    @app.exception_handler(ArtifactError)
    async def _handle_refusal(request: Request, exc: ArtifactError) -> JSONResponse:
        # the same body HTTPException produces: the services refuse, routes do not translate
        body = (
            {"detail": exc.message} | ({"code": exc.code} if exc.code else {}) | (exc.extra or {})
        )
        return JSONResponse(status_code=exc.status, content=body)

    @app.exception_handler(OpenArtifactError)
    async def _handle_app_error(request: Request, exc: OpenArtifactError) -> JSONResponse:
        logger.warning("Application error: %s", exc)
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(ConfigurationError)
    async def _handle_config_error(request: Request, exc: ConfigurationError) -> JSONResponse:
        logger.error("Configuration error: %s", exc)
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    headers_policy = HeaderPolicy(settings)

    @app.exception_handler(Exception)
    async def _handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        # The server logs the traceback itself (the exception is raised on after this handler);
        # this line says which request it was, in the application's format.
        logger.error("Unexpected %s on %s %s", type(exc).__name__, request.method, request.url.path)
        message = f"Error: {exc}" if settings.debug else "Internal server error"
        # Starlette sends this answer from its outermost middleware, outside SecurityHeaders: the headers are set here (SA-08)
        headers = {
            k.decode(): v.decode()
            for k, v in headers_policy.headers(request.url.path, request.url.scheme)
        }
        return JSONResponse(status_code=500, content={"detail": message}, headers=headers)

    # ── Register routes ────────────────────────────────────────────
    app.include_router(public_api_router)
    app.include_router(api_router)
    app.include_router(tasks_router)
    app.include_router(lanes_router)
    app.include_router(build_states_router("/api/board/states", ["states"], gated=True))
    app.include_router(build_sort_router("/api/board/sort", ["sort"], gated=True))
    app.include_router(
        build_lane_header_router("/api/board/lane-header", ["lane header"], gated=True)
    )
    app.include_router(build_labels_router("/api/board/labels", ["labels"], gated=True))
    app.include_router(card_rules_router)
    app.include_router(artifact_fields_router)
    app.include_router(executions_router)
    app.include_router(node_types_router)
    app.include_router(build_observe_router("/api", ["pipelines"], "user", gated=True))
    app.include_router(pipelines_router)
    app.include_router(actions_router)
    app.include_router(runs_router)
    app.include_router(workbench_router)
    app.include_router(rules_router)
    app.include_router(forms_router)
    app.include_router(
        build_guards_router("/api", ["guards"], editor=True), dependencies=[], responses=GATED
    )
    app.include_router(secrets_router)
    app.include_router(credentials_router)
    app.include_router(sessions_router)
    app.include_router(security_events_router)
    app.include_router(startup_findings_router)
    app.include_router(v1_router)
    for router in agent_routers([Depends(require_api_token)]):
        app.include_router(router)
    app.include_router(build_settings_router("/api", ["settings"]))
    app.include_router(build_assistant_router("/api", ["settings"]))  # the browser only (ADR-125)
    app.include_router(build_handbook_router("/api", ["settings"]))  # the browser only (card #283)
    app.include_router(
        build_assistant_chat_router("/api", ["assistant"])
    )  # the browser only, refuses a Bearer (card #262)
    app.include_router(build_ui_layouts_router("/api", ["ui-layouts"]))
    app.include_router(
        build_settings_router("/api/v1", ["integration API"], [Depends(require_api_token)])
    )
    app.include_router(
        build_ui_layouts_router("/api/v1", ["integration API"], [Depends(require_api_token)])
    )
    app.include_router(events_router)
    app.include_router(web_router)

    # ── Static assets (CSS / JS of the web UI) ─────────────────────
    app.mount(
        "/static",
        RevalidatingStaticFiles(directory=str(Path(__file__).parent / "static")),
        name="static",
    )

    return app


def create_app(settings: Settings | None = None) -> FastAPI:
    """The application factory (``uvicorn --factory``): reads the settings, builds the app, logs.

    Logging is configured last: building the MCP server makes the MCP SDK set up the root logger,
    and the application's handler and level must be the ones that count.
    """
    if settings is None:
        settings = get_settings()
    app = _create_app(settings)
    configure_logging(settings.log_level, secrets=(settings.api_token, settings.secret_key))
    return app
