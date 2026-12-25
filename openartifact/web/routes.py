"""Web application routes (Jinja2 server-rendered): the pages and the sign-in."""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.api.deps import ServiceDep, SessionDep
from openartifact.api.hardening import CLEAR_MARKER
from openartifact.distribution import build_core
from openartifact.graph.localize import placeholders
from openartifact.graph.repository import GraphRepository
from openartifact.i18n import t
from openartifact.i18n.web import context_processor as language_context
from openartifact.i18n.web import install as install_i18n
from openartifact.i18n.web import language_for
from openartifact.models import GraphKind
from openartifact.oidc import CALLBACK_PATH, STATE_COOKIE, STATE_MAX_AGE, Identity, Oidc, SsoError
from openartifact.security import (
    COOKIE,
    SECURE_COOKIE,
    cookie_name,
    cookie_secure,
    is_operator,
    safe_next,
    token_matches,
)
from openartifact.tasks.lane_paint import lane_paints
from openartifact.tasks.strip_icon import strip_icons
from openartifact.ui.modules import manifest_json
from openartifact.ui.regions import agent_editor as agent_editor_regions
from openartifact.ui.regions import board as board_regions
from openartifact.ui.regions import credentials as credentials_regions
from openartifact.ui.regions import editor as editor_regions
from openartifact.ui.regions import executions as executions_regions
from openartifact.ui.regions import lists as lists_regions
from openartifact.ui.regions import providers as providers_regions
from openartifact.ui.regions import settings as settings_regions
from openartifact.version import __version__ as APP_VERSION  # noqa: N812
from openartifact.web import navigation
from openartifact.web.first_data import context_processor as first_data_context
from openartifact.web.first_data import first_data
from openartifact.web.shell_state import context_processor as shell_state_context
from openartifact.web.shell_state import load_shell_state
from openartifact.web.static import ModuleGraph, StaticUrls
from openartifact_core import template_functions
from openartifact_core.shell import REGIONS, SCRIPTS_SLOT, STAGES, STYLES_SLOT, region_slot

logger = logging.getLogger(__name__)

LOGIN_MAX_BYTES = 4096

router = APIRouter()
#: The dependency of the pages that carry the shell: they read its state with them (web/shell_state.py); the sign-in and the redirects do not.
PAGE = [Depends(load_shell_state)]


def _page_with(page: str) -> list[Any]:
    """The dependencies of a page that also carries first data (web/first_data.py): the shell state, then the blocks of ``page``."""
    return [*PAGE, Depends(first_data(page))]


def _auth_context(request: Request) -> dict[str, bool]:
    """Whether a sign-in is in force (then the header offers "Sign out"), and whether this request is the operator's: the server renders
    what depends on the role (the Runtimes tab) into the page, so nothing of it appears after the first paint."""
    settings = getattr(request.app.state, "settings", None)
    token = settings.api_token if settings else None
    return {"auth_enabled": bool(token), "is_operator": is_operator(token)}


def _navigation_context(request: Request) -> dict[str, Any]:
    """The navigation of this page from the registry of the application (``app.state.navigation``): the sidebar, the
    rail of the artifact dialog and the entry the path belongs to. No page names its own entry."""
    core = getattr(request.app.state, "core", None) or build_core()
    registry = getattr(request.app.state, "navigation", None) or navigation.build_registry(core)
    context = {"path": request.url.path}
    styles = core.contributions(STYLES_SLOT)
    # the parts of other distributions are drawn contained (a failure while drawn leaves the part empty)
    contained = getattr(request.app, "_contained_parts", None)
    # the URLs the slots name (/static/...) are linked under the build of the static files, like the ones of the templates
    static_url = getattr(request.app, "_static_urls", None) or StaticUrls("")
    return {
        "sidebar": registry.build_sidebar(context),
        "rail": registry.build_rail(context),
        "active_nav": registry.active_key(request.url.path),
        # what the distributions put into the regions of the shell (the core's slots ``shell.region.<name>``), in order
        "shell_regions": {
            region: [
                contained.part(c) if contained else c.value
                for c in core.contributions(region_slot(region))
            ]
            for region in REGIONS
        },
        # the global stylesheets by stage and the global module scripts (the slots shell.styles and shell.scripts), in order
        "shell_styles": {
            stage: [static_url(c.value.url) for c in styles if c.value.stage == stage]
            for stage in STAGES
        },
        "shell_scripts": [static_url(c.value.url) for c in core.contributions(SCRIPTS_SLOT)],
        # the parts of the page regions (ADR-131, add. 18): region(slot), render_region(slot) and region_styles(page_id)
        **template_functions(core, contained),
        # the manifest of the client modules of the page's regions, as JSON; empty when there is none (ADR-131, add. 20)
        "page_modules_json": manifest_json(core, url=static_url),
        # the URL of a static file under the build, for the templates (of this application, not the last one built)
        "static_url": static_url,
        # the hints for the head of a page: the modules it imports at once, as a flat set (web/static.py ModuleGraph)
        "module_preload": (
            getattr(request.app, "_module_graph", None) or ModuleGraph([], static_url)
        ).links,
    }


