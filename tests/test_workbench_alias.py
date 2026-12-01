"""*Hand over as* of the Workbench Read (card #249, ADR-123): a file with a changing name reaches a later node under a fixed one.

The settings and the rules of the name, the files a Read hands over, the check before publishing, the two hints of the messages and the whole
run of the card: For Each over the Workbench -> Read (Hand over as ``current``) -> Code -> Add (Overwrite) -> Next item. The Code node of that run
is run by the real host of the script (``HostRuntime``), so what the script finds in ``context`` and in ``in/`` is what a script finds."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.engine.workbench import WorkbenchError, check_name
from openartifact.engine.workbench_runner import _alias
from openartifact.runtime import file_paths
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    link,
    make_task,
    node,
    post,
    wait_for_run,
)
from tests.script_support import HostRuntime, use_runtime
from tests.test_history_global import _db
from tests.test_list_nodes import _check, _empty
from tests.test_workbench_runs import HELLO, _add, _files, _start, _step, _writes

NAMES = {"a.txt": "one", "notes/b.md": "two", "c.txt": "three"}


# ── the rules of the name ─────────────────────────────────────────────


def test_the_alias_is_a_file_name_by_the_rules_of_every_file_name() -> None:
    assert _alias("current", "a.txt") == "current"
    assert _alias("in/cur rent.md", "a.txt") == "in/cur rent.md"
    assert _alias("", "a.txt") is None, "no alias: the file stays under its own name only"
    assert _alias("a.txt", "a.txt") is None, "the file's own name is not handed over twice"
    with pytest.raises(WorkbenchError, match=r"empty, '\.' or '\.\.' part"):
        _alias("../x", "a.txt")
    with pytest.raises(WorkbenchError, match=r"is absolute"):
        _alias("/etc/x", "a.txt")
    with pytest.raises(WorkbenchError, match=r"fixed name: write it out, without a \$\{"):
        _alias("${loop.item.path}", "a.txt")
    with pytest.raises(WorkbenchError, match=r"is used twice \(case does not tell paths apart\)"):
        _alias("A.TXT", "a.txt")


def test_a_name_that_looks_like_a_whole_item_gets_the_hint_with_the_reason() -> None:
    item = '{"path": "a.txt", "size": 3}'
    with pytest.raises(file_paths.FilePathError) as refused:
        file_paths.check_path(item)
    message = str(refused.value)
    assert "holds a character that is not allowed" in message or "part" in message
    assert message.endswith("Did you mean ${loop.item.path}?")
    with pytest.raises(WorkbenchError) as named:
        check_name(item)
    assert str(named.value).startswith("The file name is not allowed: ")
    assert str(named.value).endswith("Did you mean ${loop.item.path}?")
    with pytest.raises(file_paths.FilePathError) as plain:
        file_paths.check_path("a:b")
    assert "Did you mean" not in str(plain.value), "an ordinary bad name has no hint"
    with pytest.raises(file_paths.FilePathError) as other:
        file_paths.check_path('{"size": 3}')
    assert "Did you mean" not in str(other.value), "an object without a path has no hint"


# ── the setting ───────────────────────────────────────────────────────


def _bench(client: TestClient, **config: Any) -> Any:
    action, _trigger, _output = _empty(client, "Bench")
    return client.post(
        f"{graph_url(action)}/nodes", json={"kind": "workbench", "name": "Bench", "config": config}
    )


@pytest.mark.parametrize(
    ("alias", "reason"),
    [
        ("../x", "The name is not allowed: The path '../x' has an empty, '.' or '..' part"),
        ("/abs", "The name is not allowed: The path '/abs' is absolute"),
        ("${loop.item.path}", "The name is fixed: write it out (for example current)"),
        ("${secret:KEY}", "a secret is not a value of the run"),
    ],
)
def test_an_invalid_alias_is_refused_at_save_time_with_the_reason(
    client: TestClient, alias: str, reason: str
) -> None:
    refused = _bench(client, operation="Read", file_name="a.txt", hand_over_as=alias)
    assert refused.status_code == 422, refused.text
    assert reason in refused.text


def test_a_good_alias_is_saved(client: TestClient) -> None:
    saved = _bench(client, operation="Read", file_name="a.txt", hand_over_as="current")
    assert saved.status_code in (200, 201), saved.text
    assert saved.json()["config"]["hand_over_as"] == "current"


# ── the Read ──────────────────────────────────────────────────────────


def _read_pipeline(client: TestClient, alias: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    config = {"operation": "Read", "file_name": "hello.txt"}
    if alias:
        config["hand_over_as"] = alias
    return _writes(
        client,
        [
            _add("hello.txt", "Hello World"),
            ("workbench", config),
            (
                "set",
                lambda made: {
                    "fields": f"var.own = ${{node:{made[2]['id']}.file:hello.txt}}\n"
                    f"var.fixed = ${{node:{made[2]['id']}.file:{alias or 'hello.txt'}}}"
                },
            ),
        ],
        HELLO,
    )


def test_a_read_with_hand_over_as_hands_the_file_over_under_both_names(client: TestClient) -> None:
    pipeline, nodes = _read_pipeline(client, "current")
    task = make_task(client)
    _start(client, task, pipeline)
    run = wait_for_run(client, task, "done")
    read = _step(run, nodes[2])
    assert read["output"] == "Read hello.txt (11 bytes), handed over as current"
    assert read["data"]["path"] == "hello.txt", "data.path stays the real name"
    assert [f["path"] for f in read["data"]["files"]] == ["hello.txt"]
    detail = client.get(f"/api/tasks/{task['id']}/executions/{run['execution_id']}").json()
    assert detail["context"]["vars"]["own"] == "Hello World"
    assert detail["context"]["vars"]["fixed"] == "Hello World"


def test_a_read_without_the_setting_is_as_before_and_the_fixed_name_finds_nothing(
    client: TestClient,
) -> None:
    pipeline, nodes = _read_pipeline(client, "")
    task = make_task(client)
    _start(client, task, pipeline)
    run = wait_for_run(client, task, "done")
    read = _step(run, nodes[2])
    assert read["output"] == "Read hello.txt (11 bytes)"
    assert read["data"]["path"] == "hello.txt"
    # a reference to the name `current` finds only the file under its own name, and says how to hand it over
    pipeline, nodes = _writes(
        client,
        [
            _add("hello.txt", "Hello World"),
            ("workbench", {"operation": "Read", "file_name": "hello.txt"}),
            ("set", lambda made: {"fields": f"var.x = ${{node:{made[2]['id']}.file:current}}"}),
        ],
        HELLO,
    )
    task = make_task(client)
    _start(client, task, pipeline)
    failed = wait_for_run(client, task, "failed")
    step = _step(failed, nodes[3])
    assert 'returned no file "current" (it returned: hello.txt)' in step["reason"]
    assert step["reason"].endswith(
        ". Hand over under a fixed name with 'Hand over as' (Workbench Read)"
    )


def test_the_hint_to_hand_over_is_not_given_for_a_code_node(
    client: TestClient,
) -> None:
    # a Code node that returned one file: the plain message, no hint (the hint is for a Workbench Read)
    pipeline, nodes = _writes(
        client,
        [("set", lambda made: {"fields": f"var.x = ${{node:{made[0]['id']}.file:nope.txt}}"})],
        [{"path": "only.txt", "content": "x"}],
    )
    task = make_task(client)
    _start(client, task, pipeline)
    failed = wait_for_run(client, task, "failed")
    step = _step(failed, nodes[1])
    assert step["reason"].endswith("(it returned: only.txt)"), "a Code node gets no hint"
    assert "Hand over" not in step["reason"]


# ── the check before publishing ───────────────────────────────────────


def _reading(
    client: TestClient, reader_ref: str, **config: Any
) -> tuple[dict[str, Any], dict[str, Any]]:
    """An action ``Trigger -> Bench (Read, config) -> Reader (comment with ``reader_ref``) -> Output``; ``{id}`` in the reference is the Read."""
    action, trigger, output = _empty(client, "Reading")
    bench = node(client, action, "workbench", name="Bench", config={"operation": "Read", **config})
    reader = node(
        client,
        action,
        "artifact",
        name="Reader",
        config={"operation": "Add comment", "text": reader_ref.format(id=bench["id"])},
    )
    connect(client, action, trigger, "out", bench, "in")
    connect(client, action, bench, "pass", reader, "in")
    connect(client, action, reader, "pass", output, "pass")
    return action, bench


def _codes(client: TestClient, action: dict[str, Any]) -> list[tuple[str, str]]:
    return [(f["level"], f["code"]) for f in _check(client, action)]


def test_the_check_accepts_the_fixed_name_and_the_own_name_of_a_read(client: TestClient) -> None:
    action, _ = _reading(
        client, "${{node:{id}.file:current}}", file_name="a.txt", hand_over_as="current"
    )
    assert _codes(client, action) == []
    action, _ = _reading(
        client, "${{node:{id}.file:a.txt}}", file_name="a.txt", hand_over_as="current"
    )
    assert _codes(client, action) == []
    action, _ = _reading(client, "${{node:{id}.file:a.txt}}", file_name="a.txt")
    assert _codes(client, action) == [], "a Read without the setting hands its file over as before"


def test_the_check_reports_a_file_nobody_hands_over_and_says_what_is_handed_over(
    client: TestClient,
) -> None:
    action, _ = _reading(
        client, "${{node:{id}.file:other}}", file_name="a.txt", hand_over_as="current"
    )
    [found] = [f for f in _check(client, action) if f["code"] == "file_not_handed"]
    assert found["level"] == "error" and found["node_name"] == "Reader"
    assert (
        "'Bench' does not hand over a file 'other' (it hands over: 'a.txt', 'current')"
        in found["message"]
    )
    action, _ = _reading(client, "${{node:{id}.file:current}}", file_name="a.txt")
    [found] = [f for f in _check(client, action) if f["code"] == "file_not_handed"]
    assert "(it hands over: 'a.txt')" in found["message"]


def test_a_read_with_a_changing_name_hands_over_only_its_fixed_name_for_certain(
    client: TestClient,
) -> None:
    action, _ = _reading(
        client,
        "${{node:{id}.file:current}}",
        file_name="${var.which}",
        hand_over_as="current",
    )
    codes = [code for _, code in _codes(client, action)]
    assert "file_not_handed" not in codes and "file_name_varies" not in codes
    action, _ = _reading(client, "${{node:{id}.file:x.txt}}", file_name="${card.title}")
    [found] = [f for f in _check(client, action) if f["code"] == "file_name_varies"]
    assert found["level"] == "warning"
    assert "changes with the run" in found["message"]
    assert "none (set 'Hand over as')" in found["message"]


def test_the_check_says_that_only_a_read_hands_a_file_over(client: TestClient) -> None:
    action, trigger, output = _empty(client, "Listing")
    bench = node(client, action, "workbench", name="Bench", config={"operation": "List"})
    reader = node(
        client,
        action,
        "artifact",
        name="Reader",
        config={"operation": "Add comment", "text": f"${{node:{bench['id']}.file:a.txt}}"},
    )
    connect(client, action, trigger, "out", bench, "in")
    connect(client, action, bench, "pass", reader, "in")
    connect(client, action, reader, "pass", output, "pass")
    [found] = [f for f in _check(client, action) if f["code"] == "node_no_files"]
    assert "'Bench' hands over a file only with the operation Read" in found["message"]


def test_the_check_still_refuses_a_file_of_a_node_that_cannot_return_files(
    client: TestClient,
) -> None:
    action, trigger, output = _empty(client, "Other")
    call = node(client, action, "http", name="Call", config={"url": "http://localhost/x"})
    reader = node(
        client,
        action,
        "artifact",
        name="Reader",
        config={"operation": "Add comment", "text": f"${{node:{call['id']}.file:a.txt}}"},
    )
    connect(client, action, trigger, "out", call, "in")
    connect(client, action, call, "pass", reader, "in")
    connect(client, action, reader, "pass", output, "pass")
    assert ("error", "node_no_files") in _codes(client, action)


def test_a_name_that_was_saved_before_the_rule_is_an_error_in_the_check(
    client: TestClient,
) -> None:
    action, bench = _reading(
        client, "${{node:{id}.file:current}}", file_name="a.txt", hand_over_as="current"
    )
    with sqlite3.connect(_db(client)) as conn:
        conn.execute(
            "UPDATE graph_nodes SET config = ? WHERE id = ?",
            (
                json.dumps({"operation": "Read", "file_name": "a.txt", "hand_over_as": "../x"}),
                bench["id"],
            ),
        )
    found = [f for f in _check(client, action) if f["code"] == "workbench_alias_invalid"]
    assert len(found) == 1 and found[0]["level"] == "error"
    assert (
        found[0]["message"]
        == "'Hand over as' is not allowed: The path '../x' has an empty, '.' or '..' part: only plain names are allowed"
    )


# ── the whole run of the card ─────────────────────────────────────────

SCRIPT = """
frame = context["loop"][-1]
real = context["nodes"]["Read"]["data"]["path"]
assert real == frame["item"]["path"], (real, frame["item"])
text = open("in/current", encoding="utf-8").read()
new = text + "\\nedited " + str(frame["index"]) + " of " + str(frame["count"]) + " (" + real + ")"
result = {
    "output": real,
    "data": {"real": real, "item": frame["item"]["path"], "loop_keys": sorted(frame)},
    "files": [{"path": "new", "content": new}],
}
"""


def test_for_each_over_the_workbench_rewrites_every_file_under_its_own_name(
    client: TestClient, tmp_path: Path
) -> None:
    use_runtime(client, HostRuntime(tmp_path))
    action, trigger, output = _empty(client, "Rewrite")
    adds = [
        node(
            client,
            action,
            "workbench",
            name=f"Seed {i}",
            config={"operation": "Add", "file_name": name, "source": text, "overwrite": True},
        )
        for i, (name, text) in enumerate(NAMES.items())
    ]
    listing = node(client, action, "workbench", name="List", config={"operation": "List"})
    each = node(
        client,
        action,
        "for_each",
        name="Each",
        config={"list": f"${{node:{listing['id']}.data.files}}"},
    )
    read = node(
        client,
        action,
        "workbench",
        name="Read",
        config={
            "operation": "Read",
            "file_name": "${loop.item.path}",
            "hand_over_as": "current",
        },
    )
    code = node(
        client,
        action,
        "script",
        name="Code",
        config={"input_files": f"${{node:{read['id']}.file:current}}", "code": SCRIPT},
    )
    add = node(
        client,
        action,
        "workbench",
        name="Write back",
        config={
            "operation": "Add",
            "file_name": f"${{node:{read['id']}.data.path}}",
            "source": f"${{node:{code['id']}.file:new}}",
            "overwrite": True,
        },
    )
    previous = trigger
    port = "out"
    for item in (*adds, listing, each):
        connect(client, action, previous, port, item, "in")
        previous, port = item, "pass"
    connect(client, action, each, "each", read, "in")
    connect(client, action, read, "pass", code, "in")
    connect(client, action, code, "pass", add, "in")
    connect(client, action, add, "pass", each, "next")
    connect(client, action, each, "done", output, "pass")
    assert [f for f in _check(client, action) if f["level"] == "error"] == []
    pipeline = build_pipeline(client, stages=1)
    link(client, pipeline, pipeline["stages"][0][1], action)
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(client, task, "done", timeout=60)
    assert _files(client) == [
        ("a.txt", "one\nedited 1 of 3 (a.txt)"),
        ("c.txt", "three\nedited 2 of 3 (c.txt)"),
        ("notes/b.md", "two\nedited 3 of 3 (notes/b.md)"),
    ], "each file keeps its own name (not a.txt-1) and has the appended text"
    steps = [r for r in run["node_results"] if r["node_id"] == code["id"]]
    last = steps[-1]
    assert len(steps) == 3
    assert [s["data"]["real"] for s in steps] == ["a.txt", "c.txt", "notes/b.md"]
    assert [s["data"]["item"] for s in steps] == ["a.txt", "c.txt", "notes/b.md"]
    assert set(last["data"]["loop_keys"]) == {"count", "index", "item", "kind", "node_id"}
