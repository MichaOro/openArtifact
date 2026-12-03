"""Lists (card #237, ADR-120) and files of an execution (card #236, ADR-119) in one setting: both kinds of reference resolve and are checked together."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    kind_of,
    link,
    make_task,
    node,
    post,
    wait_for_run,
)
from tests.script_support import ScriptedRuntime, chain, script_outcome, use_runtime


def _comments(client: TestClient, task: dict[str, str]) -> list[str]:
    return [c["body"] for c in client.get(f"/api/tasks/{task['id']}/comments").json()]


def test_the_length_of_a_list_and_a_file_are_read_in_the_same_line(client: TestClient) -> None:
    runtime = ScriptedRuntime()
    use_runtime(client, runtime)
    pipeline, _, (script, split, _comment) = chain(
        client,
        [
            ("script", {"code": "result = 1"}),
            ("split_list", {"source": "a\nb\nc", "mode": "lines"}),
            (
                "artifact",
                lambda made: {
                    "operation": "Add comment",
                    "text": (
                        f"n=${{node:{made[1]['id']}.data.items.length}} "
                        f"second=${{node:{made[1]['id']}.data.items.1}} "
                        f"file=${{node:{made[0]['id']}.file:docs/b.md}}"
                    ),
                },
            ),
        ],
    )
    runtime.answers[script["id"]] = script_outcome(
        {"files": [{"path": "docs/b.md", "content": "BBB"}]}
    )
    assert split["kind"] == "split_list"
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, "done")
    assert _comments(client, task) == ["n=3 second=b file=BBB"]


def test_the_check_tests_both_kinds_of_reference_of_one_setting(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Both kinds")
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    split = node(client, action, "split_list", name="Split", config={"source": "a\nb"})
    http = node(client, action, "http", name="Call", config={"url": "http://localhost/x"})
    reader = node(
        client,
        action,
        "artifact",
        name="Reader",
        config={
            "operation": "Add comment",
            "text": (
                f"${{node:{split['id']}.data.count.length}} ${{node:{http['id']}.file:a.txt}}"
            ),
        },
    )
    connect(client, action, trigger, "out", split, "in")
    connect(client, action, split, "pass", http, "in")
    connect(client, action, http, "pass", reader, "in")
    connect(client, action, reader, "pass", output, "pass")
    found: list[dict[str, Any]] = client.get(f"/api/actions/{action['id']}/check").json()[
        "findings"
    ]
    codes = {f["code"] for f in found if f["node_name"] == "Reader" and f["level"] == "error"}
    assert codes == {"not_a_list", "node_no_files"}


def test_for_each_over_a_list_gives_every_round_its_file_and_the_length_is_read_outside(
    client: TestClient,
) -> None:
    """Cards #236, #237 and #238 in one run: Split List -> For Each; the branch is a Code node that returns a file for its item and a comment
    that reads that file by reference; after the loop a comment reads the length of the list."""
    runtime = ScriptedRuntime()
    use_runtime(client, runtime)
    action = post(client, "/api/actions", name="Each with files")
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    split = node(
        client, action, "split_list", name="Split", config={"source": "a\nb\nc", "mode": "lines"}
    )
    each = node(
        client,
        action,
        "for_each",
        name="Each",
        config={"list": f"${{node:{split['id']}.data.items}}"},
    )
    script = node(client, action, "script", name="Make", config={"code": "result = 1"})
    inside = node(
        client,
        action,
        "artifact",
        name="Inside",
        config={
            "operation": "Add comment",
            "text": f"inside ${{node:{script['id']}.file:item.txt}}",
        },
    )
    after = node(
        client,
        action,
        "artifact",
        name="After",
        config={
            "operation": "Add comment",
            "text": f"after n=${{node:{split['id']}.data.items.length}}",
        },
    )
    connect(client, action, trigger, "out", split, "in")
    connect(client, action, split, "pass", each, "in")
    connect(client, action, each, "each", script, "in")
    connect(client, action, script, "pass", inside, "in")
    connect(client, action, inside, "pass", each, "next")
    connect(client, action, each, "done", after, "in")
    connect(client, action, after, "pass", output, "pass")
    pipeline = build_pipeline(client, stages=1)
    link(client, pipeline, pipeline["stages"][0][1], action)

    async def answer(job: Any) -> Any:
        # the n-th job (the n-th round) makes the n-th file
        number = len(runtime.jobs)
        return script_outcome({"files": [{"path": "item.txt", "content": f"file-{number}"}]})

    runtime.answers[script["id"]] = answer
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    done = wait_for_run(client, task, "done")
    assert _comments(client, task) == [
        "inside file-1",
        "inside file-2",
        "inside file-3",
        "after n=3",
    ]
    steps = [s for s in done["node_results"] if s["kind"] == "script"]
    assert [s["item_index"] for s in steps] == [1, 2, 3]


def test_repeat_gives_every_round_its_file_reads_it_in_the_branch_and_ends_through_the_condition(
    client: TestClient,
) -> None:
    """Cards #236 and #239 in one run: a Repeat whose branch is a Code node that returns a file for its round, a comment that reads that
    file by reference together with ``${loop.round}``, and an If that leaves in round 3. The measure is ``${loop.round}`` itself."""
    runtime = ScriptedRuntime()
    use_runtime(client, runtime)
    action = post(client, "/api/actions", name="Repeat with files")
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    repeat = node(
        client,
        action,
        "repeat",
        name="Again",
        config={"max_rounds": 5, "metric": "${loop.round}", "direction": "higher"},
    )
    script = node(client, action, "script", name="Make", config={"code": "result = 1"})
    inside = node(
        client,
        action,
        "artifact",
        name="Inside",
        config={
            "operation": "Add comment",
            "text": f"round ${{loop.round}}: ${{node:{script['id']}.file:round.txt}}",
        },
    )
    branch = node(
        client,
        action,
        "if",
        name="Round 3",
        config={"left_1": "${loop.round}", "operator_1": "equals", "right_1": "3"},
    )
    connect(client, action, trigger, "out", repeat, "in")
    connect(client, action, repeat, "round", script, "in")
    connect(client, action, script, "pass", inside, "in")
    connect(client, action, inside, "pass", branch, "in")
    connect(client, action, branch, "yes", output, "pass")
    connect(client, action, branch, "no", repeat, "next")
    pipeline = build_pipeline(client, stages=1)
    link(client, pipeline, pipeline["stages"][0][1], action)

    async def answer(job: Any) -> Any:
        number = len(runtime.jobs)  # the n-th job is the n-th round
        return script_outcome({"files": [{"path": "round.txt", "content": f"file-{number}"}]})

    runtime.answers[script["id"]] = answer
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    done = wait_for_run(client, task, "done")
    assert _comments(client, task) == [
        "round 1: file-1",
        "round 2: file-2",
        "round 3: file-3",
    ]
    steps = [s for s in done["node_results"] if s["kind"] == "script"]
    assert [s["round"] for s in steps] == [1, 2, 3]