templates = Jinja2Templates(
    directory=str(Path(__file__).parent.parent / "templates"),
    context_processors=[
        _auth_context,
        language_context,
        _navigation_context,
        shell_state_context,
        first_data_context,
    ],
)
install_i18n(templates)
templates.env.globals["static_url"] = StaticUrls(
    ""
)  # replaced by the application with the build of its static files
templates.env.globals["module_preload"] = ModuleGraph([], StaticUrls("")).links  # likewise
templates.env.globals["strip_icons"] = strip_icons


@router.get(
    "/", response_class=HTMLResponse, include_in_schema=False, dependencies=_page_with("board")
)
async def index(request: Request, service: ServiceDep) -> HTMLResponse:
    """The board: its lanes with their collapsed state and what their headers show, all known here, so the page draws them once."""
    manifest = await service.board_manifest()
    paints = lane_paints(await service.lane_header(), await service.sort_rules())
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "page_title": "page.board",
            "app_version": APP_VERSION,
            "page_id": board_regions.PAGE,
            "lanes": manifest.lanes,
            "archive": manifest.archive,
            "lane_paints": paints,
        },
    )


_SECTIONS = {
    "pipeline": {
        "kind": GraphKind.PIPELINE.value,
        "path": "/pipelines",
        "label": "Pipeline",
        "key": "pipeline",
    },
    "action": {
        "kind": GraphKind.ACTION.value,
        "path": "/actions",
        "label": "Action",
        "key": "action",
    },
}


def _list_page(request: Request, section: str) -> HTMLResponse:
    info = _SECTIONS[section]
    return templates.TemplateResponse(
        request=request,
        name="graph_list.html",
        context={
            "page_title": f"page.{info['key']}s",
            "app_version": APP_VERSION,
            "page_id": lists_regions.PAGE,
            "section": info,
        },
    )


async def _editor_page(
    request: Request, session: AsyncSession, section: str, slug: str
) -> HTMLResponse:
    """The editor for the pipeline or action with this URL name.

    An unknown name still renders the page; the editor then says that it does not exist.
    """
    info = _SECTIONS[section]
    graph = await GraphRepository(session).find(GraphKind(info["kind"]), slug)
    return templates.TemplateResponse(
        request=request,
        name="graph_editor.html",
        context={
            "page_title": f"page.{info['key']}",
            "page_id": editor_regions.PAGE,
            "app_version": APP_VERSION,
            "graph_id": graph.id if graph else slug,
            "section": info,
            "menu_placeholders": placeholders(language_for(request)),
        },
    )


@router.get(
    "/pipelines",
    response_class=HTMLResponse,
    include_in_schema=False,
    dependencies=_page_with("pipelines"),
)
async def pipelines(request: Request) -> HTMLResponse:
    """The list of pipelines (definitions)."""
    return _list_page(request, "pipeline")


@router.get(
    "/pipelines/{ref}", response_class=HTMLResponse, include_in_schema=False, dependencies=PAGE
)
async def pipeline_editor(request: Request, ref: str, session: SessionDep) -> HTMLResponse:
    """The editor for one pipeline (the graph itself is loaded through the API)."""
    return await _editor_page(request, session, "pipeline", ref)


@router.get(
    "/actions",
    response_class=HTMLResponse,
    include_in_schema=False,
    dependencies=_page_with("actions"),
)
async def actions(request: Request) -> HTMLResponse:
    """The list of action definitions."""
    return _list_page(request, "action")


@router.get(
    "/actions/{ref}", response_class=HTMLResponse, include_in_schema=False, dependencies=PAGE
)
async def action_editor(request: Request, ref: str, session: SessionDep) -> HTMLResponse:
    """The editor for one action definition (same canvas as a stage)."""
    return await _editor_page(request, session, "action", ref)


