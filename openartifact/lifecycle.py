"""The lifecycle of distribution 0: what the application does at start and stop, as named steps of the core's slot ``lifecycle.steps``.

ADR-131, addendum 6. The steps are the former ``serve`` of ``app.py`` cut at its natural seams, numbered 100, 200, ... in the order
the body ran them; they stop in the reverse order, which is the order the body stopped in. The order of the calls is pinned by
``tests/test_lifecycle_golden.py``. The steps call the modules they use through the module (``database.build_engine``), so a test
can replace the call.

====== ===================== =================================================== =================================
order  step                  start                                               stop
====== ===================== =================================================== =================================
100    ``warnings``          the log lines and the warnings about the settings
200    ``database``          builds the engine, ``SELECT 1``                     log, disposes the engine, log
300    ``security``          prunes the security events, startup findings
400    ``recover``           recovery of runs and sessions, limit, quota         assistant, engine, event bus
500    ``guard_views``       installs the views of the guard actions
600    ``handbook``          binds the handbook                                  unbinds it
700    ``tasks``             starts the background tasks of the slot            cancels them and waits for them
800    ``mcp``               enters the lifespan of the MCP server               leaves it (first of all)
====== ===================== =================================================== =================================
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sqlite3
from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager

from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from openartifact import database
from openartifact.agents import github_copy
from openartifact.assistant import session as assistant_session
from openartifact.config import DEFAULT_SECRET_KEY, Settings
from openartifact.engine import guard_views
from openartifact.engine import limits as size_limits
from openartifact.exceptions import ConfigurationError
from openartifact.handbook import store as handbook_store
from openartifact.startup_findings import Finding, distribution_start_failed, part_draw_failed
from openartifact.startup_findings import collect as collect_startup_findings
from openartifact.version import __version__
from openartifact_core import DistributionContext, Step
from openartifact_core.lifecycle import LIFECYCLE_SLOT, start_background, stop_background

logger = logging.getLogger(__name__)


async def start_warnings(app: FastAPI) -> None:
    """What the application says about itself and its settings, before it touches anything."""
    settings: Settings = app.state.settings
    logger.info(
        "Starting OpenArtifact %s on %s:%d",
        __version__,
        settings.host,
        settings.port,
    )
    logger.info("Environment: %s", "production" if settings.is_production else "development")
    logger.info("Logging level: %s", settings.log_level)
    logger.info("Registry: %s", app.state.core.summary())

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
        if settings.allow_open_network and not settings.listens_on_loopback:
            logger.warning(
                "OPENARTIFACT_ALLOW_OPEN_NETWORK is on and no API token is set: the application listens on %s and everyone "
                "who can reach port %d can use it",
                settings.host,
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


async def start_database(app: FastAPI) -> None:
    settings: Settings = app.state.settings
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


async def stop_database(app: FastAPI) -> None:
    logger.info("Shutting down OpenArtifact %s", __version__)
    await database.dispose_engine()
    logger.info("Shutdown complete")


async def start_security(app: FastAPI) -> None:
    settings: Settings = app.state.settings
    await app.state.security_log.prune()  # the events older than the retention (WP-06)
    try:
        # what is wrong or weak in the configuration: logged, written to the security events, shown in a window until acknowledged (card #295)
        await app.state.startup_findings.record(
            collect_startup_findings(settings, registry=app.state.core)
        )
    except OperationalError:
        logger.warning("Startup findings skipped: the database is not migrated yet")


async def record_start_failures(app: FastAPI, failures: Mapping[str, str]) -> None:
    """Record the distributions whose step or task failed to start (ADR-131, add. 15) as startup findings. The whole set of this start
    is recorded again (the security step ran before the step that failed), so the findings of the others stay."""
    versions = {d.name: d.version for d in app.state.core.loaded}
    late = [distribution_start_failed(n, versions.get(n, ""), why) for n, why in failures.items()]
    try:
        await app.state.startup_findings.record(
            collect_startup_findings(app.state.settings, registry=app.state.core, late=late)
        )
    except OperationalError:
        logger.warning("Startup findings skipped: the database is not migrated yet")


class PartFailures:
    """Records a part of another distribution that failed while a page was drawn as a finding (``part_draw_failed``); the core's
    :class:`~openartifact_core.shell.ContainedParts` calls it once per part. A page is drawn inside the event loop, which stores the finding
    in a task of its own; :meth:`settle` waits for the ones under way."""

    def __init__(self, app: FastAPI) -> None:
        self._app = app
        self._pending: set[asyncio.Task[None]] = set()

    def __call__(self, distribution: str, slot: str, key: str, kind: str) -> None:
        versions = {d.name: d.version for d in self._app.state.core.loaded}
        finding = part_draw_failed(distribution, versions.get(distribution, ""), slot, key, kind)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # drawn outside the event loop: the log has it
            logger.warning("%s", finding.message)
            return
        task = loop.create_task(self._raise(finding))
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    async def _raise(self, finding: Finding) -> None:
        try:
            await self._app.state.startup_findings.raise_one(finding)
        except OperationalError:
            logger.warning(
                "Finding not stored, the database is not migrated yet: %s", finding.message
            )

    async def settle(self) -> None:
        """Wait until the findings raised so far are stored."""
        while self._pending:
            await asyncio.gather(*self._pending)


async def start_recover(app: FastAPI) -> None:
    source = getattr(app.state, "size_limits", None)
    if isinstance(source, size_limits.LimitsSource):
        # the background of the application (its tasks start from the lifespan, after this step) reads the sizes stored now (ADR-178)
        app.state.size_limits_token = size_limits.enter(source)
    # the copies of repositories a GitHub MCP node made for a run that a crash cut short (ADR-166): no run holds one now
    await asyncio.to_thread(github_copy.sweep, app.state.settings.data_dir / github_copy.FOLDER)
    try:
        if isinstance(source, size_limits.LimitsSource):
            async with database.new_session() as session:
                await source.refresh(session)
        await app.state.engine.recover()  # no run survives a restart as "running"
        await assistant_session.recover()  # nor does a session of the assistant (card #268)
        await (
            app.state.engine.refresh_parallel_limit()
        )  # the user's limit of parallel executions (ADR-100)
        await app.state.engine.refresh_quota()  # the weighted quota and its weights (ADR-128)
    except OperationalError:
        logger.warning("Run recovery skipped: the database is not migrated yet")


async def stop_recover(app: FastAPI) -> None:
    await assistant_session.shutdown(app)  # its transcript is stored while the database is open
    await app.state.engine.shutdown()
    app.state.event_bus.close()
    token = getattr(app.state, "size_limits_token", None)
    if token is not None:
        app.state.size_limits_token = None
        # stopped in another context than it was started in (or undone already): nothing of it is left here
        with contextlib.suppress(ValueError, RuntimeError):
            size_limits.leave(token)


async def start_guard_views(app: FastAPI) -> None:
    settings: Settings = app.state.settings
    try:
        # the views a guard action reads the application's data through, made again so they follow the tables (ADR-068)
        await asyncio.to_thread(guard_views.install, settings.data_dir / settings.database_filename)
    except sqlite3.Error:
        logger.warning(
            "The views for guard actions could not be made: the database is not migrated yet"
        )


async def start_handbook(app: FastAPI) -> None:
    settings: Settings = app.state.settings
    # search_docs and read_doc read the handbook from the database (empty until the user updates it, ADR-124)
    handbook_store.bind(settings.data_dir / settings.database_filename)


async def stop_handbook(app: FastAPI) -> None:
    handbook_store.bind(None)


async def start_mcp(app: FastAPI) -> None:
    """Enter the lifespan of the MCP server; it is the last to start and the first to stop."""
    context: AbstractAsyncContextManager[None] = app.state.mcp_app.router.lifespan_context(
        app.state.mcp_app
    )
    setattr(app.state, _MCP, context)
    await context.__aenter__()


async def stop_mcp(app: FastAPI) -> None:
    await getattr(app.state, _MCP).__aexit__(None, None, None)


_MCP = "lifecycle_mcp"
#: ``(name, start, stop)`` in start order, 100 apart.
STEPS = [
    ("warnings", start_warnings, None),
    ("database", start_database, stop_database),
    ("security", start_security, None),
    ("recover", start_recover, stop_recover),
    ("guard_views", start_guard_views, None),
    ("handbook", start_handbook, stop_handbook),
    ("tasks", start_background, stop_background),
    ("mcp", start_mcp, stop_mcp),
]


def contribute_lifecycle(ctx: DistributionContext) -> None:
    """Contribute the steps, 100 apart: a step of another distribution fits between two with a number like 250."""
    for position, (name, start, stop) in enumerate(STEPS, start=1):
        ctx.contribute(LIFECYCLE_SLOT, name, Step(name, start, stop), order=position * 100)
