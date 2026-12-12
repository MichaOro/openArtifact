"""The size of a value kept whole and the default of a Build Context package reach the engine (card #644, card #632 WP2, ADR-178 addendum 1).

Every place that held a value of 960 KiB whole reads the size in effect (``engine/limits.py``): a run the sizes it froze, a request (the editor,
the check of a node setting) the sizes stored now. At the defaults nothing changes (the tests of every node stay as they were); with
``value_max_kib = 1024`` a package, a list and a joined text up to 1 MiB pass; a node saved while the size was larger is held to the size in
effect and its step says so."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
from collections.abc import Awaitable, Callable, Coroutine, Generator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.engine import (
    code_runner,
    github_runner,
    script_runner,
    sqlite_runner,
    workbench_runner,
)
from openartifact.engine import limits as size_limits
from openartifact.engine.artifact_runner import transcript
from openartifact.engine.context import NodeIndex, RunContext, RunView
from openartifact.engine.context_builder import run_context
from openartifact.engine.executors import EXECUTORS, Limits, Registered
from openartifact.engine.limits import RunLimits, whole_value_bytes
from openartifact.engine.lists import ListError, check_items, join_items
from openartifact.engine.results import NodeResult
from openartifact.models import NodeKind
from openartifact.runtime.protocol import JobOutcome, StreamOutput
from tests.helpers import build_pipeline, graph_url, make_task, post, slow_pipeline, wait_for_run
from tests.test_context_node import Cards, Comments, _comment, _view
from tests.test_execution_nodes import _definition, _start, _use
from tests.test_loops import _node as _for_each_node
from tests.test_loops import _run_all

URL = "/api/settings/run-limits"
KIB = 1024
MIB = 1024 * KIB
#: Today's size of a value kept whole (960 KiB), the default.
DEFAULT_BYTES = 960 * KIB
#: Between today's size and 1 MiB: whole at ``value_max_kib = 1024``, too large at the default.
BETWEEN = 1_040_000


def _note(label: str, stored: int, most: int) -> str:
    return (
        f"{label} {stored} bytes is more than the size of a value kept whole now ({most} bytes, Settings > Personal > Execution); "
        f"{most} bytes counted"
    )


def _settings(client: TestClient, kind: str) -> dict[str, dict[str, Any]]:
    described = {t["kind"]: t for t in client.get("/api/node-types").json()}
    return {s["key"]: s for s in described[kind]["settings"]}


def _bounds(setting: dict[str, Any]) -> tuple[Any, Any, Any]:
    return setting["minimum"], setting["maximum"], setting["default"]


# ── the settings of the nodes follow the sizes stored now ────────────────────────────────────────────────────────────


def test_the_editor_is_told_the_sizes_stored_now(client: TestClient) -> None:
    context = _settings(client, "context")
    assert _bounds(context["size_limit"]) == (1024, DEFAULT_BYTES, DEFAULT_BYTES)  # today's values
    assert _bounds(context["item_limit"]) == (256, DEFAULT_BYTES, DEFAULT_BYTES)
    answer = client.put(URL, json={"value_max_kib": 1024, "context_default_kib": 1000})
    assert answer.status_code == 200, answer.text
    context = _settings(client, "context")
    assert _bounds(context["size_limit"]) == (1024, MIB, 1000 * KIB)  # the default is the field's
    assert _bounds(context["item_limit"]) == (
        256,
        MIB,
        MIB,
    )  # the longest item follows the value size
    for kind in ("join_list", "for_each"):
        settings = _settings(client, kind)
        for key in ("size_limit", "item_limit"):
            assert settings[key]["maximum"] == settings[key]["default"] == MIB, (kind, key)
    artifact = _settings(client, "artifact")
    for key in ("total", "max_total"):  # the characters of a comment transcript
        assert artifact[key]["maximum"] == artifact[key]["default"] == MIB, key


def test_a_node_setting_is_checked_against_the_size_stored_now(client: TestClient) -> None:
    action = _definition(client, "context", sources=[{"source": "card"}])
    url = f"{graph_url(action)}/nodes/{action['node']['id']}"
    refused = client.patch(url, json={"config": {"size_limit": MIB}})
    assert refused.status_code == 422, refused.text
    assert "Size limit must be a whole number of bytes, 1 KiB to 960 KiB" in refused.text
    client.put(URL, json={"value_max_kib": 1024})
    taken = client.patch(url, json={"config": {"size_limit": MIB}})
    assert taken.status_code == 200, taken.text
    assert taken.json()["config"]["size_limit"] == MIB


# ── the owner's example: a package of 1 MiB ──────────────────────────────────────────────────────────────────────────


async def test_a_package_of_one_mib_is_built_when_a_value_may_be_1024_kib() -> None:
    config = {"sources": [{"source": "card"}], "size_limit": MIB}
    big = _view(body="a" * (2 * MIB))
    with size_limits.frozen(RunLimits(value_max_kib=1024)):
        result = await run_context(config, view=big, cards=Cards(), comments=Comments([]))
    assert result.outcome == "pass" and result.data is not None
    assert (result.data["limit_bytes"], result.data["size_bytes"]) == (MIB, MIB)
    assert len(result.output.encode()) == MIB and result.reason is None


def test_a_run_builds_a_package_larger_than_960_kib_when_the_size_allows_it(
    client: TestClient,
) -> None:
    """The default of the package follows the field (the node stores none); ten comments of 100,000 characters are in it whole."""
    assert (
        client.put(URL, json={"value_max_kib": 1024, "context_default_kib": 1024}).status_code
        == 200
    )
    task = make_task(client, "Big")
    for _ in range(11):
        post(client, f"/api/tasks/{task['id']}/comments", body="x" * 100_000)
    pipeline, _ = _pipeline_with_context(client, [{"source": "comments", "count": 20}])
    _start(client, pipeline, task)
    step = _context_step(client, task)
    assert step["outcome"] == "pass"
    data = step["data"]
    assert data["limit_bytes"] == MIB
    assert DEFAULT_BYTES < data["size_bytes"] <= MIB  # more than today's package could hold
    (comments,) = data["included"]
    assert (comments["items"], comments["cut"]) == (
        10,
        0,
    )  # the ten newest whole, the oldest left out


def _pipeline_with_context(
    client: TestClient, sources: list[dict[str, Any]], **config: Any
) -> tuple[dict[str, Any], dict[str, Any]]:
    """A pipeline whose one action is trigger -> Build Context -> Output, and that action."""
    pipeline = build_pipeline(client, stages=1)
    action = _definition(client, "context", sources=sources, **config)
    _use(client, pipeline, action)
    return pipeline, action


def _context_step(client: TestClient, task: dict[str, Any]) -> dict[str, Any]:
    run = wait_for_run(client, task, "done")
    (step,) = [r for r in run["node_results"] if r["kind"] == "context"]
    found: dict[str, Any] = step
    return found


async def test_the_default_of_a_package_follows_the_field_and_a_stored_value_stays() -> None:
    with size_limits.frozen(RunLimits(context_default_kib=100)):
        unset = await run_context(
            {"sources": [{"source": "card"}]}, view=_view(), cards=Cards(), comments=Comments([])
        )
        own = await run_context(
            {"sources": [{"source": "card"}], "size_limit": 500_000},
            view=_view(),
            cards=Cards(),
            comments=Comments([]),
        )
    assert unset.data is not None and unset.data["limit_bytes"] == 100 * KIB
    assert own.data is not None and own.data["limit_bytes"] == 500_000


# ── a size lowered again: a node saved with more is held to the size in effect, and says so ──────────────────────────


def test_a_node_saved_with_a_larger_size_is_held_to_the_size_in_effect_and_the_step_says_so(
    client: TestClient,
) -> None:
    assert client.put(URL, json={"value_max_kib": 2048}).status_code == 200
    pipeline, action = _pipeline_with_context(
        client, [{"source": "card"}], size_limit=2 * MIB, item_limit=2 * MIB
    )
    assert client.put(URL, json={"value_max_kib": 960}).status_code == 200
    (stored,) = [n for n in client.get(graph_url(action)).json()["nodes"] if n["kind"] == "context"]
    assert (stored["config"]["size_limit"], stored["config"]["item_limit"]) == (
        2 * MIB,
        2 * MIB,
    )  # what is stored stays readable
    task = make_task(client, "Lowered")
    _start(client, pipeline, task)
    step = _context_step(client, task)
    assert step["outcome"] == "pass"
    assert step["data"]["limit_bytes"] == DEFAULT_BYTES  # the value in effect, not the stored one
    assert step["reason"] == "; ".join(
        [_note("Size limit", 2 * MIB, DEFAULT_BYTES), _note("Longest item", 2 * MIB, DEFAULT_BYTES)]
    )


async def _join(config: dict[str, Any]) -> NodeResult:
    registered = EXECUTORS[NodeKind.JOIN_LIST]
    return await registered.run(
        {"id": "n1", "name": "Join", "config": config}, Limits(), RunView(RunContext())
    )


async def test_join_list_holds_a_larger_saved_size_to_the_size_in_effect_and_says_so() -> None:
    # two items with a long prefix: the list fits a whole value, the joined text is 1,000,001 bytes
    config = {
        "list": json.dumps(["x" * 400_000, "y" * 400_000]),
        "prefix": "p" * 100_000,
        "fence": "none",
        "size_limit": 2 * MIB,
    }
    refused = await _join(config)
    assert (refused.outcome, refused.error_kind) == ("fail", "limit_reached")
    assert refused.reason == (
        f"The joined text is 1000001 bytes; the limit is {DEFAULT_BYTES} (setting Size limit of the node); "
        + _note("Size limit", 2 * MIB, DEFAULT_BYTES)
    )
    with size_limits.frozen(RunLimits(value_max_kib=1024)):
        joined = await _join(config)
    assert (
        joined.outcome == "pass" and len(joined.output) == 1_000_001
    )  # up to the size it passes whole
    assert joined.data is not None and joined.data["cut"] is False
    assert joined.reason == _note("Size limit", 2 * MIB, MIB)


async def test_for_each_holds_a_larger_saved_size_to_the_size_in_effect_and_says_so() -> None:
    # each item collected twice: 520,000 bytes an item, 1,040,000 together
    node = _for_each_node(
        list=json.dumps(["x" * 260_000, "y" * 260_000]),
        collect="${loop.item}${loop.item}",
        fence="none",
        separator="",
        size_limit=2 * MIB,
    )
    refused = await _run_all(node, RunContext())
    assert (refused.outcome, refused.error_kind) == ("fail", "limit_reached")
    assert refused.reason == (
        f"The collected text is already {BETWEEN} bytes after item 2 of 2; the limit is {DEFAULT_BYTES} "
        "(setting Size limit of the node); " + _note("Size limit", 2 * MIB, DEFAULT_BYTES)
    )
    with size_limits.frozen(RunLimits(value_max_kib=1024)):
        done = await _run_all(node, RunContext())
    assert done.outcome == "pass" and len(done.output) == BETWEEN
    assert done.reason == _note("Size limit", 2 * MIB, MIB)


def test_a_list_up_to_the_size_in_effect_passes_and_one_over_it_fails_as_today() -> None:
    items = ["x" * BETWEEN]
    with pytest.raises(
        ListError, match=rf"item 1 is {BETWEEN + 2} bytes; an item may have {DEFAULT_BYTES}"
    ):
        check_items(items, 5)
    with size_limits.frozen(RunLimits(value_max_kib=1024)):
        check_items(items, 5)
        with pytest.raises(ListError, match=rf"The list is \d+ bytes; the limit is {MIB}"):
            check_items(["x" * 600_000, "y" * 600_000], 5)


# ── in a run, every reader of the size reads the run's frozen value ──────────────────────────────────────────────────
# The run starts while a value may be 1024 KiB (and a package 1000 KiB by default); the sizes are lowered to today's while the run waits;
# each reader is then asked about a value between the two sizes. Outside the run, at today's sizes, the same reader says no.


async def _a_list() -> bool:
    try:
        check_items(["x" * BETWEEN], 5)
    except ListError:
        return False
    return True


async def _a_joined_text() -> bool:
    return not join_items(["x" * BETWEEN], fence="none").cut


async def _a_package_default() -> bool:
    result = await run_context(
        {"sources": [{"source": "card"}]}, view=_view(), cards=Cards(), comments=Comments([])
    )
    return result.data is not None and result.data["limit_bytes"] == 1000 * KIB


async def _a_comment_transcript() -> bool:
    found = [_comment(i, "x" * 100_000) for i in range(1, 11)]
    _, _, left_out = transcript(found, 100_000, whole_value_bytes())
    return left_out == 0


async def _github_data() -> bool:
    result = github_runner._list([{"t": "x" * 10_000} for _ in range(100)], dict)
    return result.data is not None and result.data["truncated"] is False


async def _sqlite_rows(database: Path) -> bool:
    source = sqlite_runner.DataSource("db", "DB", database, frozenset({"t"}))
    result = await sqlite_runner.run_query(source, "SELECT c FROM t", max_rows=1000)
    return len(result.rows) == 100 and not result.truncated


async def _workbench_list() -> bool:
    class Bench:
        async def listing(self, task_id: str) -> list[Any]:
            return [
                SimpleNamespace(to_data=lambda i=i: {"path": f"{i}/" + "p" * 5_000})
                for i in range(200)
            ]

    result = await workbench_runner._list(RunView(RunContext(), NodeIndex(), "t"), Bench())  # type: ignore[arg-type]
    return result.outcome == "pass"


async def _code_data() -> bool:
    line = json.dumps({"ok": True, "data": {"t": "x" * BETWEEN + "x" * 40_000}})
    result = code_runner.interpret(
        JobOutcome(exit_code=0, stdout=StreamOutput(tail=line)), 30, 256, 10
    )
    return result.outcome == "pass" and result.data is not None


async def _script_data() -> bool:
    try:
        script_runner.parse_result({"data": {"t": "x" * BETWEEN + "x" * 40_000}})
    except script_runner.ScriptResultError:
        return False
    return True


async def _whole_outputs() -> bool:
    context = RunContext()
    for name in (
        "First",
        "Second",
    ):  # 1,080,000 characters together: more than a run keeps at today's size
        context.record(
            {"id": name, "name": name, "kind": "agent"},
            NodeResult("pass", output="o" * 540_000),
            "pass",
        )
    first = next(e for e in context.nodes.values() if e["name"] == "First")
    return bool(context.whole_output(first) == "o" * 540_000)


class _Probe:
    """Stands in for the Timer node: waits until the test lets it go, then asks a reader of the size and keeps its answer."""

    def __init__(self) -> None:
        self.go = threading.Event()
        self.ask: Callable[[], Awaitable[bool]] | None = None
        self.answer: bool | None = None

    async def timer(self, node: dict[str, Any], limits: Any, view: Any = None) -> NodeResult:
        await asyncio.to_thread(self.go.wait, 10)
        assert self.ask is not None
        self.answer = await self.ask()
        return NodeResult("pass")


@pytest.fixture
def probe(monkeypatch: pytest.MonkeyPatch) -> Generator[_Probe, None, None]:
    found = _Probe()
    monkeypatch.setitem(EXECUTORS, NodeKind.TIMER, Registered(found.timer, False))
    yield found
    found.go.set()


@pytest.fixture
def rows(tmp_path: Path) -> Path:
    database = tmp_path / "rows.db"
    with sqlite3.connect(database) as conn:
        conn.execute("CREATE TABLE t (c TEXT)")
        conn.executemany("INSERT INTO t VALUES (?)", [("x" * 10_000,)] * 100)
    return database


READERS: dict[str, Callable[[Path], Coroutine[Any, Any, bool]]] = {
    "a list (Split List, Join List, For Each)": lambda _: _a_list(),
    "a joined text": lambda _: _a_joined_text(),
    "the default of a Build Context package": lambda _: _a_package_default(),
    "the comments an Artifact node fetches": lambda _: _a_comment_transcript(),
    "the data of a GitHub node": lambda _: _github_data(),
    "the rows of a SQLite node": _sqlite_rows,
    "the list of the Workbench": lambda _: _workbench_list(),
    "the data of a Code node": lambda _: _code_data(),
    "the data of a Script": lambda _: _script_data(),
    "the whole outputs of the run": lambda _: _whole_outputs(),
}


@pytest.mark.parametrize("reader", list(READERS))
def test_a_reader_of_the_size_in_a_run_reads_the_size_the_run_froze(
    client: TestClient, probe: _Probe, rows: Path, reader: str
) -> None:
    ask = READERS[reader]
    assert asyncio.run(ask(rows)) is False, "at today's sizes the value is too large"
    probe.ask = lambda: ask(rows)
    started = client.put(URL, json={"value_max_kib": 1024, "context_default_kib": 1000})
    assert started.status_code == 200, started.text
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=slow_pipeline(client, seconds=1)["id"])
    lowered = client.put(URL, json={"value_max_kib": 960, "context_default_kib": 960})
    assert lowered.status_code == 200, lowered.text  # after the start: not this execution's
    probe.go.set()
    wait_for_run(client, task, "done")
    assert probe.answer is True


# ── what the handbook says ───────────────────────────────────────────────────────────────────────────────────────────

HANDBOOK = Path(__file__).parent.parent / "docs" / "handbook"


def test_the_pages_state_the_sizes_and_the_note_of_a_step_as_the_code_has_them() -> None:
    _, note = size_limits.within_whole_value(2 * MIB, "Size limit")  # at the default sizes
    assert note == _note("Size limit", 2 * MIB, DEFAULT_BYTES)
    assert (size_limits.VALUE_MAX_KIB_MIN, size_limits.VALUE_MAX_KIB_MAX) == (960, 2048)
    for page in ("node-context", "passing-data-limits"):
        text = (HANDBOOK / f"{page}.md").read_text(encoding="utf-8")
        assert f"`{note}`" in text, page
        assert (
            "**Size of a value kept whole**" in text and "Settings > Personal > Execution" in text
        ), page
    assert "960 to 2,048 KiB, default 960" in (HANDBOOK / "passing-data-limits.md").read_text(
        encoding="utf-8"
    )
