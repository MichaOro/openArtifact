"""The Workbench node in whole runs (card #241, ADR-123): the acceptance scenarios 1 to 4 and 6, the dry run and the check before publishing.
A Code node's job is stood in for by ``ScriptedRuntime`` (the tests of the engine have no runner)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select

from openartifact.models import Execution, WorkbenchFile
from tests.helpers import make_task, post, wait_for_run
from tests.script_support import ScriptedRuntime, chain, script_outcome, use_runtime

Config = dict[str, Any] | Callable[[list[dict[str, Any]]], dict[str, Any]]


def _files(client: TestClient) -> list[tuple[str, str]]:
    """``(path, text)`` of every file of the Workbench, by path."""
    from openartifact.engine.run_files import unpack

    async def read() -> list[tuple[str, str]]:
        async with client.app.state.engine._session() as session:  # type: ignore[attr-defined]
            rows = (
                await session.execute(select(WorkbenchFile).order_by(WorkbenchFile.path))
            ).scalars()
            return [(r.path, unpack(r.content, r.size, r.sha256)) for r in rows]

    return client.portal.call(read)  # type: ignore[union-attr]


def _writes(
    client: TestClient,
    steps: list[tuple[str, Config]],
    files: list[dict[str, str]],
    output: str | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """A pipeline whose first step is a Code node that returns ``files``, followed by ``steps``; returns the pipeline and the nodes."""
    runtime = ScriptedRuntime()
    use_runtime(client, runtime)
    pipeline, _, nodes = chain(client, [("script", {"code": "result = {}"}), *steps])
    result: dict[str, Any] = {"files": files}
    if output is not None:
        result["output"] = output
    runtime.answers[nodes[0]["id"]] = script_outcome(result)
    return pipeline, nodes


def _start(
    client: TestClient, task: dict[str, Any], pipeline: dict[str, Any], **extra: Any
) -> None:
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"], **extra)


def _step(run: dict[str, Any], node: dict[str, Any]) -> dict[str, Any]:
    return next(r for r in run["node_results"] if r["node_id"] == node["id"])


def _add(name: str, source: str) -> tuple[str, Config]:
    return "workbench", {"operation": "Add", "file_name": name, "source": source}


HELLO = [{"path": "hello.txt", "content": "Hello World"}]


def _from_code(made: list[dict[str, Any]]) -> str:
    return f"${{node:{made[0]['id']}.file:hello.txt}}"


# ── 1: a Code node makes hello.txt, the Workbench node keeps it ───────


def test_scenario_1_a_file_of_a_code_node_is_kept_and_outlives_the_execution(
    client: TestClient,
) -> None:
    pipeline, nodes = _writes(
        client,
        [
            (
                "workbench",
                lambda made: {
                    "operation": "Add",
                    "file_name": "hello.txt",
                    "source": _from_code(made),
                },
            )
        ],
        HELLO,
    )
    task = make_task(client)
    _start(client, task, pipeline)
    run = wait_for_run(client, task, "done")
    step = _step(run, nodes[1])
    assert (step["outcome"], step["output"]) == ("pass", "Kept hello.txt (11 bytes)")
    assert step["data"] == {
        "path": "hello.txt",
        "requested": "hello.txt",
        "size": 11,
        "renamed": False,
        "replaced": False,
    }
    assert step["reason"] in (None, "")
    assert _files(client) == [("hello.txt", "Hello World")], (
        "the execution is done and the file is still there"
    )
    shown = client.get(f"/api/tasks/{task['id']}/workbench").json()
    [group] = shown["executions"]
    assert group["number"] == 1 and group["status"] == "done"
    [listed] = group["files"]
    assert (listed["path"], listed["size"], listed["format"], listed["node"]) == (
        "hello.txt",
        11,
        "txt",
        nodes[1]["name"],
    )
    opened = client.get(f"/api/tasks/{task['id']}/workbench/{listed['id']}").json()
    assert (opened["text"], opened["untrusted"]) == ("Hello World", True)


# ── 2: the same name again ────────────────────────────────────────────


def test_scenario_2_a_second_run_with_the_same_name_keeps_both_and_says_the_new_name(
    client: TestClient,
) -> None:
    pipeline, nodes = _writes(
        client,
        [
            (
                "workbench",
                lambda made: {
                    "operation": "Add",
                    "file_name": "hello.txt",
                    "source": _from_code(made),
                },
            )
        ],
        HELLO,
    )
    task = make_task(client)
    _start(client, task, pipeline)
    wait_for_run(client, task, "done")
    first = client.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]["id"]
    _start(client, task, pipeline)
    run = wait_for_run(client, task, "done", where=lambda r: r["execution_id"] != first)
    step = _step(run, nodes[1])
    assert step["outcome"] == "pass", step
    assert (
        step["reason"]
        == "Note: 'hello.txt' is taken in the Workbench, so the file was kept as 'hello-1.txt'"
    )
    assert step["data"]["path"] == "hello-1.txt" and step["data"]["renamed"] is True
    assert step["data"]["requested"] == "hello.txt"
    assert _files(client) == [("hello-1.txt", "Hello World"), ("hello.txt", "Hello World")]
    groups = client.get(f"/api/tasks/{task['id']}/workbench").json()["executions"]
    assert [(g["number"], [f["path"] for f in g["files"]]) for g in groups] == [
        (2, ["hello-1.txt"]),
        (1, ["hello.txt"]),
    ], "each file stands under the execution that wrote it, the newest first"


def test_scenario_2_two_adds_of_one_name_in_one_run_and_overwrite_on(client: TestClient) -> None:
    pipeline, nodes = _writes(
        client,
        [
            _add("hello.txt", "first"),
            _add("hello.txt", "second"),
            (
                "workbench",
                {
                    "operation": "Add",
                    "file_name": "hello.txt",
                    "source": "third",
                    "overwrite": True,
                },
            ),
        ],
        HELLO,
    )
    task = make_task(client)
    _start(client, task, pipeline)
    run = wait_for_run(client, task, "done")
    assert _step(run, nodes[1])["data"]["path"] == "hello.txt"
    assert _step(run, nodes[2])["data"]["path"] == "hello-1.txt"
    last = _step(run, nodes[3])
    assert (last["data"]["path"], last["data"]["replaced"], last["data"]["renamed"]) == (
        "hello.txt",
        True,
        False,
    )
    assert last["output"] == "Replaced hello.txt (5 bytes)"
    assert _files(client) == [("hello-1.txt", "second"), ("hello.txt", "third")]


# ── 3: list, pick, read, use ──────────────────────────────────────────


def test_scenario_3_the_list_is_a_real_list_a_read_hands_the_file_to_a_later_node(
    client: TestClient,
) -> None:
    pipeline, nodes = _writes(
        client,
        [
            _add("hello.txt", "Hello World"),
            _add("notes/two.md", "# Two"),
            ("workbench", {"operation": "List"}),
            (
                "set",
                lambda made: {
                    "fields": f"var.pick = ${{node:{made[3]['id']}.data.files.1.path}}\n"
                    f"var.count = ${{node:{made[3]['id']}.data.files.length}}"
                },
            ),
            ("workbench", {"operation": "Read", "file_name": "${var.pick}"}),
            (
                "set",
                lambda made: {"fields": f"var.text = ${{node:{made[5]['id']}.file:notes/two.md}}"},
            ),
        ],
        HELLO,
    )
    task = make_task(client)
    _start(client, task, pipeline)
    run = wait_for_run(client, task, "done")
    listed = _step(run, nodes[3])
    files = listed["data"]["files"]
    assert listed["data"]["count"] == 2 and listed["output"] == "2 files"
    assert [f["path"] for f in files] == ["hello.txt", "notes/two.md"]
    assert all(set(f) == {"path", "size", "format", "written", "modified"} for f in files)
    assert (files[1]["size"], files[1]["format"]) == (5, "md")
    assert "# Two" not in str(listed), "the list has metadata, never content"
    read = _step(run, nodes[5])
    assert (read["outcome"], read["output"]) == ("pass", "Read notes/two.md (5 bytes)")
    assert read["data"]["path"] == "notes/two.md"
    detail = client.get(f"/api/tasks/{task['id']}/executions/{run['execution_id']}").json()
    assert detail["context"]["vars"]["pick"] == "notes/two.md"
    assert detail["context"]["vars"]["count"] == "2"
    assert detail["context"]["vars"]["text"] == "# Two", (
        "the file of a Read is used like the file of a Code node"
    )


def test_a_read_of_a_name_that_is_not_there_fails_as_not_found_and_names_what_is(
    client: TestClient,
) -> None:
    pipeline, nodes = _writes(
        client,
        [_add("a.txt", "x"), ("workbench", {"operation": "Read", "file_name": "b.txt"})],
        HELLO,
    )
    task = make_task(client)
    _start(client, task, pipeline)
    run = wait_for_run(client, task, "failed")
    step = _step(run, nodes[2])
    assert (step["outcome"], step["error_kind"]) == ("fail", "not_found")
    assert step["reason"] == "There is no file 'b.txt' in the Workbench (it has: a.txt)"


def test_a_list_of_more_files_than_the_list_limit_fails_as_limit_reached(
    client: TestClient,
) -> None:
    pipeline, nodes = _writes(
        client,
        [_add("a.txt", "1"), _add("b.txt", "2"), ("workbench", {"operation": "List"})],
        HELLO,
    )
    assert client.put("/api/settings/run-limits", json={"list_max_items": 1}).status_code == 200
    task = make_task(client)
    _start(client, task, pipeline)
    run = wait_for_run(client, task, "failed")
    step = _step(run, nodes[3])
    assert (step["outcome"], step["error_kind"]) == ("fail", "limit_reached")
    assert step["reason"] == (
        "The Workbench has 2 files; a list may have at most 1 items (Settings > Personal > Execution). "
        "Remove files or raise the limit"
    )


# ── 4: remove ─────────────────────────────────────────────────────────


def test_scenario_4_remove_deletes_the_file_and_the_view_shows_it(client: TestClient) -> None:
    pipeline, nodes = _writes(
        client,
        [
            _add("hello.txt", "x"),
            _add("keep.txt", "y"),
            ("workbench", {"operation": "Remove", "file_name": "HELLO.txt"}),
        ],
        HELLO,
    )
    task = make_task(client)
    _start(client, task, pipeline)
    run = wait_for_run(client, task, "done")
    step = _step(run, nodes[3])
    assert (step["output"], step["data"]) == ("Removed hello.txt", {"path": "hello.txt"})
    assert _files(client) == [("keep.txt", "y")]
    [group] = client.get(f"/api/tasks/{task['id']}/workbench").json()["executions"]
    assert [f["path"] for f in group["files"]] == ["keep.txt"]


# ── 6: refusals and the limits of Personal settings ───────────────────


def test_scenario_6_a_file_over_the_limit_and_a_path_that_is_not_allowed_are_refused_with_the_rule(
    client: TestClient,
) -> None:
    big = "x" * 2048
    pipeline, nodes = _writes(client, [_add("big.txt", big)], HELLO)
    assert (
        client.put("/api/settings/run-limits", json={"workbench_max_file_kib": 1}).status_code
        == 200
    )
    task = make_task(client)
    _start(client, task, pipeline)
    run = wait_for_run(client, task, "failed")
    step = _step(run, nodes[1])
    assert (step["outcome"], step["error_kind"]) == ("fail", "limit_reached")
    assert step["reason"] == (
        "'big.txt' is 2048 bytes; one file may be at most 1024 bytes (Settings > Personal > Execution)"
    )
    assert _files(client) == []
    # the limit is changed: it holds for the runs that start afterwards, a run that began keeps its own
    assert (
        client.put("/api/settings/run-limits", json={"workbench_max_file_kib": 4}).status_code
        == 200
    )
    failed_id = run["execution_id"]
    _start(client, task, pipeline)
    wait_for_run(client, task, "done", where=lambda r: r["execution_id"] != failed_id)
    assert _files(client) == [("big.txt", big)]


def test_a_path_that_is_not_allowed_fails_the_node_as_invalid_input(client: TestClient) -> None:
    # the name comes from a variable the run sets, so the check before publishing cannot see it: the run refuses it
    pipeline, nodes = _writes(
        client,
        [("set", {"fields": "var.where = .."}), _add("${var.where}", "x")],
        HELLO,
    )
    task = make_task(client)
    _start(client, task, pipeline)
    run = wait_for_run(client, task, "failed")
    step = _step(run, nodes[2])
    assert (step["outcome"], step["error_kind"]) == ("fail", "invalid_input")
    assert step["reason"] is not None and step["reason"].startswith("The file name is not allowed:")
    assert "empty, '.' or '..' part" in step["reason"]
    assert _files(client) == []


def test_a_slash_of_a_value_is_replaced_so_that_the_value_cannot_climb_out(
    client: TestClient,
) -> None:
    # card #448 follow-up: a value never makes a folder or a '..'; the name is made safe and the step says so
    pipeline, nodes = _writes(
        client,
        [("set", {"fields": "var.where = ../escape.txt"}), _add("${var.where}", "x")],
        HELLO,
    )
    task = make_task(client)
    _start(client, task, pipeline)
    run = wait_for_run(client, task, "done")
    step = _step(run, nodes[2])
    assert step["data"]["path"] == ".._escape.txt"
    assert step["reason"] == (
        "Note: 1 character of the file name replaced by _ (only letters, digits, . _ - and space are allowed)"
    )
    assert _files(client) == [(".._escape.txt", "x")]


def test_text_only_a_value_that_is_not_text_never_reaches_the_workbench(client: TestClient) -> None:
    # the settings of a node refuse a NUL when they are saved; one that a node's output carries into the run is refused here
    pipeline, nodes = _writes(
        client,
        [
            (
                "workbench",
                lambda made: {
                    "operation": "Add",
                    "file_name": "a.txt",
                    "source": f"${{node:{made[0]['id']}.output}}",
                },
            )
        ],
        HELLO,
        output="a\x00b",
    )
    task = make_task(client)
    _start(client, task, pipeline)
    run = wait_for_run(client, task, "failed")
    step = _step(run, nodes[1])
    assert step["error_kind"] == "invalid_input"
    assert (
        step["reason"]
        == "The content of 'a.txt' holds a NUL character: it is not text, and the Workbench keeps text files only"
    )


def test_an_operation_without_its_name_or_content_says_which_is_missing(client: TestClient) -> None:
    pipeline, nodes = _writes(
        client, [("workbench", {"operation": "Add", "file_name": "a.txt", "source": " "})], HELLO
    )
    task = make_task(client)
    _start(client, task, pipeline)
    run = wait_for_run(client, task, "failed")
    assert _step(run, nodes[1])["reason"] == "No content is set: say which text to keep"


# ── the limits are frozen with the execution ──────────────────────────


def test_an_execution_keeps_the_workbench_limits_it_started_with(client: TestClient) -> None:
    pipeline, _ = _writes(client, [_add("a.txt", "x" * 100)], HELLO)
    client.put(
        "/api/settings/run-limits", json={"workbench_max_file_kib": 7, "workbench_max_files": 3}
    )
    task = make_task(client)
    _start(client, task, pipeline)
    run = wait_for_run(client, task, "done")

    async def frozen() -> dict[str, int]:
        async with client.app.state.engine._session() as session:  # type: ignore[attr-defined]
            raw = await session.scalar(
                select(Execution.snapshot).where(Execution.id == run["execution_id"])
            )
            return dict(json.loads(raw)["limits"])

    limits = client.portal.call(frozen)  # type: ignore[union-attr]
    assert (
        limits["workbench_max_files"],
        limits["workbench_max_file_kib"],
        limits["workbench_max_total_kib"],
    ) == (3, 7, 5120)


# ── a dry run and the check before publishing ─────────────────────────


def test_a_dry_run_skips_add_and_remove_and_says_what_it_would_have_done(
    client: TestClient,
) -> None:
    pipeline, nodes = _writes(
        client,
        [_add("a.txt", "text"), ("workbench", {"operation": "Remove", "file_name": "a.txt"})],
        HELLO,
    )
    task = make_task(client)
    _start(client, task, pipeline, dry_run=True)
    run = wait_for_run(client, task, "done")
    add, remove = _step(run, nodes[1]), _step(run, nodes[2])
    assert (
        add["reason"]
        == "Dry run: would have kept the file 'a.txt' of 4 bytes in the Workbench of this card (under a new name if it is taken)"
    )
    assert (
        remove["reason"]
        == "Dry run: would have removed the file 'a.txt' from the Workbench of this card"
    )
    assert _files(client) == []


async def test_a_list_of_files_over_32_kib_is_whole_up_to_what_a_run_keeps() -> None:
    """ADR-142, second pass: the list of a Workbench was held to 32 KiB, which 100 files with long names pass; it is the limit of every list now."""
    from openartifact.engine.context import WHOLE_VALUE_LIMIT_BYTES, RunView
    from openartifact.engine.workbench_runner import LIST_MAX_BYTES, _list

    assert LIST_MAX_BYTES == WHOLE_VALUE_LIMIT_BYTES

    class Listed:
        def __init__(self, name: str) -> None:
            self.name = name

        def to_data(self) -> dict[str, Any]:
            return {"path": self.name, "size": 10, "format": "text", "node": "Writer"}

    class Fake:
        def __init__(self, count: int) -> None:
            self.count = count

        async def listing(self, task_id: str) -> list[Any]:
            return [Listed(f"{n:03d}-" + "ü" * 200) for n in range(self.count)]

    view = RunView(list_max_items=1000)
    result = await _list(view, Fake(150))  # type: ignore[arg-type]
    assert result.outcome == "pass" and result.data is not None
    assert result.data["count"] == 150 and len(str(result.data["files"])) > 32 * 1024
