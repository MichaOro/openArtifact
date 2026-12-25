"""The application factory: settings in, a FastAPI app out (middleware, services, routes, lifespan)."""

from __future__ import annotations

import logging
import sys
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from openartifact import process_lock
from openartifact.agents import tool_slot
from openartifact.api.hardening import HostCheck, SecurityHeaders
from openartifact.config import Settings, get_settings
from openartifact.distribution import NAME as DIST_NAME
from openartifact.distribution import build_core, forms_of, read_layout_file_of
from openartifact.event_catalogue import catalogue_of
from openartifact.exceptions import ConfigurationError
from openartifact.graph import kind_slots
from openartifact.handbook.documents import documents_of as handbook_documents_of
from openartifact.lifecycle import PartFailures, record_start_failures
from openartifact.logging_config import configure_logging
from openartifact.relay.app import OnRefused
from openartifact.relay.server import relay_listening
from openartifact.relay.tokens import RelayRecord
from openartifact.version import __version__
from openartifact.web.assets import install_assets, static_files
from openartifact.web.catalogue_assets import generate_catalogues
from openartifact.web.fragment_assets import generate_fragments
from openartifact.web.generated import GeneratedFiles
from openartifact.web.icon_assets import generate_icon_sprite
from openartifact.web.i18n_assets import generate_dictionaries
from openartifact.web.navigation import build_registry
from openartifact.web.routes import templates as web_templates
from openartifact.web.static import ModuleGraph, StaticUrls, fingerprint
from openartifact.web.static_fast import (
    FingerprintedStatic,
    StaticFirst,
    StaticFirstApp,
    StaticIndex,
)
from openartifact_core import (
    FailClosedError,
    build_services,
    check_regions,
    commands_of,
    include_routers,
    include_routes,
    install_error_handlers,
    install_mcp,
    install_middleware,
    read_env_settings,
)
from openartifact_core import lifecycle as core_lifecycle
from openartifact_core.contract import CORE_OWNER
from openartifact_core.shell import ContainedParts, check_shell

logger = logging.getLogger(__name__)


def _relay_refusal(app: FastAPI) -> OnRefused:
    """What the relay tells the security log when it refuses a run's request (ADR-184, section 5.3): the reason, never a token."""

    async def refused(record: RelayRecord, reason: str) -> None:
        await app.state.security_log.record(
            "relay.refused",
            "refused",
            f"{record.execution_id[:8]}/{record.node_id[:8]}",
            {"reason": reason, "provider": record.provider_name, "interface": record.interface},
            who="relay",
        )

    return refused


class StartRefusedError(ConfigurationError):
    """The host's own build, or the core's, failed in a fail-closed slot: the application does not start (ADR-131, add. 10).

    The two outcomes of a failure while the application is built: a :class:`FailClosedError` that names a *foreign* distribution
    refuses that distribution as a whole (the application is built again without it, a startup finding says so); one that names the
    host or the core becomes this error, and :func:`create_app` stops with one sentence and the exit code 2."""


def _create_app(settings: Settings) -> FastAPI:
    """Create and configure the FastAPI application (middleware, services, handlers, routes).

    Fail closed, and visible (ADR-131, add. 10 and 15): a contribution of any slot that a *foreign* distribution makes and that cannot
    be built or used (each check below raises a :class:`FailClosedError` naming it) refuses that whole distribution (and the ones that need it): the application is built again without it, so
    nothing of it is half there, and the refusal is a startup finding. The same failure in the host's own contribution or the core's
    is :class:`StartRefusedError`: no application."""
    if problems := settings.security_problems():
        raise ConfigurationError("; ".join(problems))
    refuse: dict[str, str] = {}
    while True:
        try:
            return _assemble(settings, refuse)
        except FailClosedError as failure:
            if failure.distribution in (DIST_NAME, CORE_OWNER) or failure.distribution in refuse:
                raise StartRefusedError(
                    f"{failure.summary} (made by {failure.distribution}, which is the host or the core: it is never left out)"
                ) from failure
            logger.error(
                "%s: it is refused as a whole, the application starts without it",
                failure.reason,
                exc_info=True,
            )
            refuse[failure.distribution] = (
                f"{failure.summary}; it is refused as a whole (fail closed), nothing of it is active"
            )


