"""The chapter ``docs/handbook/code-node-declared-values.md``: its front matter follows the contract, its script runs through the real host of the
script with the values it declares, and the whole worked example (two Code nodes, declared values and a file, a comment) gives what the page states."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from tests.handbook_examples import check_example, check_page, examples
from tests.helpers import graph_url, make_task, post, wait_for_run
from tests.script_support import HostRuntime, chain, use_runtime
from tests.test_script_input_files import _comments

PAGE = Path(__file__).parent.parent / "docs" / "handbook" / "code-node-declared-values.md"
EXAMPLES = examples(PAGE)


def _name(client: TestClient, definition: dict[str, Any], node: dict[str, Any], name: str) -> None:
    response = client.patch(f"{graph_url(definition)}/nodes/{node['id']}", json={"name": name})
    assert response.status_code == 200, response.text


def _run(client: TestClient, pipeline: dict[str, Any], status: str) -> dict[str, Any]:
    task = make_task(client, title="Team")
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(client, task, status)
    run["comments"] = _comments(client, task)
    return run


def test_the_front_matter_follows_the_contract_of_the_handbook() -> None:
    meta = check_page(PAGE)
    assert (meta["id"], meta["order"]) == ("code-node-declared-values", 21)


def test_the_script_gives_the_output_the_data_and_the_file_the_page_states() -> None:
    check_example(EXAMPLES["declared"])


def test_the_worked_example_runs_as_the_page_says_and_the_declared_value_is_read_by_reference(
    client: TestClient, tmp_path: Path
) -> None:
    use_runtime(client, HostRuntime(tmp_path))
    pipeline, definition, (names, counter, _comment) = chain(
        client,
        [
            ("script", {"code": 'result = {"data": {"names": ["Ada", "Grace", "Linus"]}}'}),
            (
                "script",
                lambda made: {
                    "code": EXAMPLES["declared"].code,
                    "input_values": [
                        {"name": "names", "type": "list", "value": "${(Names).data.names}"},
                        {"name": "title", "type": "text", "value": "${card.title}"},
                    ],
                    "output_values": [{"name": "count", "type": "number"}],
                    "output_files": [{"path": "report.md"}],
                },
            ),
            ("artifact", {"operation": "Add comment", "text": "${(Counter).data.count} names"}),
        ],
    )
    _name(client, definition, names, "Names")
    _name(client, definition, counter, "Counter")
    run = _run(client, pipeline, "done")
    step = next(r for r in run["node_results"] if r["node_id"] == counter["id"])
    assert step["output"] == EXAMPLES["declared"].output.text.strip()  # type: ignore[union-attr]
    assert step["data"]["count"] == 3 and [f["path"] for f in step["data"]["files"]] == [
        "report.md"
    ]
    assert run["comments"] == ["3 names"]


def test_a_required_output_the_code_forgot_fails_with_the_reason_the_page_shows(
    client: TestClient, tmp_path: Path
) -> None:
    use_runtime(client, HostRuntime(tmp_path))
    pipeline, _, (step,) = chain(
        client,
        [
            (
                "script",
                {
                    "code": EXAMPLES["err-declared"].code,
                    "output_values": [{"name": "count", "type": "number"}],
                },
            )
        ],
    )
    run = _run(client, pipeline, "failed")
    failed = next(r for r in run["node_results"] if r["node_id"] == step["id"])
    assert failed["reason"] == EXAMPLES["err-declared"].error.text.strip()  # type: ignore[union-attr]
    assert failed["error_kind"] == "result_invalid"


def test_the_messages_the_page_quotes_are_the_ones_the_application_says() -> None:
    from openartifact.engine.results import NodeResult
    from openartifact.engine.script_values import check_declared, declared
    from openartifact.runtime import file_paths

    text = PAGE.read_text(encoding="utf-8")
    result = NodeResult("pass", 0, "", None, {"count": "3", "files": []})
    wrong = check_declared(
        result,
        declared({"output_values": [{"name": "count", "type": "number"}]}, "output_values"),
        [],
    )
    assert f"`{wrong.reason}`" in text
    missing = check_declared(
        NodeResult("pass", 0, "", None, {"files": []}),
        [],
        file_paths.parse_output_lines("report.md"),
    )
    assert f"`{missing.reason}`" in text


def test_a_variable_of_the_code_is_handed_back_under_the_name_the_page_gives_it(
    client: TestClient, tmp_path: Path
) -> None:
    use_runtime(client, HostRuntime(tmp_path))
    pipeline, _, (step,) = chain(
        client,
        [
            (
                "script",
                {
                    "code": EXAMPLES["variable"].code,
                    "output_values": [
                        {"variable": "iteration", "name": "it_count", "type": "number"}
                    ],
                },
            )
        ],
    )
    run = _run(client, pipeline, "done")
    done = next(r for r in run["node_results"] if r["node_id"] == step["id"])
    data = {key: value for key, value in done["data"].items() if key != "files"}
    assert data == json.loads(EXAMPLES["variable"].data.text)  # type: ignore[union-attr]


def test_the_variable_message_the_page_quotes_is_the_one_the_application_says() -> None:
    from openartifact.engine.results import NodeResult
    from openartifact.engine.script_values import check_declared, declared

    rows = [{"variable": "iteration", "name": "it_count", "type": "number"}]
    missing = check_declared(
        NodeResult("pass", 0, "", None, {"files": []}),
        declared({"output_values": rows}, "output_values"),
        [],
    )
    assert f"`{missing.reason}`" in PAGE.read_text(encoding="utf-8")
