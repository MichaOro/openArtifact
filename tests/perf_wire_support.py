"""What a page costs on the wire (ADR-188, ADR-189): the bytes a client that accepts gzip receives, measured in process.

``Wire`` is a size twice: ``raw`` (the identity answer) and ``gzip`` (what travels). Three things are measured per main page: its HTML
(``no-store``, so it travels on every load), the JSON answers it reads when it opens (also every load) and its static closure (the
modules of its import graph and the files its HTML names: immutable, so they travel on a cold load only). The sizes are counted, never
timed; ``seconds`` turns them into the time a given speed needs, for the report.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from fastapi.testclient import TestClient

from openartifact.web.static import ModuleGraph
from tests.perf_budget_support import BOARD, EDITOR, LISTS, MODULE_SCRIPT, PAGES, SETTINGS

GZIP = {"accept-encoding": "gzip"}
IDENTITY = {"accept-encoding": "identity"}
#: The tunnel of the owner, in bytes a second (about 100 to 200 KB/s).
TUNNEL_BYTES_PER_SECOND = 150_000

#: Read by a page on open but not counted by the ``sql`` section: the first page of the global execution list, as the page asks for it
#: with no filter set (``listAllExecutions`` of ``executions/page.js``, ``limit`` is its page size of 50).
WIRE_ONLY = {"executions": "/api/executions?limit=50"}
ENDPOINTS = {**BOARD, **EDITOR, **SETTINGS, **LISTS, **WIRE_ONLY}
#: The JSON answers each page reads when it opens: the endpoints of the ``sql`` section by the name of their key. The guards page reads
#: nothing the ``sql`` section counts.
PAGE_JSON: dict[str, tuple[str, ...]] = {
    "board": (*BOARD, "runs"),
    "pipelines": ("pipelines",),
    "pipeline-editor": ("pipeline", "node-types"),
    "actions": ("actions",),
    "action-editor": ("action-contract", "node-types"),
    "guards": (),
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
_VERSIONED = r'(?:src|href)="(/static/v[0-9a-f]{12}/[^"]+)"'


@dataclass(frozen=True)
class Wire:
    raw: int
    gzip: int

    def __add__(self, other: Wire) -> Wire:
        return Wire(self.raw + other.raw, self.gzip + other.gzip)


def seconds(size: int, bytes_per_second: int = TUNNEL_BYTES_PER_SECOND) -> float:
    return size / bytes_per_second


def wire_of(client: TestClient, path: str) -> Wire:
    """The identity size and the size on the wire of one GET of ``path`` (the answer must be 200)."""
    sizes: list[int] = []
    for headers in (IDENTITY, GZIP):
        response = client.get(path, headers=headers)
        assert response.status_code == 200, f"{path}: {response.status_code}"
        sizes.append(int(response.headers["content-length"]))
    return Wire(*sizes)


def static_urls(client: TestClient, html: str) -> list[str]:
    """The files of a page's first load: the modules its entries import (the graph of ``ModuleGraph``) and every other file its HTML
    names (style sheets, scripts, icons), each once."""
    graph: ModuleGraph = client.app._module_graph  # type: ignore[attr-defined]
    named = re.findall(_VERSIONED, html)
    return list(dict.fromkeys([*graph(*MODULE_SCRIPT.findall(html)), *named]))


@dataclass(frozen=True)
class WireReport:
    """The sizes of every main page: its ``html``, the ``json`` answers of the endpoints the pages read and the ``static`` closure of each
    page (key to :class:`Wire`)."""

    html: dict[str, Wire]
    json: dict[str, Wire]
    static: dict[str, Wire]

    def gzip_sizes(self) -> dict[str, int]:
        """The values the ceilings of the section ``wire`` are for, keyed ``html.<page>``, ``json.<endpoint>`` and ``static.<page>``."""
        return {
            f"{kind}.{key}": wire.gzip
            for kind, sizes in (("html", self.html), ("json", self.json), ("static", self.static))
            for key, wire in sizes.items()
        }


def measure(client: TestClient, ids: dict[str, str]) -> WireReport:
    """Every main page, the JSON answers they read and their static closures, measured on ``client``; ``ids`` fill ``{pipeline}``,
    ``{action}`` and ``{agent}`` of the paths."""
    paths = {key: path.format(**ids) for key, path in PAGES.items()}
    html = {key: client.get(path, headers=IDENTITY).text for key, path in paths.items()}
    used = {key for keys in PAGE_JSON.values() for key in keys}
    known: dict[str, Wire] = {}
    static: dict[str, Wire] = {}
    for key, page in html.items():
        total = Wire(0, 0)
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
