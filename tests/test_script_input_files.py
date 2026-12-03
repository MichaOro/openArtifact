"""Input files of a Code node (ADR-119): the setting, the checks of the paths, how the entry places the files, that the script cannot write there,
the limits, and the whole way from a file one node returned to a comment on the card."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from openartifact.engine.context import NodeDefinition, NodeIndex, RunContext, RunView
from openartifact.engine.results import FileLimits
from openartifact.engine.run_files import RunFiles
from openartifact.engine.script_runner import (
    ScriptResultError,
    resolve_input_files,
)
from openartifact.runtime import file_paths, job_entry
from openartifact.runtime.base import Job
from openartifact.runtime.policy import OperatorLimits, policy_for
from openartifact.runtime.protocol import JobLimits, JobRequest
from tests.helpers import graph_url, make_task, post, wait_for_run
from tests.script_support import HostRuntime, chain, use_runtime

ID = "6f1c2a3b-0000-4000-8000-123456789abc"
OTHER = "7f1c2a3b-0000-4000-8000-123456789abc"
LIMITS = JobLimits(
    timeout_seconds=30,
    memory_mb=256,
    processes=16,
    cpus=1.0,
    file_mb=8,
    open_files=64,
    output_bytes=4096,
)


def _ref(path: str, node: str = ID) -> str:
    return f"${{node:{node}.file:{path}}}"


# ── the lines of the setting ─────────────────────────────────────────


def test_a_line_is_a_reference_or_a_name_and_a_reference() -> None:
    lines = file_paths.parse_input_lines(
        f"\n{_ref('a.txt')}\n  data/in.csv = {_ref('x/y.csv', OTHER)}  \n\n"
    )
    assert [(item.name, item.reference) for item in lines] == [
        (None, _ref("a.txt")),
        ("data/in.csv", _ref("x/y.csv", OTHER)),
    ]


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("just a name", "Line 1: write a file as"),
        ("name = no reference", "Line 1: write a file as"),
        (
            f"../x = {_ref('a')}",
            "the name of the file: The path '../x' has an empty, '.' or '..' part",
        ),
        (f"/abs = {_ref('a')}", "is absolute"),
        (f"a\\b = {_ref('a')}", "backslash"),
        (f"{_ref('a')} trailing", "one reference to one file per line"),
        (f"{_ref('a')}{_ref('b')}", "one reference to one file per line"),
        ("\n".join(_ref(f"f{i}") for i in range(51)), "At most 50 input files"),
    ],
)
def test_a_line_that_is_not_a_file_or_has_a_name_that_breaks_the_path_rules_is_refused_for_its_reason(
    text: str, why: str
) -> None:
    with pytest.raises(file_paths.FilePathError, match=why.replace("(", r"\(").replace(")", r"\)")):
        file_paths.parse_input_lines(text)


def _node(client: TestClient) -> tuple[dict[str, Any], dict[str, Any]]:
    action = post(client, "/api/actions", name="A")
    return action, post(client, f"{graph_url(action)}/nodes", kind="script")


def _save(client: TestClient, text: str) -> Any:
    action, node = _node(client)
    return client.patch(
        f"{graph_url(action)}/nodes/{node['id']}", json={"config": {"input_files": text}}
    )


def test_the_setting_is_stored_when_it_names_files_of_other_nodes(client: TestClient) -> None:
    text = f"{_ref('a.txt')}\nin2.txt = {_ref('b/c.md', OTHER)}"
    response = _save(client, text)
    assert response.status_code == 200, response.text
    assert response.json()["config"]["input_files"] == text


@pytest.mark.parametrize(
    ("text", "why"),
    [
        (f"../x = {_ref('a')}", "the name of the file"),
        (f"{_ref('a.txt')}\n{_ref('A.TXT', OTHER)}", "used twice"),
        (f"{_ref('a.txt')}\nsame = {_ref('b.txt')}\nsame = {_ref('c.txt')}", "used twice"),
        (f"d = {_ref('a')}\nd/e = {_ref('b')}", "both a file and a folder"),
        (f"x = ${{node:{ID}.output}}", "names one file of another node"),
        ("x = ${var.name}", "names one file of another node"),
        ("x = ${node:Name.file:a.txt}", "malformed reference"),
        ("x = ${secret:KEY}", "a file is not a secret"),
    ],
)
def test_a_setting_that_does_not_name_distinct_files_is_refused_for_its_reason(
    client: TestClient, text: str, why: str
) -> None:
    response = _save(client, text)
    assert response.status_code == 422, response.text
    assert why in response.text


# ── the request to the runner ────────────────────────────────────────


def _request(**changes: Any) -> JobRequest:
    base: dict[str, Any] = {
        "job_id": "a" * 32,
        "language": "python",
        "code": "result = {}",
        "limits": LIMITS,
        "kind": "script",
        "input_files": [{"path": "a/b.txt", "content": "Hi ä"}],
    }
    return JobRequest(**{**base, **changes})


def test_a_script_job_may_carry_input_files() -> None:
    assert [(f.path, f.content) for f in _request().input_files] == [("a/b.txt", "Hi ä")]
    assert _request(input_files=[]).input_files == []


@pytest.mark.parametrize(
    ("files", "why"),
    [
        ([{"path": "../x", "content": "a"}], "has an empty, '.' or '..' part"),
        ([{"path": "/etc/passwd", "content": "a"}], "is absolute"),
        ([{"path": "a", "content": "x\x00y"}], "NUL character"),
        ([{"path": "a", "content": "\ud800"}], "unable to parse raw data as a unicode string"),
        ([{"path": "a", "content": "1"}, {"path": "A", "content": "2"}], "used twice"),
        (
            [{"path": "a", "content": "1"}, {"path": "a/b", "content": "2"}],
            "both a file and a folder",
        ),
        (
            [{"path": "a", "content": "x" * (2 * 1024 * 1024)}, {"path": "b", "content": "y"}],
            "more than 2 MiB together",
        ),
        ([{"path": f"f{i}", "content": ""} for i in range(51)], "at most 50 items"),
        ([{"path": "a", "content": "x", "mode": "0777"}], "Extra inputs are not permitted"),
    ],
)
def test_the_runner_refuses_input_files_that_break_the_rules(
    files: list[dict[str, Any]], why: str
) -> None:
    with pytest.raises(ValidationError, match=why):
        _request(input_files=files)


def test_input_files_are_for_script_jobs_only() -> None:
    with pytest.raises(ValidationError, match="input files are for script jobs only"):
        _request(kind="code", language="sh")


# ── what the entry does with them ────────────────────────────────────


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_the_entry_places_the_files_read_only_in_folders_that_are_closed(tmp_path: Path) -> None:
    folder = tmp_path / "in"
    job_entry.place_input_files(
        [{"path": "a.txt", "content": "A"}, {"path": "d/e/f.md", "content": "ä"}], str(folder)
    )
    assert (folder / "a.txt").read_text() == "A" and (folder / "d/e/f.md").read_text(
        encoding="utf-8"
    ) == "ä"
    assert [_mode(p) for p in (folder / "a.txt", folder / "d/e/f.md")] == [0o400, 0o400]
    assert [_mode(p) for p in (folder, folder / "d", folder / "d/e")] == [0o500, 0o500, 0o500]
    if os.geteuid() != 0:
        with pytest.raises(PermissionError):
            (folder / "new.txt").write_text("x")
        with pytest.raises(PermissionError):
            (folder / "a.txt").write_text("x")


def test_the_entry_makes_no_folder_when_there_are_no_files(tmp_path: Path) -> None:
    job_entry.place_input_files([], str(tmp_path / "in"))
    job_entry.place_input_files(None, str(tmp_path / "in"))
    assert not (tmp_path / "in").exists()


@pytest.mark.parametrize(
    "items",
    [
        [{"path": "../x", "content": "a"}],
        [{"path": "/x", "content": "a"}],
        [{"path": "a//b", "content": "a"}],
        [{"path": "a\\b", "content": "a"}],
        [{"path": "a/./b", "content": "a"}],
        [{"path": "a", "content": "1"}, {"path": "A", "content": "2"}],
        [{"path": "a", "content": 5}],
        [{"path": "a", "content": "x", "extra": 1}],
        [{"path": "x" * 201, "content": "a"}],
        [{"path": "/".join("d" * 9), "content": "a"}],
        "not a list",
    ],
)
def test_the_entry_does_not_trust_the_request_and_places_nothing_outside_its_folder(
    tmp_path: Path, items: Any
) -> None:
    folder = tmp_path / "work" / "in"
    (tmp_path / "work").mkdir()
    with pytest.raises(job_entry.InputFilesError):
        job_entry.place_input_files(items, str(folder))
    assert not (tmp_path / "x").exists() and not (tmp_path / "work" / "x").exists()


def test_the_entry_never_writes_over_a_file_that_is_there(tmp_path: Path) -> None:
    folder = tmp_path / "in"
    job_entry.place_input_files([{"path": "a.txt", "content": "A"}], str(folder))
    with pytest.raises(
        FileExistsError
    ):  # a second order for the same folder is a start that has already happened
        job_entry.place_input_files([{"path": "a.txt", "content": "B"}], str(folder))
    assert (folder / "a.txt").read_text() == "A"


# ── the script reads them and cannot change them ─────────────────────


def _run(tmp_path: Path, code: str, files: list[tuple[str, str]]) -> tuple[Any, dict[str, Any]]:
    import asyncio

    runtime = HostRuntime(tmp_path)
    policy = policy_for("script", {}, OperatorLimits())
    outcome = asyncio.run(runtime.run(Job(policy, code, "{}", {}, "n", input_files=files)))
    envelope = json.loads(outcome.result) if outcome.result else {}
    return outcome, envelope


def test_the_script_opens_an_input_file_with_open_and_hands_its_text_back(tmp_path: Path) -> None:
    code = (
        "with open('in/hello.txt', encoding='utf-8') as f:\n    text = f.read()\n"
        "result = {'output': text.upper(), 'files': [{'path': 'copy.txt', 'content': text}]}\n"
    )
    outcome, envelope = _run(tmp_path, code, [("hello.txt", "Hello ä\n")])
    assert outcome.exit_code == 0
    assert envelope["result"] == {
        "output": "HELLO Ä\n",
        "files": [{"path": "copy.txt", "content": "Hello ä\n"}],
    }


def test_a_file_in_a_folder_and_a_name_the_line_chose_are_found_where_the_setting_says(
    tmp_path: Path,
) -> None:
    code = "result = {'output': open('in/reports/q1.md').read() + open('in/plain.txt').read()}"
    _, envelope = _run(tmp_path, code, [("reports/q1.md", "Q1 "), ("plain.txt", "P")])
    assert envelope["result"] == {"output": "Q1 P"}


@pytest.mark.parametrize(
    "line",
    [
        "open('in/hello.txt', 'w')",
        "open('in/hello.txt', 'a')",
        "open('in/hello.txt', 'r+')",
        "open('in/new.txt', 'w')",
        "open('in/sub/new.txt', 'w')",
        "open('./in/../in/hello.txt', 'w')",
    ],
)
def test_a_script_cannot_write_to_the_input_files_or_into_their_folder(
    tmp_path: Path, line: str
) -> None:
    outcome, envelope = _run(tmp_path, line, [("hello.txt", "kept")])
    assert envelope["ok"] is False and envelope["error"]["type"] == "PermissionError"
    assert (
        "read only" in envelope["error"]["message"]
        or "Permission denied" in envelope["error"]["message"]
    )
    assert outcome.exit_code == 1


def test_a_script_cannot_reach_the_input_files_through_a_path_that_leaves_the_working_directory(
    tmp_path: Path,
) -> None:
    _, envelope = _run(tmp_path, "open('../in/hello.txt')", [("hello.txt", "x")])
    assert envelope["error"]["type"] == "PermissionError"
    assert "working directory" in envelope["error"]["message"]


def test_without_input_files_the_name_in_is_the_scripts_own(tmp_path: Path) -> None:
    code = (
        "import os\n" if False else "open('in.txt', 'w').write('x')\nresult = {'output': 'fine'}\n"
    )
    _, envelope = _run(tmp_path, code, [])
    assert envelope["result"] == {"output": "fine"}


# ── what the node does with the setting ──────────────────────────────


def _view(files: dict[str, str]) -> RunView:
    index = NodeIndex(by_id={ID: NodeDefinition(ID, "Maker", "script", "A")})
    context = RunContext({"nodes": {"Maker": {"id": ID, "name": "Maker", "kind": "script"}}})
    return RunView(
        context, index, files=RunFiles({(ID, p): t for p, t in files.items()}, {ID: sorted(files)})
    )


def test_the_files_the_setting_names_are_read_from_the_run_by_their_name() -> None:
    setting = f"{_ref('a.txt')}\nrenamed/b.txt = {_ref('docs/b.txt')}"
    found = resolve_input_files(setting, _view({"a.txt": "A", "docs/b.txt": "B"}))
    assert found == [("a.txt", "A"), ("renamed/b.txt", "B")]


def test_an_empty_setting_gives_no_files() -> None:
    assert resolve_input_files("", _view({})) == [] and resolve_input_files(None, _view({})) == []


def test_a_file_that_is_not_there_names_the_line_and_what_the_node_did_return() -> None:
    with pytest.raises(
        ScriptResultError,
        match=r"^The input files, line 2: .*returned no file \"nope.txt\" \(it returned: a.txt\)",
    ):
        resolve_input_files(f"{_ref('a.txt')}\n{_ref('nope.txt')}", _view({"a.txt": "A"}))


def test_two_lines_that_give_one_name_are_refused_when_the_run_reaches_the_node() -> None:
    with pytest.raises(
        ScriptResultError, match=r"^The input files: The path 'a.txt' is used twice"
    ):
        resolve_input_files(
            f"a.txt = {_ref('a.txt')}\na.txt = {_ref('b.txt')}", _view({"a.txt": "A", "b.txt": "B"})
        )


def test_the_text_of_an_input_file_is_never_marked_the_script_reads_data() -> None:
    view = _view({"a.txt": "plain"})
    marked = RunView(view.context, view.index, files=view.files, mark_files=True)
    assert resolve_input_files(_ref("a.txt"), marked) == [("a.txt", "plain")]


def test_input_files_beyond_the_limit_of_a_node_or_a_file_fail_for_their_reason() -> None:
    files = {"a.txt": "x" * 600, "b.txt": "y" * 600}
    setting = f"{_ref('a.txt')}\n{_ref('b.txt')}"
    with pytest.raises(
        ScriptResultError,
        match=r"The input files together are more than the 1 KiB one Code node may open",
    ):
        resolve_input_files(setting, _view(files), FileLimits(max_input_bytes=1024))
    with pytest.raises(
        ScriptResultError,
        match=r"The input file 'a.txt' is 600 bytes, more than the 0 KiB a file may have",
    ):
        resolve_input_files(setting, _view(files), FileLimits(max_file_bytes=500))


def test_input_files_that_would_not_fit_the_request_as_json_are_refused_before_they_are_sent() -> (
    None
):
    nasty = "\x01" * (1024 * 1024)  # six bytes each as JSON
    setting = f"{_ref('a.txt')}\n{_ref('b.txt')}"
    with pytest.raises(ScriptResultError, match=r"too large to be sent to the runner"):
        resolve_input_files(setting, _view({"a.txt": nasty, "b.txt": nasty}))


# ── from one node to the next, to a comment on the card ──────────────


def _comments(client: TestClient, task: dict[str, Any]) -> list[str]:
    return [c["body"] for c in client.get(f"/api/tasks/{task['id']}/comments").json()]


def test_code_node_one_returns_a_file_code_node_two_opens_it_and_an_artifact_node_comments_its_output(
    client: TestClient, tmp_path: Path
) -> None:
    use_runtime(client, HostRuntime(tmp_path))
    pipeline, _, (first, second, _comment) = chain(
        client,
        [
            (
                "script",
                {
                    "code": "result = {'files': [{'path': 'hello.txt', 'content': 'Hello from the first node\\n'}]}"
                },
            ),
            (
                "script",
                lambda made: {
                    "input_files": _ref("hello.txt", made[0]["id"]),
                    "code": "print(open('in/hello.txt', encoding='utf-8').read().strip())",
                },
            ),
            (
                "artifact",
                lambda made: {
                    "operation": "Add comment",
                    "text": f"The second node read: ${{node:{made[1]['id']}.output}}",
                },
            ),
        ],
    )
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(client, task, "done")
    assert _comments(client, task) == ["The second node read: Hello from the first node"]
    step = next(r for r in run["node_results"] if r["node_id"] == first["id"])
    assert step["reason"] is None, "the file is read by the second node: no note about a lost file"
    assert step["data"]["files"][0]["path"] == "hello.txt"
    read = next(r for r in run["node_results"] if r["node_id"] == second["id"])
    assert read["outcome"] == "pass" and "Hello from the first node" not in str(read["data"])


def test_a_script_that_writes_a_file_and_does_not_return_it_makes_no_file_for_the_next_node(
    client: TestClient, tmp_path: Path
) -> None:
    use_runtime(client, HostRuntime(tmp_path))
    pipeline, _, (_writer, reader) = chain(
        client,
        [
            (
                "script",
                {
                    "code": "open('lost.txt', 'w').write('written, not returned')\nresult = {'output': 'ok'}"
                },
            ),
            (
                "script",
                lambda made: {
                    "input_files": _ref("lost.txt", made[0]["id"]),
                    "code": "result = {}",
                },
            ),
        ],
    )
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(client, task, "failed")
    step = next(r for r in run["node_results"] if r["node_id"] == reader["id"])
    assert step["error_kind"] == "invalid_input"
    assert (
        'returned no file "lost.txt"' in step["reason"]
        and "it has none in this execution" in step["reason"]
    )


def test_a_file_the_second_node_reads_is_a_copy_the_first_nodes_file_stays_for_a_third(
    client: TestClient, tmp_path: Path
) -> None:
    use_runtime(client, HostRuntime(tmp_path))
    pipeline, _, _nodes = chain(
        client,
        [
            ("script", {"code": "result = {'files': [{'path': 'n.txt', 'content': '1'}]}"}),
            (
                "script",
                lambda made: {
                    "input_files": _ref("n.txt", made[0]["id"]),
                    "code": "result = {'files': [{'path': 'n.txt', 'content': open('in/n.txt').read() + '2'}]}",
                },
            ),
            (
                "script",
                lambda made: {
                    "input_files": f"a = {_ref('n.txt', made[0]['id'])}\nb = {_ref('n.txt', made[1]['id'])}",
                    "code": "print(open('in/a').read(), open('in/b').read())",
                },
            ),
            (
                "artifact",
                lambda made: {
                    "operation": "Add comment",
                    "text": f"${{node:{made[2]['id']}.output}}",
                },
            ),
        ],
    )
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, "done")
    assert _comments(client, task) == ["1 12"]


def test_the_step_of_a_node_with_input_files_keeps_names_not_text(
    client: TestClient, tmp_path: Path
) -> None:
    use_runtime(client, HostRuntime(tmp_path))
    pipeline, _, _nodes = chain(
        client,
        [
            (
                "script",
                {"code": "result = {'files': [{'path': 'secret.txt', 'content': 'TOPSECRET'}]}"},
            ),
            (
                "script",
                lambda made: {
                    "input_files": _ref("secret.txt", made[0]["id"]),
                    "code": "result = {'output': 'done'}",
                },
            ),
        ],
    )
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(client, task, "done")
    assert "TOPSECRET" not in json.dumps(run)


def test_a_script_that_writes_files_and_returns_none_delivers_no_file_there_is_no_collection(
    tmp_path: Path,
) -> None:
    from openartifact.engine.script_runner import interpret_script

    code = "open('report.md', 'w').write('written, not returned')\nprint('done')\n"
    outcome, envelope = _run(tmp_path, code, [])
    assert envelope == {"ok": True, "result": None}, (
        "the host sends nothing of the working directory"
    )
    result = interpret_script(outcome, 30, 256)
    assert (result.outcome, result.files, result.data) == ("pass", [], {"files": []})
    assert "work_files" not in json.dumps(envelope)
    with_empty_result = _run(tmp_path, code + "result = {'output': 'x'}\n", [])[1]
    assert with_empty_result == {"ok": True, "result": {"output": "x"}}
