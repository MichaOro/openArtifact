"""What a page costs on the wire (ADR-188, ADR-189): the bytes a client that accepts gzip receives, measured in process.

Three things are measured per main page: its HTML
(``no-store``, so it travels on every load), the JSON answers it reads when it opens (also every load) and its static closure (the
modules of its import graph and the files its HTML names: immutable, so they travel on a cold load only). The sizes are counted, never
timed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from fastapi.testclient import TestClient

from openartifact.web.static import ModuleGraph
from tests.perf_budget_support import BOARD, EDITOR, LISTS, MODULE_SCRIPT, PAGES, SETTINGS

GZIP = {"accept-encoding": "gzip"}
IDENTITY = {"accept-encoding": "identity"}

#: Read by a page on open but not counted by the ``sql`` section: the first page of the global execution list, as the page asks for it
#: with no filter set (``listAllExecutions`` of ``executions/page.js``, ``limit`` is its page size of 50); what the guards page loads
#: (``load`` of ``guards/library-page.js``: the library, the guard schema, the guard actions and the lanes); what every page's shell reads
#: (``notifications.js`` asks for the notifications missed while no page was open; only at a reconnect now, the first HTML carries them).
WIRE_ONLY = {
    "executions": "/api/executions?limit=50",
    "guards": "/api/guards",
    "guard-schema": "/api/rules/schemas/guard",
    "guard-actions": "/api/actions?purpose=guard",
    "notifications-missed": "/api/notifications/missed",
}
ENDPOINTS = {**BOARD, **EDITOR, **SETTINGS, **LISTS, **WIRE_ONLY}
#: What the shell (``main.js``) reads on every page when it opens: nothing. The state of STOP, the notifications missed and the unseen findings of
#: the start are written into the first HTML (``web/shell_state.py``), so they are in the ``html`` sizes and not asked for; ``stop-state.js``,
#: ``notifications.js`` and ``findings-section.js`` ask again only at a reconnect. The personal settings are not here: they are read when the first
#: notification arrives, so a page that gets none never asks (the personal settings page reads them itself).
SHELL_JSON: tuple[str, ...] = ()
_OPENING: dict[str, tuple[str, ...]] = {
    "board": (*BOARD, "runs"),
    "pipelines": ("pipelines",),
    "pipeline-editor": ("pipeline", "node-types"),
    "actions": ("actions",),
    "action-editor": ("action-contract", "node-types"),
    "guards": ("guards", "guard-schema", "guard-actions", "lanes"),
    "executions": ("executions",),
    "agents": ("agents",),
    "agent-editor": ("node-types",),
    "providers": ("providers",),
    "credentials": ("credentials",),
    "personal": (
        "settings-personal",
        "settings-assistant",
        "settings-run-limits",
        "settings-storage",
    ),
}
#: The JSON answers each page reads when it opens: the endpoints by the name of their key (the ``sql`` section's, and ``WIRE_ONLY``).
PAGE_JSON: dict[str, tuple[str, ...]] = {
    page: tuple(dict.fromkeys((*keys, *SHELL_JSON))) for page, keys in _OPENING.items()
}
_VERSIONED = r'(?:src|href)="(/static/v[0-9a-f]{12}/[^"]+)"'


def wire_of(client: TestClient, path: str) -> int:
    """The size on the wire of one GET of ``path`` for a client that accepts gzip (the answer must be 200)."""
    response = client.get(path, headers=GZIP)
    assert response.status_code == 200, f"{path}: {response.status_code}"
    return int(response.headers["content-length"])


def static_urls(client: TestClient, html: str) -> list[str]:
    """The files of a page's first load: the modules its entries import (the graph of ``ModuleGraph``) and every other file its HTML
    names (style sheets, scripts, icons), each once."""
    graph: ModuleGraph = client.app._module_graph  # type: ignore[attr-defined]
    named = re.findall(_VERSIONED, html)
    return list(dict.fromkeys([*graph(*MODULE_SCRIPT.findall(html)), *named]))


@dataclass(frozen=True)
class WireReport:
    """The sizes of every main page: its ``html``, the ``json`` answers of the endpoints the pages read and the ``static`` closure of each
    page (key to bytes)."""

    html: dict[str, int]
    json: dict[str, int]
    static: dict[str, int]

    def gzip_sizes(self) -> dict[str, int]:
        """The values the ceilings of the section ``wire`` are for, keyed ``html.<page>``, ``json.<endpoint>`` and ``static.<page>``."""
        return {
            f"{kind}.{key}": size
            for kind, sizes in (("html", self.html), ("json", self.json), ("static", self.static))
            for key, size in sizes.items()
        }


def measure(client: TestClient, ids: dict[str, str]) -> WireReport:
    """Every main page, the JSON answers they read and their static closures, measured on ``client``; ``ids`` fill ``{pipeline}``,
    ``{action}`` and ``{agent}`` of the paths."""
    paths = {key: path.format(**ids) for key, path in PAGES.items()}
    html = {key: client.get(path, headers=IDENTITY).text for key, path in paths.items()}
    used = {key for keys in PAGE_JSON.values() for key in keys}
    known: dict[str, int] = {}
    static: dict[str, int] = {}
    for key, page in html.items():
        total = 0
        for url in static_urls(client, page):
            if url not in known:
                known[url] = wire_of(client, url)
            total += known[url]
        static[key] = total
    return WireReport(
        html={key: wire_of(client, path) for key, path in paths.items()},
        json={
            key: wire_of(client, path.format(**ids))
            for key, path in ENDPOINTS.items()
            if key in used
        },
        static=static,
    )