def _assemble(settings: Settings, refuse: dict[str, str]) -> FastAPI:
    """One build of the application, without the distributions in ``refuse``."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        """Application lifespan: the data directory's lock around startup, serving and shutdown.

        The lock comes first, so a second process on the same data directory is refused before it
        recovers runs (ADR-094); it is released however the rest ends. The relay of model calls
        (ADR-184) listens only when ``OPENARTIFACT_RELAY_SOCKET`` is set, from after the steps of the
        core have started to before they stop.
        """
        with process_lock.hold(settings.data_dir):
            # a foreign step or task that fails to start is contained by the core (ADR-131, add. 15); the host records what failed
            async with core_lifecycle.run(app, app.state.core, host=DIST_NAME) as failures:
                if failures:
                    await record_start_failures(app, failures)
                async with relay_listening(settings, on_refused=_relay_refusal(app)):
                    yield

    app = StaticFirstApp(
        title="OpenArtifact",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs" if settings.docs_enabled else None,
        redoc_url=None,
    )
    # the host's own: what the builders of the services read first (the settings; the registry follows)
    app.state.settings = settings
    #: The core: the slots the distributions fill (ADR-131). Distributions come from the entry-point group and are loaded here, once.
    layout_file = read_layout_file_of(settings.layout)
    app.state.core = build_core(
        discovery=True, layout=layout_file.order, hide=layout_file.hide, refuse=refuse
    )
    #: The environment settings of the distributions, each model read once; the host's is the one the application got.
    #: A model of another distribution that breaks the rules or cannot be read refuses that distribution (a SettingsError names it).
    app.state.env_settings = read_env_settings(
        app.state.core, {DIST_NAME: settings}, host=DIST_NAME
    )
    # translations and templates of the distributions are installed now; their static directories are mounted below
    asset_dirs = install_assets(app.state.core, web_templates)
    # the build of the static files, read once: every URL a page names is /static/<build>/..., cached for ever (web/static.py)
    # the files made at start (the dictionaries, ADR-190) enter the build: a release that changes only a translation changes the URLs
    # the kinds of nodes other distributions add replace those of the application built before (ADR-131, add. 6)
    kind_slots.activate(kind_slots.kinds_of(app.state.core))
    generated = GeneratedFiles()
    generate_dictionaries(generated)
    # the icons: one sprite of every shape, so a page draws <use> instead of carrying the shapes
    generate_icon_sprite(generated, web_templates.env)
    # the catalogue of the kinds (what is the same for everyone, per language) is made from the kinds activated above (ADR-188)
    setattr(app, "_node_catalogue", generate_catalogues(generated))  # noqa: B010
    # what the build cannot see: a part of another distribution whose template fails only while a page is drawn is drawn empty and is a
    # finding, once; the parts of distribution 0 are included as they are
    # private attributes of the application: app.state is the list of the services (a golden), these are no services
    part_failures = PartFailures(app)
    setattr(app, "_part_failures", part_failures)  # noqa: B010
    setattr(  # noqa: B010
        app,
        "_contained_parts",
        ContainedParts(web_templates.env, (DIST_NAME, CORE_OWNER), part_failures),
    )
    # the inert markup of the pages (the templates the script clones), made once per language like the dictionary (web/fragment_assets.py)
    generate_fragments(
        generated,
        web_templates.env,
        template_functions(app.state.core, getattr(app, "_contained_parts")),  # noqa: B009
    )
    static_urls = StaticUrls(generated.build(fingerprint(asset_dirs, fallback=__version__)))
    web_templates.env.globals["static_url"] = static_urls
    setattr(app, "_static_urls", static_urls)  # noqa: B010
    # the hints that let the browser fetch the modules of a page as one flat set (the files can change while the server runs in development)
    module_graph = ModuleGraph(asset_dirs, static_urls, cache=not settings.debug)
    web_templates.env.globals["module_preload"] = module_graph.links
    setattr(app, "_module_graph", module_graph)  # noqa: B010
    # every part of a page region is a PageComponent whose template exists; a foreign one that is not is refused as a whole (add. 18)
    check_regions(app.state.core, web_templates.env)
    # the same for the shell's regions, stylesheets and scripts: a part that cannot be drawn is refused here, no page fails for it
    check_shell(app.state.core, web_templates.env)
    # the event types of other distributions are named after them (add. 22); a declaration that is not is refused as a whole
    catalogue_of(app.state.core)
    # the commands of the command line are read by the command line, not here; a value that is no command is refused here too (add. 22)
    commands_of(app.state.core)
    app.state.forms = forms_of(
        app.state.core
    )  # the shipped forms and those other distributions add (ADR-131, add. 3)
    # the pages other distributions add to the handbook; written by its next update (add. 23)
    app.state.handbook_documents = handbook_documents_of(app.state.core)
    app.state.navigation = build_registry(
        app.state.core
    )  # the sidebar and the rail of the artifact dialog (ADR-066)
    # a step or task that is none is found now, not when the lifespan runs (fail closed, add. 15)
    core_lifecycle.check(app.state.core)
    # the tools other distributions add for the assistant, the agents and the MCP server (ADR-131, add. 16); a refusal is the
    # distribution's as a whole, like a service that cannot be built
    tool_slot.activate(tool_slot.tools_of(app.state.core))
    # the services (ADR-131, add. 12): one slot, built once in its order, each may read the earlier ones
    build_services(app, app.state.core)
    # the middleware, the handlers of errors and the /mcp route are slots of the core (ADR-131, add. 8): the order a request meets
    # the middleware is the order of the slot, the headers outermost and the audit trail innermost
    install_middleware(app, app.state.core)
    install_error_handlers(app, app.state.core)

    # ── Register routes ────────────────────────────────────────────
    # the routers of the distributions, in the order of the slot (ADR-131, add. 4); a factory that fails is refused, not fatal
    # /mcp (ADR-131, add. 28): the core serves the MCP server only behind a gate a distribution provides, none: not mounted
    install_mcp(app, app.state.core, app.state.mcp_app)
    include_routes(app, app.state.core)  # the routes of the slot: before every router
    include_routers(app, app.state.core)

    # ── Static assets (CSS / JS of the web UI) ─────────────────────
    static = static_files(
        asset_dirs, build=static_urls.build, immutable=not settings.debug, generated=generated
    )  # the static directories of the distributions under one prefix
    if static is not None:
        app.mount("/static", static, name="static")
        # the files of the current build answered before the middleware stack, behind the guards a static file still needs (ADR-188).
        # In development the files change after the build was read: the mount serves them from disk, and the index holds only the
        # generated files, which exist nowhere else.
        guarded = SecurityHeaders(
            HostCheck(FingerprintedStatic(), settings.effective_host_list), settings
        )
        indexed = [] if settings.debug else asset_dirs
        app.static_first = StaticFirst(StaticIndex(indexed, static_urls.build, generated), guarded)

    return app


def create_app(settings: Settings | None = None) -> FastAPI:
    """The application factory (``uvicorn --factory``): reads the settings, builds the app, logs.

    Logging is configured last: building the MCP server makes the MCP SDK set up the root logger,
    and the application's handler and level must be the ones that count.
    """
    if settings is None:
        settings = get_settings()
    try:
        app = _create_app(settings)
    except StartRefusedError as error:
        # like a data directory that cannot be written (start_check.py): one sentence and the exit code 2, no traceback
        logger.critical("OpenArtifact cannot start: %s", error)
        sys.stderr.write(f"OpenArtifact cannot start: {error}\n")
        sys.exit(2)
    configure_logging(settings.log_level, secrets=(settings.api_token, settings.secret_key))
    return app
