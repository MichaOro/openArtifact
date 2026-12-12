"""The stored output of a step follows the size of a value kept whole, and a mock may be as large (card #645 = card #632 WP5 and WP7; ADR-178
addendum 2).

The failure: a run keeps a whole value (up to *Size of a value kept whole*, 960 KiB by default) in memory while it lasts, but a step stored at most 256 Ki
characters of its output. So after the run, after a restart (a run that waited goes on from its stored context), after a question or a handover (the new run
puts the result back from the steps of the execution it came from) and after the run let the value go from memory, the value came back CUT: a handover once
lost the data of a real pipeline that way. Each test below drives one of those ways through the engine and fails on the code before the change.

The readers: an HTTP node posts ``${node.Producer.output}`` (or ``.data``) to a local server, so the test sees exactly the text the reference gave.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import limits as size_limits
from openartifact.engine.context import (
    FULL_OUTPUT_LIMIT_CHARS,
    GONE_FROM_MEMORY,
    ContextError,
    NodeIndex,
    RunContext,
    RunView,
    bind_inputs,
)
from openartifact.engine.results import NodeResult
from openartifact.engine.runner import _restore_whole_outputs
from openartifact.graph import mock
from tests.helpers import build_pipeline, db_session_context, link, make_task, wait_for_run
from tests.test_dry_run import _dry
from tests.test_guard_handover import (
    _answer,
    _attach_to,
    _handover_guard,
    _questions,
    _start,
)
from tests.test_http_runner import _Handler, server
from tests.test_integration import HEADERS, TOKEN
from tests.test_mock_data import _set_mock
from tests.test_run_context import _chain, _code

__all__ = ["server"]  # the fixture, used by name

KIB = 1024
LIMITS = "/api/settings/run-limits"
#: A value of about 900 KiB at the default size of a value (960 KiB), and one of 1 MiB at a size of 1024 KiB.
SIZES = pytest.mark.parametrize(
    ("value_kib", "chars"),
    [(960, 900 * KIB), (1024, 1024 * KIB)],
    ids=["900 KiB at the default size", "1 MiB at 1024 KiB"],
)


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    """The application with a Code node that may print 4 MiB, a local server an HTTP node may reach, and a short guard interval (the handover)."""
    settings = migrated_settings.model_copy(
        update={
            "guard_min_interval_seconds": 0.2,
            "api_token": TOKEN,
            "secret_key": "k" * 40,
            "code_output_limit_bytes": 4 * KIB * KIB,
            "http_allow_private_networks": True,
        }
    )
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


def _producer(chars: int, letter: str = "x") -> dict[str, Any]:
    """A Code node whose output is exactly ``chars`` characters (no result line: the output is what it prints)."""
    return _code(f"import sys\nsys.stdout.write({letter!r} * {chars})\n", "python")


def _sink(port: int, reference: str) -> dict[str, Any]:
    """An HTTP node that posts the text ``reference`` stands for to the local server (which answers ``hello``)."""
    return {"method": "POST", "url": f"http://127.0.0.1:{port}/sink", "body": reference}


def _posted() -> list[bytes]:
    return [body for method, path, _headers, body in _Handler.hits if path == "/sink"]


def _size(api: TestClient, value_kib: int) -> None:
    assert api.put(LIMITS, json={"value_max_kib": value_kib}).status_code == 200


def _run(
    api: TestClient, *nodes: tuple[str, str, dict[str, Any]]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """A card and a pipeline whose one action is ``nodes`` in a row, run to its end: (card, the run)."""
    return _run_to(api, "done", *nodes)


def _run_to(
    api: TestClient, status: str, *nodes: tuple[str, str, dict[str, Any]]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Like :func:`_run`, the run ending with ``status``."""
    pipeline = build_pipeline(api, stages=1)
    link(api, pipeline, pipeline["stages"][0][1], _chain(api, *nodes))
    task = make_task(api, "Size")
    assert _start(api, task, pipeline).status_code == 201
    return task, wait_for_run(api, task, status, timeout=30)