@router.get(
    "/guards",
    response_class=HTMLResponse,
    include_in_schema=False,
    dependencies=_page_with("guards"),
)
async def guards(request: Request) -> HTMLResponse:
    """The guard library (ADR-060): definitions, edited in the guard editor and attached in the pipeline editor."""
    return _page(request, "guards.html", "page.guards", page_id=lists_regions.PAGE)


@router.get("/executions", response_class=HTMLResponse, include_in_schema=False, dependencies=PAGE)
async def executions(request: Request, page_size: int = 50) -> HTMLResponse:
    """The executions of all artifacts, newest first, with filters (the page loads them through the API).

    ``page_size`` (1 to 200, default 50) is how many rows one request fetches; the filters live in the
    query string and are read by the page.
    """
    return _page(
        request,
        "executions.html",
        "page.executions",
        page_id=executions_regions.PAGE,
        page_size=max(1, min(page_size, 200)),
    )


def _page(request: Request, name: str, title: str, **more: Any) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name=name,
        context={"page_title": title, "app_version": APP_VERSION, **more},
    )


@router.get("/agents", response_class=HTMLResponse, include_in_schema=False, dependencies=PAGE)
async def agents(request: Request) -> HTMLResponse:
    """The agents (the page loads and changes them through the API)."""
    return _page(request, "agents.html", "page.agents", page_id=lists_regions.PAGE)


@router.get(
    "/agents/{ref}", response_class=HTMLResponse, include_in_schema=False, dependencies=PAGE
)
async def agent_editor(request: Request, ref: str) -> HTMLResponse:
    """One agent: draft, publishing, versions, preview. An unknown id still renders; the page says so."""
    return _page(
        request,
        "agent_editor.html",
        "page.agent",
        page_id=agent_editor_regions.PAGE,
        agent_ref=ref,
    )


@router.get(
    "/settings/providers", response_class=HTMLResponse, include_in_schema=False, dependencies=PAGE
)
async def providers(request: Request) -> HTMLResponse:
    """The LLM providers and their models."""
    return _page(request, "providers.html", "page.providers", page_id=providers_regions.PAGE)


@router.get(
    "/settings/credentials", response_class=HTMLResponse, include_in_schema=False, dependencies=PAGE
)
async def credentials(request: Request) -> HTMLResponse:
    """The managed credentials: access tokens OpenArtifact makes and values for other systems."""
    return _page(request, "credentials.html", "page.credentials", page_id=credentials_regions.PAGE)


@router.get("/settings/run-limits", response_class=HTMLResponse, include_in_schema=False)
async def run_limits() -> RedirectResponse:
    """The old address of the run limits: they are the Execution tab of Settings > Personal now."""
    return RedirectResponse("/settings/personal#execution", status_code=303)


@router.get(
    "/settings/personal",
    response_class=HTMLResponse,
    include_in_schema=False,
    dependencies=_page_with("personal"),
)
async def personal(request: Request) -> HTMLResponse:
    """Personal display preferences."""
    return _page(request, "personal.html", "page.personal", page_id=settings_regions.PAGE)


@router.get(
    "/artifacts/{ref}/executions/{execution_id}",
    response_class=HTMLResponse,
    include_in_schema=False,
    dependencies=PAGE,
)
async def execution_flow(request: Request, ref: str, execution_id: str) -> HTMLResponse:
    """The read-only flow of one execution of an artifact (``ref``: its number or id).

    The page loads everything through the API; an execution that does not exist (any more) is
    reported by the page itself. It belongs to the execution area, so the sidebar marks Executions.
    """
    return templates.TemplateResponse(
        request=request,
        name="execution_flow.html",
        context={
            "page_title": "page.execution_flow",
            "page_id": executions_regions.FLOW_PAGE,
            "app_version": APP_VERSION,
            "task_ref": ref,
            "execution_id": execution_id,
        },
    )


