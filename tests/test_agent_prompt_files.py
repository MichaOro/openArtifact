"""The prompts of an agent step as files of its node: ``system_prompt.md`` and ``user_prompt.md``.

A later node reads them as ``${node:NAME.file:user_prompt.md}`` (a Code node through its Input files, an agent through an input of its own). A file is
made only when a setting of another node refers to it, so a step nobody reads stays as it was: no copy in the carrier of the execution, no
``files`` in its data. The text is what the step stored (filled in, masked), cut at the user's step output limit with the same note as the rest
of the step. The run context holds none of it (it is limited to 64 KiB, a prompt may be 100 000 characters)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from openartifact.engine.context import FILE_BEGIN, FILE_END
from openartifact.engine.results import NodeResult
from tests.agent_support import API_KEY, FakeLlm, completion, make_agent, make_provider
from tests.helpers import make_task, post, wait_for_run
from tests.script_support import HostRuntime, chain, use_runtime
from tests.test_agent_node import api, llm

__all__ = ["api", "llm"]

SYSTEM = "You refine cards.\n## Output\nOne paragraph.\n## Goal\nThe card reads clearly."
CARD = "Login fails after a timeout"
USER = f"Refine this card: {CARD}"


def _result(**detail: Any) -> NodeResult:
    return NodeResult(
        "pass",
        output="Done",
        data={"model": "small"},
        detail={"system_prompt": SYSTEM, "user_prompt": USER, **detail},
    )


# ── the rule, alone ──────────────────────────────────────────────────


def test_a_prompt_that_is_read_is_a_file_with_exactly_the_text_the_step_stored() -> None:
    from openartifact.engine.agent_prompt_files import attach_prompt_files

    result = attach_prompt_files(
        _result(), {"system_prompt.md", "user_prompt.md"}, step_chars=256 * 1024
    )
    assert [(f.path, f.content) for f in result.files] == [
        ("system_prompt.md", SYSTEM),
        ("user_prompt.md", USER),
    ]
    listed = [
        {"path": p, "size": len(t.encode()), "sha256": hashlib.sha256(t.encode()).hexdigest()}
        for p, t in (("system_prompt.md", SYSTEM), ("user_prompt.md", USER))
    ]
    assert (result.data or {})["files"] == listed
    assert (result.detail or {})["files"] == listed, "the step shows name, size and checksum"
    assert USER not in str(result.data) and SYSTEM not in str(result.data), "never the text"
    assert result.output == "Done" and result.reason is None


def test_only_the_prompt_that_is_read_is_a_file() -> None:
    from openartifact.engine.agent_prompt_files import attach_prompt_files

    result = attach_prompt_files(_result(), {"user_prompt.md"}, step_chars=1000)
    assert [f.path for f in result.files] == ["user_prompt.md"]
    assert [f["path"] for f in (result.data or {})["files"]] == ["user_prompt.md"]


def test_a_prompt_nobody_reads_changes_nothing() -> None:
    from openartifact.engine.agent_prompt_files import attach_prompt_files

    before = _result()
    result = attach_prompt_files(before, set(), step_chars=1000)
    assert result.files == [] and result.data == {"model": "small"}
    assert "files" not in (result.detail or {})


def test_a_node_without_a_system_prompt_makes_no_file_for_it() -> None:
    from openartifact.engine.agent_prompt_files import attach_prompt_files

    result = _result()
    assert result.detail is not None
    result.detail["system_prompt"] = None
    done = attach_prompt_files(result, {"system_prompt.md", "user_prompt.md"}, step_chars=1000)
    assert [f.path for f in done.files] == ["user_prompt.md"]


def test_a_failed_node_makes_no_file() -> None:
    from openartifact.engine.agent_prompt_files import attach_prompt_files

    failed = NodeResult("fail", reason="No answer", detail={"user_prompt": USER}, data={})
    done = attach_prompt_files(failed, {"user_prompt.md"}, step_chars=1000)
    assert done.files == [] and done.data == {}


def test_a_prompt_over_the_step_limit_is_cut_with_the_note_of_the_step() -> None:
    from openartifact.engine.agent_prompt_files import attach_prompt_files
    from openartifact.engine.storage import cut_detail

    long = "0123456789" * 50
    result = NodeResult("pass", output="x", data={}, detail={"user_prompt": long})
    done = attach_prompt_files(result, {"user_prompt.md"}, step_chars=100)
    [file] = done.files
    assert file.content == cut_detail(long, 100)[0]
    assert file.content == long[:100] + "\n[truncated: 400 characters left out]"
    assert (done.data or {})["files"][0]["size"] == len(file.content.encode())


def test_the_file_of_the_answer_and_the_files_of_the_prompts_are_listed_together() -> None:
    from openartifact.engine.agent_prompt_files import attach_prompt_files
    from openartifact.engine.results import ResultFile

    first = {"path": "output.md", "size": 5000, "sha256": "ab"}
    result = _result()
    result.files = [ResultFile("output.md", "x" * 5000)]
    result.data = {"files": [first]}
    result.detail = {**(result.detail or {}), "files": [first]}
    done = attach_prompt_files(result, {"user_prompt.md"}, step_chars=1000)
    assert [f.path for f in done.files] == ["output.md", "user_prompt.md"]
    assert [f["path"] for f in (done.data or {})["files"]] == ["output.md", "user_prompt.md"]
    assert [f["path"] for f in (done.detail or {})["files"]] == ["output.md", "user_prompt.md"]


def test_the_files_a_graph_reads_are_found_by_node_and_path() -> None:
    from openartifact.engine.run_files import paths_read

    a, b, c = (
        "11111111-1111-4111-8111-111111111111",
        "22222222-2222-4222-8222-222222222222",
        "33333333-3333-4333-8333-333333333333",
    )
    graph = {
        "nodes": [
            {
                "id": a,
                "config": {
                    "x": f"${{node:{b}.file:user_prompt.md}} and ${{node:{b}.file:other.md}}"
                },
            },
            {"id": b, "config": {"y": f"${{node:{a}.file:output.md}}"}},
            {"id": c, "config": {"z": f"${{node:{b}.file:user_prompt.md}}"}},
        ]
    }
    assert paths_read([graph]) == {b: {"user_prompt.md", "other.md"}, a: {"output.md"}}


def test_the_files_wanted_are_only_those_an_internal_agent_may_leave() -> None:
    from openartifact.engine.agent_prompt_files import prompt_files_wanted

    read = {"n1": {"user_prompt.md", "output.md", "system_prompt.md"}}
    internal = {"id": "n1", "kind": "agent", "agent": {"runtime": "internal"}}
    assert prompt_files_wanted(internal, read) == {"user_prompt.md", "system_prompt.md"}
    assert prompt_files_wanted({"id": "n1", "kind": "agent", "agent": {}}, read) == {
        "user_prompt.md",
        "system_prompt.md",
    }
    for runtime in ("claude_code", "opencode"):
        external = {"id": "n1", "kind": "agent", "agent": {"runtime": runtime}}
        assert prompt_files_wanted(external, read) == set(), runtime
    assert prompt_files_wanted({"id": "n1", "kind": "script"}, read) == set()
    assert prompt_files_wanted({"id": "n2", "kind": "agent", "agent": {}}, read) == set()


# ── whole runs with a fake model ─────────────────────────────────────


def _refiner(api: TestClient, **draft: Any) -> dict[str, Any]:
    return make_agent(
        api,
        "Refiner",
        system_prompt_enabled=True,
        system_prompt=SYSTEM,
        user_prompt="Refine this card: ${card.title}",
        inputs=[],
        **draft,
    )


def _reader_code() -> dict[str, Any]:
    return {
        "code": 'system = open("in/system_prompt.md", encoding="utf-8").read()\n'
        'user = open("in/user_prompt.md", encoding="utf-8").read()\n'
        'goal = system.split("## Goal\\n", 1)[1]\n'
        'result = {"output": f"{goal}|{user}"}',
    }


def _reads_both(made: list[dict[str, Any]]) -> dict[str, Any]:
    ref = f"${{node:{made[0]['id']}.file:"
    return {**_reader_code(), "input_files": f"{ref}system_prompt.md}}\n{ref}user_prompt.md}}"}


def _reads_user(made: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "code": 'result = {"output": open("in/user_prompt.md", encoding="utf-8").read()}',
        "input_files": f"${{node:{made[0]['id']}.file:user_prompt.md}}",
    }


def _run(api: TestClient, pipeline: dict[str, Any], status: str = "done") -> dict[str, Any]:
    task = make_task(api, title=CARD)
    post(api, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    return wait_for_run(api, task, status, timeout=30)


def _step(run: dict[str, Any], node: dict[str, Any]) -> dict[str, Any]:
    return next(r for r in run["node_results"] if r["node_id"] == node["id"])


def _chain(api: TestClient, tmp_path: Path, steps: list[Any]) -> Any:
    use_runtime(api, HostRuntime(tmp_path))
    pipeline, action, nodes = chain(api, steps)
    api.patch(f"/api/actions/{action['id']}/nodes/{nodes[0]['id']}", json={"name": "Refiner"})
    return pipeline, nodes


def test_a_code_node_after_the_agent_reads_both_prompts_as_they_were_sent(
    api: TestClient, llm: FakeLlm, tmp_path: Path
) -> None:
    make_provider(api, llm)
    refiner = _refiner(api)
    pipeline, (agent, reader) = _chain(
        api,
        tmp_path,
        [("agent", {"agent_id": refiner["id"], "inputs": ""}), ("script", _reads_both)],
    )
    llm.script = [(200, completion("A refined card."))]
    run = _run(api, pipeline)
    assert _step(run, reader)["output"] == f"The card reads clearly.|{USER}"
    (request,) = llm.completions()
    assert [m["content"] for m in request["json"]["messages"]] == [SYSTEM, USER], "as sent"
    step = _step(run, agent)
    assert [f["path"] for f in step["data"]["files"]] == ["system_prompt.md", "user_prompt.md"]
    assert "used nowhere" not in str(step["reason"])


def test_a_step_nobody_reads_the_prompts_of_keeps_its_data_as_it_was(
    api: TestClient, llm: FakeLlm, tmp_path: Path
) -> None:
    make_provider(api, llm)
    refiner = _refiner(api)
    pipeline, (agent,) = _chain(
        api, tmp_path, [("agent", {"agent_id": refiner["id"], "inputs": ""})]
    )
    llm.script = [(200, completion("A refined card."))]
    run = _run(api, pipeline)
    step = _step(run, agent)
    assert "files" not in step["data"] and step["reason"] is None


def test_the_run_context_does_not_hold_the_prompts(
    api: TestClient, llm: FakeLlm, tmp_path: Path
) -> None:
    make_provider(api, llm)
    refiner = _refiner(api)
    pipeline, _nodes = _chain(
        api,
        tmp_path,
        [("agent", {"agent_id": refiner["id"], "inputs": ""}), ("script", _reads_both)],
    )
    llm.script = [(200, completion("A refined card."))]
    run = _run(api, pipeline)
    url = f"/api/tasks/{run['task_id']}/executions/{run['execution_id']}/context"
    entry = api.get(url).json()["nodes"]["Refiner"]
    assert "You refine cards" not in str(entry) and CARD not in str(entry["data"])


def test_a_prompt_without_a_system_prompt_names_the_file_the_node_did_return(
    api: TestClient, llm: FakeLlm, tmp_path: Path
) -> None:
    make_provider(api, llm)
    plain = make_agent(api, "Plain", user_prompt="Say hi", inputs=[])
    pipeline, (_agent, reader) = _chain(
        api, tmp_path, [("agent", {"agent_id": plain["id"], "inputs": ""}), ("script", _reads_both)]
    )
    llm.script = [(200, completion("Hi"))]
    run = _run(api, pipeline, "failed")
    reason = _step(run, reader)["reason"]
    assert 'returned no file "system_prompt.md" (it returned: user_prompt.md)' in reason


def test_a_secret_in_a_prompt_is_masked_in_the_file_as_in_the_step(
    api: TestClient, llm: FakeLlm, tmp_path: Path
) -> None:
    make_provider(api, llm)
    leaking = make_agent(api, "Leaky", user_prompt="Card: ${card.title}", inputs=[])
    pipeline, (_agent, code) = _chain(
        api,
        tmp_path,
        [("agent", {"agent_id": leaking["id"], "inputs": ""}), ("script", _reads_user)],
    )
    llm.script = [(200, completion("ok"))]
    task = make_task(api, title=f"key {API_KEY} here")
    post(api, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(api, task, "done", timeout=30)
    assert _step(run, code)["output"] == "Card: key *** here"
    (request,) = llm.completions()
    assert request["json"]["messages"][-1]["content"] == f"Card: key {API_KEY} here"


def test_an_agent_that_reads_a_prompt_file_gets_it_marked_as_data(
    api: TestClient, llm: FakeLlm, tmp_path: Path
) -> None:
    make_provider(api, llm)
    refiner = _refiner(api)
    checker = make_agent(
        api,
        "Checker",
        user_prompt="Did the agent follow its prompt?\n${input.prompt}",
        inputs=[{"name": "prompt", "required": True}],
    )
    pipeline, _nodes = _chain(
        api,
        tmp_path,
        [
            ("agent", {"agent_id": refiner["id"], "inputs": ""}),
            (
                "agent",
                lambda made: {
                    "agent_id": checker["id"],
                    "inputs": f"prompt = ${{node:{made[0]['id']}.file:user_prompt.md}}",
                },
            ),
        ],
    )
    llm.script = [(200, completion("A refined card.")), (200, completion("Yes."))]
    _run(api, pipeline)
    second = llm.completions()[1]["json"]["messages"][-1]["content"]
    begin = FILE_BEGIN.format(name="Refiner", path="user_prompt.md")
    assert second == f"Did the agent follow its prompt?\n{begin}\n{USER}\n{FILE_END}"


# ── the manifest and the check ───────────────────────────────────────


def test_the_manifest_of_an_agent_names_the_three_files(api: TestClient) -> None:
    kinds = {k["kind"]: k for k in api.get("/api/node-types").json()}
    assert kinds["agent"]["result_files"] == ["output.md", "system_prompt.md", "user_prompt.md"]


def test_the_check_accepts_the_prompt_files_and_names_all_files_for_another(
    api: TestClient,
) -> None:
    from tests.test_agent_output_file import _codes, _reader_of

    for name in ("system_prompt.md", "user_prompt.md"):
        action = _reader_of(api, "${{node:{id}.file:" + name + "}}")
        assert [
            f for f in _codes(api, action) if f["code"] in ("node_no_files", "file_unknown")
        ] == []
    action = _reader_of(api, "${{node:{id}.file:report.md}}")
    [found] = [f for f in _codes(api, action) if f["code"] == "node_no_files"]
    assert "returns only the file output.md, system_prompt.md, user_prompt.md" in str(
        found["message"]
    )
