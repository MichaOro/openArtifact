"""An agent's answer is the file ``output.md`` of the node for whoever hands it over (card #434, ADR-119 addendum, ADR-174).

The stored context keeps the first 4 KiB of every output, so an answer over that is also kept as a file of the node: the whole text up to the size
of a file (1 MiB), cut with a mark and a note beyond it, and no stored file at all for an answer the context holds whole. A reference does not
depend on that: ``${node:Agent.file:output.md}`` is the answer of every agent that passed, as the output itself where no file is stored."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from openartifact.engine.agent_output import (
    CUT_MARK,
    OUTPUT_FILE,
    attach_output_file,
)
from openartifact.engine.context import NODE_OUTPUT_LIMIT_BYTES
from openartifact.engine.results import FileLimits, NodeResult
from tests.agent_support import FakeLlm, completion, make_agent, make_provider
from tests.helpers import wait_for_run
from tests.script_support import HostRuntime, chain, use_runtime
from tests.test_agent_node import api, llm
from tests.test_agent_tools_run import tool_answer
from tests.test_workbench_runs import _files

__all__ = ["api", "llm"]

# 14 531 characters, the length of the report that led to the card
REPORT = ("Finding: the login fails after a timeout.\n" * 400)[:14531]
SIZE_OF_A_FILE = FileLimits().max_file_bytes


def _ids(text: str, nodes: dict[str, dict[str, Any]]) -> str:
    for name, item in nodes.items():
        text = text.replace(f"${{node:{name}.", f"${{node:{item['id']}.")
    return text


def _pipeline(
    api: TestClient, tmp_path: Path, *, agent: dict[str, Any] | None = None, **settings: Any
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """trigger -> Agent -> Workbench Add (content: the file) -> Code (Input files: the file) -> Output."""
    use_runtime(api, HostRuntime(tmp_path))
    definition = agent or make_agent(api, "Reporter", user_prompt="Write the report", inputs=[])
    pipeline, action, nodes = chain(
        api,
        [
            ("agent", {"agent_id": definition["id"], "inputs": "", **settings}),
            (
                "workbench",
                lambda made: {
                    "operation": "Add",
                    "file_name": "report.md",
                    "source": f"${{node:{made[0]['id']}.file:{OUTPUT_FILE}}}",
                },
            ),
            (
                "script",
                lambda made: {
                    "code": 'text = open("in/output.md", encoding="utf-8").read()\n'
                    'result = {"output": f"{len(text)} characters, ends: {text.strip()[-14:]}"}',
                    "input_files": f"${{node:{made[0]['id']}.file:{OUTPUT_FILE}}}",
                },
            ),
        ],
    )
    api.patch(f"/api/actions/{action['id']}/nodes/{nodes[0]['id']}", json={"name": "Agent"})
    return pipeline, nodes


def _run(api: TestClient, pipeline: dict[str, Any], status: str = "done") -> dict[str, Any]:
    from tests.helpers import make_task, post

    task = make_task(api)
    post(api, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    return wait_for_run(api, task, status, timeout=30)


def _step(run: dict[str, Any], node: dict[str, Any]) -> dict[str, Any]:
    return next(r for r in run["node_results"] if r["node_id"] == node["id"])


def _alone(api: TestClient, run: dict[str, Any], step: dict[str, Any]) -> dict[str, Any]:
    """The step read alone: the whole output and the detail (the list of the run shows an excerpt)."""
    url = f"/api/tasks/{run['task_id']}/executions/{run['execution_id']}/steps/{step['id']}"
    return api.get(url).json()  # type: ignore[no-any-return]


# ── the rule, alone ──────────────────────────────────────────────────


def _result(output: str, **extra: Any) -> NodeResult:
    return NodeResult("pass", output=output, data={}, detail={"turns": []}, **extra)


def test_an_answer_the_context_holds_whole_makes_no_stored_file() -> None:
    for text in ("", "short", "x" * NODE_OUTPUT_LIMIT_BYTES):
        result = attach_output_file(_result(text), "Agent", FileLimits())
        assert result.files == [] and "files" not in (result.data or {}), len(text)
        assert result.reason is None


def test_an_answer_one_byte_over_the_context_is_a_file_with_the_whole_text() -> None:
    text = "x" * (NODE_OUTPUT_LIMIT_BYTES + 1)
    result = attach_output_file(_result(text), "Agent", FileLimits())
    assert [(f.path, f.content) for f in result.files] == [(OUTPUT_FILE, text)]
    listed = [
        {
            "path": OUTPUT_FILE,
            "size": len(text),
            "sha256": hashlib.sha256(text.encode()).hexdigest(),
        }
    ]
    assert (result.data or {})["files"] == listed
    assert (result.detail or {})["files"] == listed, "the step shows name, size and checksum"
    assert result.reason is not None and "${node:Agent.file:output.md}" in result.reason
    assert text not in result.reason and text not in str(result.detail), "never the text"


def test_the_size_of_a_file_is_counted_in_bytes_not_characters() -> None:
    text = "é" * (NODE_OUTPUT_LIMIT_BYTES // 2 + 1)  # 4098 bytes, 2049 characters
    assert len(text) < NODE_OUTPUT_LIMIT_BYTES < len(text.encode())
    assert attach_output_file(_result(text), "Agent", FileLimits()).files[0].content == text


def test_an_answer_over_the_size_of_a_file_is_cut_with_a_mark_and_a_note() -> None:
    limits = FileLimits(max_file_bytes=10000)
    result = attach_output_file(_result("é" * 9000), "Agent", limits)  # 18000 bytes
    [file] = result.files
    raw = file.content.encode("utf-8")
    assert len(raw) <= 10000
    assert file.content.endswith(CUT_MARK) and file.content.startswith("éé")
    assert result.reason is not None
    assert "longer than the 10000 bytes a file may have" in result.reason
    assert "is cut there and marked as cut" in result.reason
    assert (result.data or {})["files"][0]["size"] == len(raw)
    assert len(result.output) == 9000, "the output itself is never changed"


def test_a_note_of_the_run_is_kept_next_to_the_note_of_the_file() -> None:
    result = attach_output_file(
        _result("x" * 5000, reason="Note: the model stopped at its token limit"),
        "Agent",
        FileLimits(),
    )
    assert result.reason is not None
    assert result.reason.startswith("Note: the model stopped at its token limit")
    assert "output.md" in result.reason


def test_a_failed_answer_makes_no_file() -> None:
    failed = NodeResult("fail", output="x" * 9000, reason="The model returned no text")
    result = attach_output_file(failed, "Agent", FileLimits())
    assert result.files == [] and result.reason == "The model returned no text"


def test_a_field_named_files_in_the_answer_format_is_not_overwritten() -> None:
    result = NodeResult("pass", output="x" * 5000, data={"files": ["mine"]}, detail={})
    done = attach_output_file(result, "Agent", FileLimits())
    assert (done.data or {})["files"] == ["mine"]
    assert (done.detail or {})["files"][0]["path"] == OUTPUT_FILE
    assert done.files, "the file itself is still handed on"


# ── whole runs with a fake model ─────────────────────────────────────


def test_a_short_answer_makes_no_stored_file_and_the_reference_to_it_is_the_answer(
    api: TestClient, llm: FakeLlm, tmp_path: Path
) -> None:
    make_provider(api, llm)
    pipeline, (agent, add, reader) = _pipeline(api, tmp_path)
    llm.script = [(200, completion("All fine."))]
    run = _run(api, pipeline)
    step = _step(run, agent)
    assert (step["outcome"], step["output"], step["reason"]) == ("pass", "All fine.", None)
    assert "files" not in (step["data"] or {}), "no file is stored for a short answer"
    assert _step(run, add)["outcome"] == "pass"
    assert [(p, t) for p, t in _files(api)] == [("report.md", "All fine.")], (
        "the reference to output.md is the answer, whatever its length"
    )
    assert _step(run, reader)["output"] == "9 characters, ends: All fine."


def test_a_long_answer_is_a_file_and_the_workbench_and_a_code_node_get_all_of_it(
    api: TestClient, llm: FakeLlm, tmp_path: Path
) -> None:
    make_provider(api, llm)
    pipeline, (agent, _add, reader) = _pipeline(api, tmp_path)
    llm.script = [(200, completion(REPORT))]
    run = _run(api, pipeline)
    step = _step(run, agent)
    assert len(REPORT) == 14531
    assert _alone(api, run, step)["output"] == REPORT, "the step keeps all of it"
    assert [(p, t) for p, t in _files(api)] == [("report.md", REPORT)], (
        "the Workbench file is whole"
    )
    assert _step(run, reader)["output"] == f"14531 characters, ends: {REPORT.strip()[-14:]}"
    listed = step["data"]["files"]
    assert listed == [
        {"path": "output.md", "size": 14531, "sha256": hashlib.sha256(REPORT.encode()).hexdigest()}
    ]
    assert step["reason"] is not None
    assert "the answer is also the file output.md of this node, to hand over as" in step["reason"]
    assert "${node:Agent.file:output.md}" in step["reason"]
    assert "used nowhere" not in step["reason"], "the files are used here"
    detail = _alone(api, run, step)["detail"]
    assert detail["files"] == listed
    assert REPORT not in str(detail["files"])


def test_a_reference_to_the_output_of_a_long_answer_is_the_whole_answer(
    api: TestClient, llm: FakeLlm, tmp_path: Path
) -> None:
    """The case of card 591: the agent after it read ``${node:ID.output}`` and saw the report cut in the middle of its first list."""
    use_runtime(api, HostRuntime(tmp_path))
    make_provider(api, llm)
    definition = make_agent(api, "Reporter", user_prompt="Write the report", inputs=[])
    pipeline, _action, nodes = chain(
        api,
        [
            ("agent", {"agent_id": definition["id"], "inputs": ""}),
            (
                "workbench",
                lambda made: {
                    "operation": "Add",
                    "file_name": "report.md",
                    "source": f"${{node:{made[0]['id']}.output}}",
                },
            ),
        ],
    )
    llm.script = [(200, completion(REPORT))]
    run = _run(api, pipeline)
    assert [(p, t) for p, t in _files(api)] == [("report.md", REPORT)]
    assert _step(run, nodes[1])["outcome"] == "pass"


def test_the_context_keeps_the_start_of_the_answer_as_before(
    api: TestClient, llm: FakeLlm, tmp_path: Path
) -> None:
    make_provider(api, llm)
    pipeline, (_agent, _add, _reader) = _pipeline(api, tmp_path)
    llm.script = [(200, completion(REPORT))]
    run = _run(api, pipeline)
    url = f"/api/tasks/{run['task_id']}/executions/{run['execution_id']}/context"
    entry = api.get(url).json()["nodes"]["Agent"]
    assert entry["truncated"] is True
    assert entry["output"].startswith(REPORT[:4000]) and len(entry["output"]) < 4200


def test_an_answer_nobody_reads_as_a_file_gets_no_note_of_unused_files(
    api: TestClient, llm: FakeLlm, tmp_path: Path
) -> None:
    make_provider(api, llm)
    definition = make_agent(api, "Plain", user_prompt="Write", inputs=[])
    pipeline, _action, nodes = chain(api, [("agent", {"agent_id": definition["id"], "inputs": ""})])
    llm.script = [(200, completion(REPORT))]
    run = _run(api, pipeline)
    reason = _step(run, nodes[0])["reason"]
    assert "output.md" in reason and "to hand over as" in reason
    assert "used nowhere" not in reason, "the note of the file is not replaced by the generic one"


def test_a_file_over_a_mebibyte_is_cut_with_a_mark_and_the_step_says_so(
    api: TestClient, llm: FakeLlm, tmp_path: Path
) -> None:
    make_provider(api, llm)
    pipeline, (agent, _add, _reader) = _pipeline(api, tmp_path)
    huge = "0123456789abcdef" * (SIZE_OF_A_FILE // 16 + 4000)
    assert len(huge.encode()) > SIZE_OF_A_FILE
    llm.script = [(200, completion(huge))]
    run = _run(api, pipeline)
    step = _step(run, agent)
    assert _alone(api, run, step)["output"].startswith(huge[:100000]), (
        "the step keeps the answer up to its own limit"
    )
    [(_, text)] = _files(api)
    assert len(text.encode()) <= SIZE_OF_A_FILE and text.endswith(CUT_MARK)
    assert text.startswith(huge[:1000])
    assert step["data"]["files"][0]["size"] == len(text.encode())
    assert "longer than the 1024 KiB a file may have" in step["reason"]


def test_a_partial_answer_after_a_limit_is_a_file_that_the_step_says_may_be_incomplete(
    api: TestClient, llm: FakeLlm, tmp_path: Path
) -> None:
    make_provider(api, llm)
    definition = make_agent(api, "Limited", user_prompt="Go", inputs=[], max_iterations=1)
    pipeline, agent = _with_tool(api, tmp_path, definition)
    llm.script = [
        (200, tool_answer(("c1", "list_workbench", {"artifact": "1"}))),
        (200, completion(REPORT)),
    ]
    run = _run(api, pipeline)
    step = _step(run, agent)
    assert step["reason"] is not None
    assert "may be incomplete" in step["reason"], (
        "the file is never a partial answer without the note"
    )
    assert "output.md" in step["reason"]
    assert [t for _, t in _files(api)] == [REPORT]


def test_an_agent_that_fails_at_its_limit_leaves_no_file(
    api: TestClient, llm: FakeLlm, tmp_path: Path
) -> None:
    make_provider(api, llm)
    definition = make_agent(
        api, "Strict", user_prompt="Go", inputs=[], max_iterations=1, on_limit="fail"
    )
    pipeline, agent = _with_tool(api, tmp_path, definition)
    llm.script = [
        (200, tool_answer(("c1", "list_workbench", {"artifact": "1"}))),
        (200, completion(REPORT)),
    ]
    run = _run(api, pipeline, "failed")
    step = _step(run, agent)
    assert step["outcome"] == "fail" and "files" not in (step["data"] or {})
    assert _files(api) == []


def _with_tool(
    api: TestClient, tmp_path: Path, definition: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """trigger -> Agent (with the tool node Board) -> Workbench Add of the file -> Output."""
    from tests.helpers import build_pipeline, connect, graph_url, kind_of, link, node, post

    pipeline = build_pipeline(api, stages=1)
    action = post(api, "/api/actions", name="Tooled")
    trigger, output = kind_of(api, action, "trigger"), kind_of(api, action, "output")
    for edge in api.get(graph_url(action)).json()["edges"]:
        api.delete(f"{graph_url(action)}/edges/{edge['id']}")
    ask = node(
        api, action, "agent", name="Agent", config={"agent_id": definition["id"], "inputs": ""}
    )
    board = node(
        api,
        action,
        "openartifact_tool",
        name="Board",
        config={"tools_mode": "selected", "tool_names": "list_workbench"},
        x=100,
        y=300,
    )
    add = node(
        api,
        action,
        "workbench",
        name="Add",
        config={
            "operation": "Add",
            "file_name": "report.md",
            "source": f"${{node:{ask['id']}.file:{OUTPUT_FILE}}}",
        },
    )
    connect(api, action, trigger, "out", ask, "in")
    connect(api, action, board, "tool", ask, "tools")
    connect(api, action, ask, "pass", add, "in")
    connect(api, action, add, "pass", output, "pass")
    link(api, pipeline, pipeline["stages"][0][1], action)
    return pipeline, ask


# ── the publication check and the manifest ───────────────────────────


def _reader_of(api: TestClient, reference: str, kind: str = "agent") -> dict[str, Any]:
    """An action: trigger -> Producer (of ``kind``) -> Artifact comment that reads ``reference`` (``{id}`` is the producer)."""
    from tests.helpers import connect, graph_url, kind_of, node, post

    action = post(api, "/api/actions", name=f"Check {kind}")
    trigger, output = kind_of(api, action, "trigger"), kind_of(api, action, "output")
    for edge in api.get(graph_url(action)).json()["edges"]:
        api.delete(f"{graph_url(action)}/edges/{edge['id']}")
    producer = node(api, action, kind, name="Producer", config={})
    reader = node(
        api,
        action,
        "artifact",
        name="Reader",
        config={"operation": "Add comment", "text": reference.format(id=producer["id"])},
    )
    connect(api, action, trigger, "out", producer, "in")
    connect(api, action, producer, "pass", reader, "in")
    connect(api, action, reader, "pass", output, "pass")
    return action


def _codes(api: TestClient, action: dict[str, Any]) -> list[dict[str, Any]]:
    return api.get(f"/api/actions/{action['id']}/check").json()["findings"]  # type: ignore[no-any-return]


def test_the_manifest_of_an_agent_names_its_file_and_no_other_kind_does(api: TestClient) -> None:
    kinds = {k["kind"]: k for k in api.get("/api/node-types").json()}
    assert kinds["agent"]["result_files"] == ["output.md", "system_prompt.md", "user_prompt.md"]
    assert (
        [k for k, v in kinds.items() if v["result_files"]]
        == [
            "agent",
            "set",
            "artifact",
        ]
    )  # the Edit Fields node, ADR-140, and the Artifact node's Get for a long body or value, ADR-154


def test_a_reference_to_the_file_of_an_agent_is_accepted_by_the_check(api: TestClient) -> None:
    action = _reader_of(api, "${{node:{id}.file:output.md}}")
    assert [f for f in _codes(api, action) if f["code"] in ("node_no_files", "file_unknown")] == []


def test_a_reference_to_another_file_of_an_agent_is_an_error_that_names_the_file(
    api: TestClient,
) -> None:
    action = _reader_of(api, "${{node:{id}.file:report.md}}")
    [found] = [f for f in _codes(api, action) if f["code"] == "node_no_files"]
    assert found["level"] == "error"
    assert "'Producer' returns only the file output.md" in str(found["message"])