@router.get(
    "/artifacts/{ref}/workbench/{file_id}",
    response_class=RedirectResponse,
    include_in_schema=False,
)
async def workbench_file(ref: str, file_id: str) -> RedirectResponse:
    """The address of one file of a card's Workbench (card #578, ADR-123): the board with the card (``ref``: its number or id) and its Workbench
    open on the file, through the board's own deep link (``/?artifact=12``, here with ``&workbench=<file id>``). The board checks both and says
    so in a notice when the card or the file is gone; this route answers nothing else, so it never shows a page of an error. Both values go
    into the query encoded, never into a path."""
    return RedirectResponse(
        f"/?{urlencode({'artifact': ref, 'workbench': file_id})}", status_code=303
    )


# ── sign-in (only when an API token is configured, see security.py) ─────────


def _signin_page(
    request: Request,
    target: str,
    error: str | None = None,
    status_code: int = 401,
    notice: str | None = None,
) -> HTMLResponse:
    settings = request.app.state.settings
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={
            "next": target,
            "error": error,
            "notice": notice,
            "sso_label": settings.oidc_button_label if settings.oidc_enabled else None,
        },
        status_code=status_code if error else 200,
    )


@router.get("/login", response_class=HTMLResponse, response_model=None, include_in_schema=False)
async def login_page(request: Request, next: str = "/", signed_out: str = "") -> Response:
    """The sign-in page; without a configured token there is nothing to sign in to."""
    if not request.app.state.settings.api_token:
        return RedirectResponse("/", status_code=303)
    notice = t("login.sso_still_active", language_for(request)) if signed_out == "sso" else None
    return _signin_page(request, safe_next(next), notice=notice)