def _ask_and_go_on(
    api: TestClient, *nodes: tuple[str, str, dict[str, Any]]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """``nodes`` in a row, the first run ends at an *Ask the user* (its last node), the answer starts the run that goes on: (card, that run once it
    ended)."""
    pipeline = build_pipeline(api, stages=1)
    link(api, pipeline, pipeline["stages"][0][1], _chain(api, *nodes))
    task = make_task(api, "Size")
    assert _start(api, task, pipeline).status_code == 201
    first = wait_for_run(api, task, "done", timeout=60)
    (question,) = _questions(api, task)
    assert _answer(api, task, question, text="go").status_code == 201
    second = wait_for_run(
        api,
        task,
        "failed",
        lambda r: r["execution_id"] != first["execution_id"],
        timeout=60,
    )
    return task, second


def _step(api: TestClient, task: dict[str, Any], execution_id: str, name: str) -> dict[str, Any]:
    """The whole step of the node of this name, as the step detail API gives it."""
    detail = api.get(f"/api/tasks/{task['id']}/executions/{execution_id}").json()
    step = next(s for s in detail["steps"] if s["node_name"] == name)
    whole: dict[str, Any] = api.get(
        f"/api/tasks/{task['id']}/executions/{execution_id}/steps/{step['id']}"
    ).json()
    return whole


# ── (a) after the run: the step is whole ──────────────────────────────


@SIZES
def test_a_value_kept_whole_is_whole_in_its_step_after_the_run(
    api: TestClient, server: int, value_kib: int, chars: int
) -> None:
    _size(api, value_kib)
    task, run = _run(
        api,
        ("code", "Producer", _producer(chars)),
        ("http", "Sink", _sink(server, "${node.Producer.output}")),
    )
    step = _step(api, task, str(run["execution_id"]), "Producer")
    assert step["output"] == "x" * chars, (
        "the step keeps the whole output (it kept 262144 characters)"
    )
    assert "output_truncated" not in (step["data"] or {}) and step["reason"] in (None, "")
    assert _posted() == [b"x" * chars], "while the run lasted the reference read the whole value"


def test_the_user_s_lower_data_storage_limit_still_cuts_with_its_mark(
    api: TestClient, server: int
) -> None:
    """The user may trade completeness for disk space: his lower *Longest stored output of a step* is kept, the cut is marked, and the Execution tab
    says what it cuts (rule R11)."""
    assert (
        api.put("/api/settings/personal", json={"storage_step_output_kib": 256}).status_code == 200
    )
    assert [n for n in api.get(LIMITS).json()["notes"] if n.startswith("A whole value of 960 KiB")]
    task, run = _run(api, ("code", "Producer", _producer(300 * KIB)))
    step = _step(api, task, str(run["execution_id"]), "Producer")
    assert len(step["output"]) == 256 * KIB and step["output"].endswith("\n[output truncated]")
    assert step["data"]["output_truncated"] is True
    assert step["reason"] == "Note: the output was cut at 256 Ki characters"


# ── a reference never reads a mark as the value (card #645, rule A) ──


def test_an_output_the_store_removed_is_not_read_as_a_mark_the_node_fails_and_says_why(
    api: TestClient, server: int
) -> None:
    """At the defaults all stored outputs of an execution together are 1 Mi characters, and the run keeps as much whole in memory. A value of 900 KiB
    and a later one of 200 KiB pass both: the run lets the first go from memory and the store removes its output (the oldest first). Before card #645
    the Sink posted the first 4 KiB with ``[output truncated]`` as if it were the value; now it fails and names the node, why and the setting."""
    task, run = _run_to(
        api,
        "failed",
        ("code", "Producer", _producer(900 * KIB)),
        ("code", "Later", _producer(200 * KIB, "y")),
        ("http", "Sink", _sink(server, "${node.Producer.output}")),
    )
    assert _posted() == [], "no mark was handed on as the value"
    sink = _step(api, task, str(run["execution_id"]), "Sink")
    assert sink["outcome"] == "fail"
    assert (
        'the whole output of node "Producer" is not kept any more: the stored outputs of this execution are limited and it was removed to make room '
        "for later ones (Settings > Personal > Data storage, Longest stored output of an execution)"
    ) in sink["reason"]


def test_after_a_question_an_output_the_user_s_lower_limit_cut_is_not_read_as_the_value(
    api: TestClient, server: int
) -> None:
    """The user's lower *Longest stored output of a step* (256 Ki characters) cuts a value of 300 KiB when it is stored. While the run lasts the
    reference reads the whole value from memory; the run after a question reads it from the step, which holds the cut head: before card #645 the
    Sink posted that head with its mark as the value, now it fails and names the setting."""
    assert (
        api.put("/api/settings/personal", json={"storage_step_output_kib": 256}).status_code == 200
    )
    task, second = _ask_and_go_on(
        api,
        ("code", "Producer", _producer(300 * KIB)),
        ("artifact", "Ask", {"operation": "Ask the user", "text": "Go on?"}),
        ("http", "Sink", _sink(server, "${node.Producer.output}")),
    )
    assert _posted() == [], "the cut head was not handed on as the value"
    sink = _step(api, task, str(second["execution_id"]), "Sink")
    assert (
        'the whole output of node "Producer" is not kept any more: it was stored cut at the longest stored output of a step '
        "(Settings > Personal > Data storage, Longest stored output of a step)"
    ) in sink["reason"]


def _evicted() -> RunView:
    """A run that let the whole output of ``N0`` go from memory (five outputs of a quarter of the bound) and has no execution to read it back from."""
    context = RunContext()
    size = FULL_OUTPUT_LIMIT_CHARS // 4 + 1
    for i in range(5):
        context.record(
            {"id": f"n{i}", "name": f"N{i}", "kind": "code"},
            NodeResult("pass", output=chr(ord("a") + i) * size),
            "pass",
        )
    assert context.output_gone(context.nodes["N0"]) == GONE_FROM_MEMORY
    assert context.output_gone(context.nodes["N4"]) is None
    graph = {
        "name": "Load",
        "nodes": [{"id": f"n{i}", "kind": "code", "name": f"N{i}", "config": {}} for i in range(5)],
    }
    return RunView(context, NodeIndex.of_graphs([graph]))


def test_a_reference_inside_a_longer_text_to_an_output_whole_nowhere_fails() -> None:
    """Before card #645 the text held the first 4 KiB of ``N0`` and ``[output truncated]``."""
    view = _evicted()
    with pytest.raises(
        ContextError,
        match=r'the whole output of node "N0" is not kept any more: the run let go of it to stay within the whole values it keeps',
    ):
        view.render("Summary: ${node.N0.output} (end)")
    assert view.render("${node.N4.output}") == "e" * (FULL_OUTPUT_LIMIT_CHARS // 4 + 1)


def test_a_mapping_of_inputs_to_an_output_whole_nowhere_fails_naming_the_input() -> None:
    """The mapping of an action, a called pipeline and a guard (ADR-177) is bound by ``bind_inputs``: a failed binding fails the placement, and a
    guard's fallback applies to it as to any failed binding."""
    place = {"kind": "action", "config": {"input_values": {"text": "${node.N0.output}"}}}
    declared = [{"name": "text", "type": "text", "required": True}]
    with pytest.raises(
        ContextError, match=r"input 'text': .*the whole output of node .N0. is not kept any more"
    ):
        bind_inputs(place, "Report", declared, _evicted())


# ── (b) a question or a handover: the run that goes on reads the whole value ──


@SIZES
@pytest.mark.parametrize("free_text", [False, True], ids=["handover of a guard", "Ask the user"])
def test_the_run_after_a_question_or_a_handover_reads_the_whole_value_by_reference(
    api: TestClient, server: int, value_kib: int, chars: int, free_text: bool
) -> None:
    """The result is larger than a block carries (``resume.ENTRY_MAX_CHARS``), so it goes by reference and the new run puts it back from the step of the
    first execution: whole now, cut at 256 Ki characters before. The data of a node comes back whole too (it always did)."""
    _size(api, value_kib)
    # the Keeper's output (its result line) is stored too: small enough that the outputs of the execution hold the Producer's whole
    data_chars = 20 * KIB
    data_line = json.dumps({"ok": True, "data": {"text": "d" * data_chars}})
    keeper = _code(
        f"print({data_line!r})", "python"
    )  # a node whose data is long and whose output is the result line
    nodes: list[tuple[str, str, dict[str, Any]]] = [
        ("code", "Producer", _producer(chars)),
        ("code", "Keeper", keeper),
    ]
    if free_text:
        nodes.append(("artifact", "Ask", {"operation": "Ask the user", "text": "Go on?"}))
    nodes += [
        ("http", "Sink", _sink(server, "${node.Producer.output}")),
        ("http", "Data", _sink(server, "${node.Keeper.data.text}")),
    ]
    pipeline = build_pipeline(api, stages=1)
    action = _chain(api, *nodes)
    link(api, pipeline, pipeline["stages"][0][1], action)
    if not free_text:  # the guard stops the run after the Keeper and asks whether to go on
        keeper_node = action["nodes_made"][1]
        guard = _handover_guard(api)
        assert _attach_to(api, guard, action, "node", keeper_node["id"]).status_code == 201
    task = make_task(api, "Size")
    assert _start(api, task, pipeline).status_code == 201
    first = wait_for_run(api, task, "done" if free_text else "stopped", timeout=60)
    assert _posted() == [], "nothing was posted before the question"
    (question,) = _questions(api, task)
    body = {"text": "go"} if free_text else {"decision": "approve"}
    assert _answer(api, task, question, **body).status_code == 201
    second = wait_for_run(
        api, task, "done", lambda r: r["execution_id"] != first["execution_id"], timeout=60
    )
    assert second["execution_id"] != first["execution_id"]
    assert _posted() == [b"x" * chars, b"d" * data_chars], (
        "the new run read the whole output and the whole data of the carried results"
    )


# ── (c) the run let the value go from memory: it is read whole from the step ──


def test_a_value_the_run_let_go_of_from_memory_is_read_whole_from_its_step(
    api: TestClient, server: int
) -> None:
    """The whole values a run keeps beside its context are bounded (a whole value and 64 KiB, oldest first). Four lists whose data the context sheds
    push the Producer's whole output out of memory; its step keeps it, and the engine puts it back before the Sink reads it. Without the put-back the
    Sink reads ``[output removed: the context is limited]``; before card #645 the output was cut at 256 Ki characters already when it was recorded."""
    lists = [
        ("split_list", f"List {n}", {"source": letter * 50_000, "on_failure": "error_output"})
        for n, letter in enumerate("abcd", start=1)
    ]
    _run(
        api,
        ("code", "Producer", _producer(900 * KIB)),
        *lists,
        ("http", "Sink", _sink(server, "${node.Producer.output}")),
    )
    assert _posted() == [b"x" * 900 * KIB]


def test_data_the_run_let_go_of_from_memory_is_read_whole_from_its_step(
    api: TestClient, server: int
) -> None:
    """The data the context shed is kept beside it in the same bound: 22 lists of 50,000 characters pass it, so the data of the first is let go of.
    Its step keeps it whole, and the engine puts it back before the Sink reads ``.data.items.0``. Without the put-back (before card #645) the Sink fails:
    no data."""
    lists = [
        (
            "split_list",
            f"List {n}",
            {"source": chr(ord("a") + n % 26) * 50_000, "on_failure": "error_output"},
        )
        for n in range(22)
    ]
    _run(api, *lists, ("http", "Sink", _sink(server, "${node.List_0.data.items.0}")))
    assert _posted() == [b"a" * 50_000]


# ── (d) a restart: a run that goes on from its stored context ─────────


def test_a_context_read_back_after_a_restart_gets_the_whole_value_from_the_step(
    api: TestClient, migrated_settings: Settings
) -> None:
    """A run that waited for the weighted quota survives a restart and goes on from its stored context: the engine reads it back and puts the whole
    outputs back from the steps (``RunEngine._execute``, ``_restore_whole_outputs``). That is done here on the context of a finished run."""
    task, run = _run(api, ("code", "Producer", _producer(900 * KIB)))
    execution_id = str(run["execution_id"])
    stored = api.get(f"/api/tasks/{task['id']}/executions/{execution_id}").json()["context"]
    context = RunContext.loads(json.dumps(stored))
    entry = context.nodes["Producer"]
    assert entry["truncated"] is True and len(entry["output"]) < 5000, (
        "the stored context holds the head"
    )

    async def restore() -> None:
        async with db_session_context(migrated_settings) as session:
            await _restore_whole_outputs(session, execution_id, context)

    asyncio.run(restore())
    assert context.whole_output(entry) == "x" * 900 * KIB


# ── WP7: a mock may be as large as a whole value ──────────────────────


@pytest.mark.parametrize(
    ("value_kib", "chars"),
    [(960, 100_000), (960, 960 * KIB), (1024, 1024 * KIB)],
    ids=["a content text", "a whole value at the default size", "a whole value at 1024 KiB"],
)
def test_a_mock_may_hold_a_whole_value_and_a_dry_run_hands_it_over_whole(
    api: TestClient, value_kib: int, chars: int
) -> None:
    _size(api, value_kib)
    pipeline = build_pipeline(api, stages=1)
    action = _chain(api, ("code", "Producer", _code("echo real")))
    link(api, pipeline, pipeline["stages"][0][1], action)
    producer = action["nodes_made"][0]
    stand_in = {"enabled": True, "outcome": "pass", "output": "m" * chars, "data": {}}
    assert _set_mock(api, action, producer, stand_in).status_code == 200
    task = make_task(api, "Dry")
    _dry(api, pipeline, task)
    run = wait_for_run(api, task, "done", timeout=30)
    step = _step(api, task, str(run["execution_id"]), "Producer")
    assert step["output"] == "m" * chars and step["data"]["mock"] is True


def test_a_mock_larger_than_a_whole_value_is_refused_naming_the_setting(api: TestClient) -> None:
    pipeline = build_pipeline(api, stages=1)
    action = _chain(api, ("code", "Producer", _code("echo real")))
    link(api, pipeline, pipeline["stages"][0][1], action)
    producer = action["nodes_made"][0]
    most = size_limits.RunLimits().full_output_chars
    too_large = {"enabled": True, "outcome": "pass", "output": "m" * (most + 1), "data": {}}
    refused = _set_mock(api, action, producer, too_large)
    assert refused.status_code == 422
    assert (
        "A mock may hold at most 1024 KiB (it holds 1025 KiB): the output, the reason and the data together, a whole value and 64 KiB "
        "(Settings > Personal > Execution > Size of a value kept whole)"
    ) in refused.text
    _size(api, 1024)  # a larger size of a value takes it
    assert _set_mock(api, action, producer, too_large).status_code == 200
    assert mock.max_mock_bytes() == mock.MAX_MOCK_BYTES, "outside a request: the default size"
