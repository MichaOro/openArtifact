"""Support of the performance budgets (ADR-189): counted values with a ceiling each, kept in ``tests/perf_budget.json``.

Nothing here measures time. A budget test counts something that is the same on every machine (SQL statements of a request, modules,
bytes) and compares it with its ceiling. The ceiling is a ratchet: it may never be below the value (the test fails), and it may not be
more than the headroom of its section above it (the test fails as well), so a change that makes a value smaller has to lower the ceiling
in the same pull request, and a ceiling can only be raised by editing the file on purpose, with a reason in the commit.

``perf_api`` is a client with a token and a secret key (the lists can be filled with providers and credentials); ``sql_counter`` counts the
statements the shared engine runs.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

import openartifact.database as db_mod
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.web.static import LazyEdge
from tests.agent_support import HEADERS, SECURE
from tests.helpers import post

BUDGET_FILE = Path(__file__).with_name("perf_budget.json")
#: The share a ceiling may be above today's value, per section of the file (ADR-189).
HEADROOM = {"sql": 0.10, "modules": 0.05, "chunks": 0.05, "html": 0.05, "wire": 0.05}


def ceiling_limit(measured: int, section: str) -> int:
    """The highest ceiling the ratchet allows for a value: the value plus the headroom of the section, rounded up."""
    return math.ceil(measured * (1 + HEADROOM[section]))


def budget_problems(section: str, measured: dict[str, int]) -> list[str]:
    """What is wrong with ``measured`` (key to value) against the ceilings of ``section``: a value above its ceiling, a ceiling looser than
    the ratchet allows, a value without a ceiling and a ceiling without a value. Empty when all is as it should be."""
    ceilings: dict[str, int] = json.loads(BUDGET_FILE.read_text(encoding="utf-8"))[section]
    problems: list[str] = []
    for key, value in measured.items():
        if key not in ceilings:
            problems.append(
                f"{section}/{key} has no ceiling in tests/perf_budget.json: add {value} (today's value)"
            )
        elif value > ceilings[key]:
            problems.append(
                f"{section}/{key} is {value}, above its ceiling of {ceilings[key]}: make it cheaper again, or raise the ceiling "
                "in tests/perf_budget.json on purpose and give the reason in the commit (ADR-189)"
            )
        elif ceilings[key] > (allowed := ceiling_limit(value, section)):
            problems.append(
                f"{section}/{key} is {value} but its ceiling is {ceilings[key]}, more than the {allowed} the ratchet allows: lower the "
                "ceiling in tests/perf_budget.json in the same pull request that made the value smaller (ADR-189)"
            )
    problems += [
        f"{section}/{key} has a ceiling but nothing measures it: remove it from tests/perf_budget.json"
        for key in ceilings
        if key not in measured
    ]
    return problems


#: The list of the statements of the ``counting()`` block the running code belongs to; ``None`` outside any block.
_COUNTING: ContextVar[list[str] | None] = ContextVar("sql_counter_taken", default=None)


class SqlCounter:
    """Counts the statements of the engine that run inside ``with counter.counting() as taken``; ``taken`` is a list of them.

    Only the statements of what runs inside the block are counted: the code of the block, and the tasks and requests it starts, which
    inherit its context. A statement of a background loop that was started before the block (a loop of the application's lifespan,
    which shares the event loop and the thread of the request) is not counted, however close in time it runs.
    """

    def __init__(self, engine: Any) -> None:
        self._engine = engine
        event.listen(engine.sync_engine, "before_cursor_execute", self._on_execute)

    def _on_execute(self, conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        if (taken := _COUNTING.get()) is not None:
            taken.append(statement)

    @contextmanager
    def counting(self) -> Iterator[list[str]]:
        taken: list[str] = []
        token = _COUNTING.set(taken)
        try:
            yield taken
        finally:
            _COUNTING.reset(token)

    def close(self) -> None:
        event.remove(self._engine.sync_engine, "before_cursor_execute", self._on_execute)


@pytest.fixture
def perf_api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    """A client with a token and a secret key, on a migrated database, whose lifespan runs (the engine is the shared one)."""
    with TestClient(_create_app(migrated_settings.model_copy(update=SECURE))) as client:
        client.headers.update(HEADERS)
        yield client


@pytest.fixture
def sql_counter(perf_api: TestClient) -> Generator[Callable[[str], int], None, None]:
    """``sql_counter(path)``: the number of SQL statements the shared engine runs for one GET of ``path`` (the answer must be 200)."""
    assert db_mod._engine is not None
    counter = SqlCounter(db_mod._engine)

    def count(path: str) -> int:
        with counter.counting() as taken:
            response = perf_api.get(path)
        assert response.status_code == 200, f"{path}: {response.status_code} {response.text[:200]}"
        return len(taken)

    yield count
    counter.close()


def seed(
    api: TestClient,
    upto: int,
    *,
    have: int = 0,
    llm: Any = None,
    runs: bool = False,
    lists: bool = True,
) -> dict[str, Any]:
    """Grow the instance from ``have`` to ``upto`` of each kind a page lists: pipelines, action definitions and artifacts, and with
    ``lists`` agents and internal credentials too (a provider each when ``llm`` is a fake server, a finished run each when ``runs``).
    Returns the last pipeline and action."""
    from tests.helpers import build_definition, build_pipeline, make_task, post, wait_for_run

    last: dict[str, Any] = {}
    for i in range(have, upto):
        if runs:  # a pipeline that can run
            pipeline = build_pipeline(api, stages=1, name=f"Pipeline {i}")
            action = build_definition(api, f"Action {i}")
        else:  # the empty graphs a new pipeline or action starts with: cheap to make by the hundred
            pipeline = post(api, "/api/pipelines", name=f"Pipeline {i}")
            action = post(api, "/api/actions", name=f"Action {i}")
        last = {"pipeline": pipeline, "action": action}
        task = make_task(api, f"Artifact {i}")
        if lists:
            post(api, "/api/agents", name=f"Agent {i}", draft={"user_prompt": "Hello"})
            post(api, "/api/credentials/internal", type="api_access_token", name=f"token-{i}")
        if llm is not None:
            post(
                api, "/api/providers", kind="openai_compatible", name=f"Provider {i}", base_url=llm.url(),
                secret_name="LLM_KEY", allow_http=True, default_model="small",
            )  # fmt: skip
        if runs:
            post(api, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
            wait_for_run(api, task, "done")
    return last


#: The main pages (the sidebar's entries and the three editors); ``{pipeline}``, ``{action}`` and ``{agent}`` are filled with the ids of the seed.
PAGES = {
    "board": "/",
    "pipelines": "/pipelines",
    "pipeline-editor": "/pipelines/{pipeline}",
    "actions": "/actions",
    "action-editor": "/actions/{action}",
    "guards": "/guards",
    "executions": "/executions",
    "agents": "/agents",
    "agent-editor": "/agents/{agent}",
    "providers": "/settings/providers",
    "credentials": "/settings/credentials",
    "personal": "/settings/personal",
}
#: The ``import(...)`` calls that are no chunk of the page: ``(module, specifier)`` to the reason. ``None`` is a specifier that is not
#: a string literal. Each entry allows exactly one such call: a second one in the same module is a problem of its own. Every other ``import(...)`` of ``openartifact/static/js`` must name a file with a literal relative specifier.
LAZY_ALLOWLIST: dict[tuple[str, str | None], str] = {
    (
        "js/registry.js",
        None,
    ): "the module a page part names (part.module); the parts are listed in the registry itself",
}
#: The chunk roots that a page still imports statically, so they are no chunk yet: the path to the reason. The list only shrinks: a root
#: that is no longer in the closure of a page must be removed from it (the test fails), and a new one may not be added without a reason.
STATIC_CHUNK_ROOTS: dict[str, str] = {
    "js/assistant/ui-context.js": "the board and the three editors import registerScreenReader from it for the first screen; "
    "the split of the assistant moves that function out of the chunk",
}


def lazy_import_problems(
    edges: list[LazyEdge], allowlist: dict[tuple[str, str | None], str]
) -> list[str]:
    """What is wrong with the ``import()`` calls ``edges``: a call that is neither a literal path to a file nor allowed, a second
    call of an entry that allows one, and an entry that no call uses."""
    problems: list[str] = []
    used: set[tuple[str, str | None]] = set()
    for edge in edges:
        key = (edge.source, edge.specifier)
        if key in allowlist:
            if key in used:
                problems.append(
                    f"{edge.source}: a second import() of {edge.specifier!r}; the allowlist covers exactly one, "
                    "so write the path out or give the new call its own reason"
                )
            used.add(key)
        elif edge.specifier is None:
            problems.append(
                f"{edge.source}: import() with a specifier that is not a string literal; write the path out, or put "
                "it on LAZY_ALLOWLIST in tests/perf_budget_support.py with a reason"
            )
        elif edge.target is None:
            problems.append(
                f'{edge.source}: import("{edge.specifier}") names no file of openartifact/static (a relative path to an '
                "existing module is required); fix the path, or put it on LAZY_ALLOWLIST with a reason"
            )
    problems += [
        f"LAZY_ALLOWLIST names {key} but no such import() exists: remove it"
        for key in allowlist
        if key not in used
    ]
    return problems


MODULE_SCRIPT = re.compile(r'<script type="module" src="([^"]+)"')


@pytest.fixture
def rendered_pages(perf_api: TestClient) -> dict[str, str]:
    """Every main page of ``PAGES`` rendered in-process on an instance with one pipeline, one action and one agent."""
    ids = {
        "pipeline": post(perf_api, "/api/pipelines", name="Flow")["id"],
        "action": post(perf_api, "/api/actions", name="Step")["id"],
        "agent": post(perf_api, "/api/agents", name="Helper", draft={"user_prompt": "Hello"})["id"],
    }
    pages: dict[str, str] = {}
    for key, path in PAGES.items():
        response = perf_api.get(path.format(**ids))
        assert response.status_code == 200, f"{path}: {response.status_code}"
        pages[key] = response.text
    return pages


#: The lists of cards the board reads, with the lane id of ``{lane}``: the whole board, the lanes that are open, one lane (what a folded lane loads).
CARDS = {
    "cards-preview": "/api/tasks?body=preview",
    "cards-expanded": "/api/tasks?body=preview&lanes=expanded",
    "cards-lane": "/api/tasks?body=preview&lane={lane}",
}
_CARD_LANES = ["Backlog", "In Progress", "Done"]


def _card_rules(api: TestClient) -> tuple[str, list[str]]:
    """The field, the label and the rules of the board of :func:`seed_cards`: the label's id and the lanes' ids."""
    fields = [{"name": "test", "label": "Test", "kind": "text"}]
    api.put("/api/artifact-fields", json={"fields": fields}).raise_for_status()
    label = post(api, "/api/board/labels", name="Label")["labels"][0]["id"]
    lanes = [lane["id"] for lane in api.get("/api/lanes").json()]
    condition = {
        "type": "group",
        "mode": "all",
        "items": [{"type": "condition", "field": "label", "op": "has", "value": [label]}],
    }
    for lane in lanes:
        marks = [
            {"action": "colour", "when": condition, "params": {"tone": "green"}},
            {"action": "phase", "params": {"phase": "done"}}
            if lane == lanes[-1]
            else {"action": "label", "params": {"text": "x", "tone": "red"}},
        ]
        api.put(f"/api/lanes/{lane}/rules", json={"rules": marks}).raise_for_status()

    return label, lanes


def seed_cards(api: TestClient, upto: int, *, have: int = 0) -> str:
    """A board of ``upto`` visible cards (at least 3) that uses everything a card read can ask the database for: a field and a label on every
    card, ``${card.x}`` in the text of every second one and a long text in some, a comment, rules that mark cards by label and by lane, a
    parent with its children (one of them archived) and cards in all three lanes. Every shape is there from three cards on, so a count
    that grows with ``upto`` is a statement per card. ``have``: the cards a first call made, to grow the board (3 of them or more). Returns the id
    of the first lane."""
    if have:
        label = api.get("/api/board/labels").json()["labels"][0]["id"]
        lanes = [lane["id"] for lane in api.get("/api/lanes").json()]
    else:
        label, lanes = _card_rules(api)

    def card(i: int, **extra: Any) -> dict[str, Any]:
        text = ("see ${card.test} " + "word " * 70) if i % 2 else "plain ${card.test}"
        made = post(
            api, "/api/tasks", title=f"Card {i}", body=text, fields={"test": "x"}, labels=[label],
            status=_CARD_LANES[i % 3], **extra,
        )  # fmt: skip
        api.post(f"/api/tasks/{made['id']}/comments", json={"body": "note"}).raise_for_status()
        return made

    if not have:
        parent = card(0)
        card(1, parent_id=parent["id"])
        card(2, parent_id=parent["id"])
        api.post(
            f"/api/tasks/{card(1000, parent_id=parent['id'])['id']}/archive"
        ).raise_for_status()
        have = 3
    for i in range(have, upto):
        card(i)
    return str(lanes[0])


#: What the main pages call when they open. ``{pipeline}`` and ``{action}`` are the ids of the seed.
BOARD = {
    "tasks": "/api/tasks?body=preview",
    "lanes": "/api/lanes",
    "board-manifest": "/api/board/manifest",
    "board-labels": "/api/board/labels",
    "board-lane-header": "/api/board/lane-header",
    "board-rules": "/api/board/rules",
    "board-rule-deletions": "/api/board/rules/deletions",
    "board-sort": "/api/board/sort",
    "board-states": "/api/board/states",
    "runs-board": "/api/runs?view=board",
}
EDITOR = {
    "pipeline": "/api/pipelines/{pipeline}",
    "action-contract": "/api/actions/{action}/contract",
    "pipeline-contracts": "/api/pipelines/{pipeline}/contracts",
    "node-types": "/api/node-types",
    "node-types-overlay": "/api/node-types/overlay",
}
SETTINGS = {
    "settings-assistant": "/api/settings/assistant",
    "settings-personal": "/api/settings/personal",
    "settings-retention": "/api/settings/retention",
    "settings-run-limits": "/api/settings/run-limits",
    "settings-runtimes": "/api/settings/runtimes",
    "settings-stop": "/api/settings/stop",
    "settings-storage": "/api/settings/storage",
}
#: Independent of the number of rows today: each runs the same statements for 3 and for 30 rows.
FLAT = {**BOARD, **EDITOR, **SETTINGS}
#: Known N+1 or not yet shown to be flat (the baseline names runs, the graph lists and the lists of providers, agents and credentials;
#: the assistant's options ask once per provider): a ceiling, no test of independence.
LISTS = {
    "runs": "/api/runs",
    "actions": "/api/actions",
    "pipelines": "/api/pipelines",
    "agents": "/api/agents",
    "providers": "/api/providers",
    "providers-summary": "/api/providers?view=summary",  # flat: tests/test_providers_summary_sql.py
    "credentials": "/api/credentials",
    "settings-assistant-options": "/api/settings/assistant/options",
}