async def _read_capped(request: Request, limit: int) -> bytes | None:
    """The request body, or ``None`` once it is larger than ``limit`` (the rest is not read)."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        return None
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            return None
    return body


@router.post("/login", response_model=None, include_in_schema=False)
async def login(request: Request) -> Response:
    """Check the token; on success set the session cookie and go on to where the user wanted to go."""
    settings = request.app.state.settings
    if not settings.api_token:
        return RedirectResponse("/", status_code=303)
    body = await _read_capped(request, LOGIN_MAX_BYTES)
    if body is None:
        return Response("The request is too large", status_code=413)
    form = parse_qs(body.decode(errors="replace"))
    target = safe_next((form.get("next") or ["/"])[0])
    if not token_matches(settings.api_token, (form.get("token") or [""])[0].strip().encode()):
        await _audit(request, "login.token", "refused", "a wrong token")
        await asyncio.sleep(0.5)  # a wrong token costs time
        return _signin_page(request, target, t("login.wrong_token", language_for(request)))
    response = await _session_response(request, target, "token")
    await _audit(request, "login.token", "ok", who="session")
    return response


# ── single sign-on (ADR-043; only when an OpenID Connect provider is configured) ─────────────


async def _audit(
    request: Request, action: str, outcome: str, reason: str = "", *, who: str | None = None
) -> None:
    """A security event of a sign-in or sign-out (WP-06), with the address the request came from (as uvicorn trusts it)."""
    log = getattr(request.app.state, "security_log", None)
    if log is not None:
        client = request.client.host if request.client else ""
        await log.record(
            action, outcome, "", {"client": client, "reason": reason}, who=who or "anonymous"
        )


async def _session_response(
    request: Request,
    target: str,
    kind: str,
    identity: Identity | None = None,
    id_token: str | None = None,
) -> RedirectResponse:
    """The redirect that ends a sign-in: a new server-side session (WP-05) and its secret as the cookie."""
    settings = request.app.state.settings
    sessions = request.app.state.sessions
    value, _ = await sessions.create(
        kind, identity, agent=request.headers.get("user-agent", ""), id_token_hint=id_token
    )
    response = RedirectResponse(target, status_code=303)
    secure = cookie_secure(settings, request.url.scheme)
    response.set_cookie(
        cookie_name(secure),
        value,
        # a session cookie ends with the browser; only the opt-in setting makes it outlive it (ADR-194, 5.5)
        max_age=sessions.max_age_seconds if settings.session_cookie_persistent else None,
        httponly=True,
        samesite="strict",
        secure=secure,
        path="/",
    )
    return response


def _oidc(request: Request) -> Oidc:
    found: Oidc | None = getattr(request.app.state, "oidc", None)
    if found is None:
        raise HTTPException(404, "Single sign-on is not configured")
    return found


@router.get("/login/sso", response_model=None, include_in_schema=False)
async def sso_start(request: Request, next: str = "/") -> Response:
    """Send the browser to the provider; the signed state of this sign-in stays in a short-lived cookie."""
    oidc = _oidc(request)
    settings = request.app.state.settings
    target = safe_next(next)
    base = settings.public_url.rstrip("/") or f"{request.url.scheme}://{request.url.netloc}"
    try:
        begun = await oidc.begin(f"{base}{CALLBACK_PATH}", target)
    except SsoError as error:
        return _signin_page(request, target, error.message, error.status)
    response = RedirectResponse(begun.url, status_code=303)
    response.set_cookie(
        STATE_COOKIE,
        begun.state_cookie,
        max_age=STATE_MAX_AGE,
        httponly=True,
        samesite="lax",  # the provider sends the browser back from another site
        secure=cookie_secure(settings, request.url.scheme),
        path="/",
    )
    return response


@router.get(CALLBACK_PATH, response_model=None, include_in_schema=False)
async def sso_callback(request: Request) -> Response:
    """Where the provider sends the browser back: check everything, then sign in or refuse."""
    oidc = _oidc(request)
    query = request.query_params
    failed = query.get("error")
    cookie = request.cookies.get(STATE_COOKIE)

    def refuse(status: int, message: str) -> Response:
        response = _signin_page(request, "/", message, status)
        response.delete_cookie(STATE_COOKIE, path="/")
        return response

    if failed:  # the provider's own words are never shown: only its error code, when it is plain
        code = failed if re.fullmatch(r"[a-z_]{1,40}", failed) else "error"
        await _audit(request, "login.sso", "refused", f"the provider refused: {code}")
        return refuse(401, t("login.provider_refused", language_for(request), code=code))
    try:
        who, target, id_token = await oidc.finish(cookie, query.get("state"), query.get("code"))
    except SsoError as error:
        await _audit(request, "login.sso", "failed", error.message)
        return refuse(error.status, error.message)
    if not oidc.allowed(who):
        logger.warning("SSO: %s is not on the list of who may sign in", who.subject)
        await _audit(request, "login.sso", "refused", "not on the list", who=f"sso:{who.subject}")
        return refuse(403, "This account is not allowed to sign in here.")
    await _audit(request, "login.sso", "ok", who=f"session:{who.subject}")
    response = await _session_response(request, safe_next(target), "sso", who, id_token)
    response.delete_cookie(STATE_COOKIE, path="/")
    return response


async def _provider_logout(request: Request, oidc: Oidc | None, id_token: str | None) -> str | None:
    """Where the provider's own session ends, for a sign-out of an SSO session: the address comes from the discovery document or
    from ``sso_logout_url``, never from the request. ``None``: the sign-out stays local."""
    settings = request.app.state.settings
    if oidc is None:
        return None
    base = settings.public_url.rstrip("/") or f"{request.url.scheme}://{request.url.netloc}"
    endpoint = await oidc.end_session_endpoint()
    if endpoint:
        return oidc.logout_url(endpoint, id_token, f"{base}/login", settings.oidc_client_id)
    fallback = settings.sso_logout_url
    if urlsplit(fallback).scheme in ("http", "https") and urlsplit(fallback).netloc:
        return fallback
    return None


@router.post("/logout", response_model=None, include_in_schema=False)
async def logout(request: Request) -> Response:
    """Sign out: the session ends on the server (a copy of the cookie stops working), then the browser forgets it.

    A session that came through single sign-on also ends at the provider (ADR-194, 5.5)."""
    sessions = getattr(request.app.state, "sessions", None)
    sso_token: str | None = None
    was_sso = False
    if sessions is not None:
        for name in (COOKIE, SECURE_COOKIE):
            value = request.cookies.get(name)
            kind = await sessions.kind_of(value)
            ended, hint = await sessions.end_value(value)
            if ended is not None:
                await _audit(request, "logout", "ok", who="session")
                if kind == "sso":
                    was_sso = True
                    sso_token = hint or sso_token
    away = None
    if was_sso:
        away = await _provider_logout(request, getattr(request.app.state, "oidc", None), sso_token)
    response = RedirectResponse(
        away or ("/login?signed_out=sso" if was_sso else "/login"), status_code=303
    )
    response.delete_cookie(COOKIE)
    response.delete_cookie(SECURE_COOKIE, secure=True)
    # only this route asks the browser to purge its cache; a refusal by a guard never reaches here (ADR-194)
    response.headers[CLEAR_MARKER.decode()] = "1"
    if away:
        response.headers["Cache-Control"] = "no-store"
    return response
