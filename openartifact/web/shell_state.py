"""What the shell shows on every page and used to ask for after the first paint: the emergency stop, what was missed on watched cards and the
unseen findings of the start. The server reads them with the page and writes them into the first HTML (``components/shell_state.html``), so
the three requests leave the load and nothing moves when they would have arrived.

Each part is the answer of its own route, made by the same code (``tasks.service.stop_switch_state``, ``api.notifications.missed_for``,
``StartupFindingRead``), so the page and the route cannot say different things. A part that does not apply to the request (no acting person, not
the operator) or cannot be read is left out, and the page then asks for it as it always did. The pages are ``no-store`` (ADR-194), so
what a person's page carries is never shared or kept."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import Request

from openartifact import identity
from openartifact.api.deps import get_artifacts
from openartifact.api.notifications import missed_for
from openartifact.api.startup_findings import StartupFindingRead
from openartifact.security import is_operator

logger = logging.getLogger(__name__)


async def _stop(request: Request) -> dict[str, Any]:
    """The switch, and with it (``stop_mark``, one read) the text the event stream compares to tell a page what changed since."""
    state = await get_artifacts(request).stop_switch_state()
    request.state.stop_mark = state.mark()
    return state.model_dump(mode="json")


async def _missed(request: Request) -> dict[str, Any] | None:
    person = identity.current()
    if person is None:
        return None
    return (await missed_for(request.app.state.card_watch, person.id)).model_dump(mode="json")


async def _findings(request: Request) -> list[dict[str, Any]] | None:
    if not is_operator(request.app.state.settings.api_token):
        return None  # the route is the operator's
    rows = await request.app.state.startup_findings.read("false")
    return [StartupFindingRead.of(row).model_dump(mode="json") for row in rows]


async def load_shell_state(request: Request) -> None:
    """Dependency of the pages that carry the shell: put the state into ``request.state.shell_state`` for the templates."""
    state: dict[str, Any] = {}
    for key, read in (("stop", _stop), ("missed", _missed), ("findings", _findings)):
        try:
            found = await read(request)
        except Exception:
            logger.warning(
                "shell state: %s could not be read; the page asks for it", key, exc_info=True
            )
            continue
        if found is not None:
            state[key] = found
            if key == "stop":
                state["stop_mark"] = request.state.stop_mark
    request.state.shell_state = state


def context_processor(request: Request) -> dict[str, Any]:
    """The state for the template (``shell_state``); empty on a page that did not load it."""
    return {"shell_state": getattr(request.state, "shell_state", None) or {}}
