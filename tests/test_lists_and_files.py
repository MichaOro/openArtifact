"""Lists (card #237, ADR-120) and files of an execution (card #236, ADR-119) in one setting: both kinds of reference resolve and are checked together."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.helpers import connect, graph_url, kind_of, make_task, node, post, wait_for_run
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
