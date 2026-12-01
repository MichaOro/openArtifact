"""The chapter ``docs/handbook/code-node.md`` (card #242, epic #240): its front matter follows the contract, and every example in it runs and
gives the output the page states. The scripts that need other nodes (a file handed on, data read from ``context``, a Workbench) run in whole
pipelines through the application, the others through the real host of the script (``tests/handbook_examples.py``)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.runtime.script_host import ALLOWED_MODULES
from tests.handbook_examples import (
    Example,
    HandbookError,
    check_example,
    check_page,
    examples,
    run_example,
)
from tests.helpers import graph_url, make_task, post, wait_for_run
from tests.script_support import HostRuntime, chain, use_runtime
from tests.test_script_input_files import _comments
from tests.test_workbench_runs import _files

PAGE = Path(__file__).parent.parent / "docs" / "handbook" / "code-node.md"
EXAMPLES = examples(PAGE)
HOST_EXAMPLES = sorted(name for name, example in EXAMPLES.items() if not example.app)


# ── the page ─────────────────────────────────────────────────────────


def test_the_front_matter_follows_the_contract_of_the_handbook() -> None:
    meta = check_page(PAGE)
    assert (meta["id"], meta["order"], meta["since"]) == ("code-node", 20, "0.1.0")


def test_the_page_has_the_examples_of_the_card() -> None:
    assert {
        "hello",
        "parts",
        "print",
        "file-out",
        "file-in",
        "data-out",
        "data-in",
        "dynamic-name",
        "read-current",
        "err-name",
        "err-import",
        "err-result-key",
        "err-dotdot",
        "err-too-large",
        "err-no-input",
        "err-missing-file",
    } <= set(EXAMPLES)


@pytest.mark.parametrize("name", HOST_EXAMPLES)
def test_an_example_that_runs_alone_gives_the_output_the_page_states(name: str) -> None:
    check_example(EXAMPLES[name])


def test_the_modules_the_page_lists_are_the_ones_the_host_allows() -> None:
    text = PAGE.read_text(encoding="utf-8")
    paragraph = re.search(r"\*\*Imports\.\*\* Only these modules[^:]*: (.*?)\. `os`", text, re.S)
    assert paragraph, "the paragraph of the allowed imports is not found"
    listed = set(re.findall(r"`([A-Za-z0-9_.]+)`", paragraph[1]))
    top_level = {name for name in ALLOWED_MODULES if "." not in name}
    assert top_level <= listed, f"missing on the page: {sorted(top_level - listed)}"
    assert listed <= ALLOWED_MODULES, f"not allowed by the host: {sorted(listed - ALLOWED_MODULES)}"
    assert {"urllib.parse", "xml.etree.ElementTree"} <= listed


def test_the_refused_modules_the_page_names_are_refused() -> None:
    for module in (
        "os",
        "sys",
        "subprocess",
        "socket",
        "pathlib",
        "tempfile",
        "urllib.request",
        "requests",
    ):
        example = Example("m", PAGE, f"import {module}", 1)
        result = run_example(example)
        assert result.outcome == "fail", module
        assert "ImportError" in (result.reason or ""), module


def test_a_long_print_is_cut_with_the_mark_the_page_names() -> None:
    result = run_example(Example("long", PAGE, 'print("x" * 100000)', 1))
    assert result.outcome == "pass"
    assert result.output.endswith("\n[output truncated]")
    assert len(result.output) < 70000


def test_an_example_that_states_nothing_or_differs_is_refused() -> None:
    with pytest.raises(HandbookError, match="states no expected output"):
        check_example(Example("none", PAGE, "result = {}", 1))
    wrong = examples_of(
        '```python example=x\nresult = {"output": "a"}\n```\n\n```text expected=x\nb\n```\n'
    )
    with pytest.raises(HandbookError, match="not the one in the page"):
        check_example(wrong["x"])


def examples_of(body: str) -> dict[str, Example]:
    import tempfile

    with tempfile.TemporaryDirectory() as base:
        page = Path(base) / "x.md"
        page.write_text(
            "---\nid: x\ntitle: X\nsummary: One.\norder: 1\nsince: 0.1.0\n---\n" + body,
            encoding="utf-8",
        )
        return examples(page)


# ── whole pipelines ──────────────────────────────────────────────────


def _setting(name: str, key: str) -> str:
    return EXAMPLES[name].settings()[key].strip()


def _name(client: TestClient, definition: dict[str, Any], node: dict[str, Any], name: str) -> None:
    response = client.patch(f"{graph_url(definition)}/nodes/{node['id']}", json={"name": name})
    assert response.status_code == 200, response.text


def _ids(text: str, nodes: dict[str, dict[str, Any]]) -> str:
    """The reference as the editor stores it: ``${node:NAME.`` becomes ``${node:ID.`` (the editor shows names, the store keeps ids)."""
    for name, node in nodes.items():
        text = text.replace(f"${{node:{name}.", f"${{node:{node['id']}.")
    return text


def _run(
    client: TestClient, pipeline: dict[str, Any], status: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    return task, wait_for_run(client, task, status)


def _step(run: dict[str, Any], node: dict[str, Any]) -> dict[str, Any]:
    return next(r for r in run["node_results"] if r["node_id"] == node["id"])


def _code(name: str) -> dict[str, Any]:
    return {"code": EXAMPLES[name].code}


def test_hello_world_passed_on_with_the_reference_of_the_page(
    client: TestClient, tmp_path: Path
) -> None:
    use_runtime(client, HostRuntime(tmp_path))
    pipeline, _, (_code_node, _comment) = chain(
        client,
        [
            ("script", _code("hello")),
            (
                "artifact",
                {"operation": "Add comment", "text": _setting("hello", "text")},
            ),
        ],
    )
    task, _ = _run(client, pipeline, "done")
    assert _comments(client, task) == [EXAMPLES["hello"].output.text.strip()]  # type: ignore[union-attr]


def test_a_file_out_of_the_first_code_node_is_read_by_the_second_as_the_page_says(
    client: TestClient, tmp_path: Path
) -> None:
    use_runtime(client, HostRuntime(tmp_path))
    writer_ref = "${node:Writer.file:hello.txt}"
    assert _setting("file-in", "input_files") == writer_ref
    pipeline, definition, (writer, reader, _comment) = chain(
        client,
        [
            ("script", _code("file-out")),
            (
                "script",
                lambda made: {
                    "code": EXAMPLES["file-in"].code,
                    "input_files": _ids(_setting("file-in", "input_files"), {"Writer": made[0]}),
                },
            ),
            (
                "artifact",
                lambda made: {
                    "operation": "Add comment",
                    "text": f"${{node:{made[1]['id']}.output}}",
                },
            ),
        ],
    )
    _name(client, definition, writer, "Writer")
    _name(client, definition, reader, "Reader")
    task, run = _run(client, pipeline, "done")
    assert _comments(client, task) == [EXAMPLES["file-in"].output.text.strip()]  # type: ignore[union-attr]
    made = _step(run, writer)
    assert made["output"] == EXAMPLES["file-out"].output.text.strip()  # type: ignore[union-attr]
    assert [f["path"] for f in made["data"]["files"]] == ["hello.txt"]
    assert made["reason"] is None, "a file that the next node reads gets no note of a lost file"


def test_a_file_written_with_open_is_lost_and_the_reader_says_what_it_missed(
    client: TestClient, tmp_path: Path
) -> None:
    use_runtime(client, HostRuntime(tmp_path))
    lost = 'with open("hello.txt", "w") as file:\n    file.write("Hello World\\n")\nresult = {"output": "done"}'
    assert lost in PAGE.read_text(encoding="utf-8"), "the example of the page is the one tested"
    pipeline, definition, (writer, reader) = chain(
        client,
        [
            ("script", {"code": lost}),
            (
                "script",
                lambda made: {
                    "code": EXAMPLES["file-in"].code,
                    "input_files": f"${{node:{made[0]['id']}.file:hello.txt}}",
                },
            ),
        ],
    )
    _name(client, definition, writer, "Writer")
    _, run = _run(client, pipeline, "failed")
    step = _step(run, reader)
    assert step["reason"].startswith(
        'The input files, line 1: node "Writer" returned no file "hello.txt": it has none in this execution'
    )


def test_the_reason_of_a_missing_file_is_the_one_the_page_shows(
    client: TestClient, tmp_path: Path
) -> None:
    use_runtime(client, HostRuntime(tmp_path))
    pipeline, definition, (writer, reader) = chain(
        client,
        [
            ("script", _code("err-missing-writer")),
            (
                "script",
                lambda made: {
                    "code": EXAMPLES["err-missing-file"].code,
                    "input_files": f"${{node:{made[0]['id']}.file:hello.txt}}",
                },
            ),
        ],
    )
    _name(client, definition, writer, "Writer")
    _, run = _run(client, pipeline, "failed")
    step = _step(run, reader)
    assert step["reason"] == EXAMPLES["err-missing-file"].error.text.strip()  # type: ignore[union-attr]
    assert step["error_kind"] == "invalid_input"


def test_data_of_the_first_node_is_read_in_context_and_in_a_reference(
    client: TestClient, tmp_path: Path
) -> None:
    use_runtime(client, HostRuntime(tmp_path))
    pipeline, definition, (names, reader, _comment) = chain(
        client,
        [
            ("script", _code("data-out")),
            ("script", _code("data-in")),
            (
                "artifact",
                {"operation": "Add comment", "text": "${(Names).data.count} names"},
            ),
        ],
    )
    _name(client, definition, names, "Names")
    task, run = _run(client, pipeline, "done")
    assert _step(run, reader)["output"] == EXAMPLES["data-in"].output.text.strip()  # type: ignore[union-attr]
    assert _comments(client, task) == ["3 names"]
    data = {k: v for k, v in _step(run, names)["data"].items() if k != "files"}
    assert data == {"count": 3, "names": ["Ada", "Grace", "Linus"]}


def test_two_nodes_of_one_name_make_the_reference_by_name_ambiguous_as_the_page_says(
    client: TestClient, tmp_path: Path
) -> None:
    use_runtime(client, HostRuntime(tmp_path))
    pipeline, _, _nodes = chain(
        client,
        [
            ("script", {"code": 'result = {"output": "one"}'}),
            ("script", {"code": 'result = {"output": "two"}'}),
            ("artifact", {"operation": "Add comment", "text": "got ${(Code).output}"}),
        ],
    )
    _, run = _run(client, pipeline, "failed")
    reason = run["node_results"][-1]["reason"]
    assert reason.startswith('${(Code).output}: ambiguous node name "Code": ')
    assert reason.endswith("; rename one of them")
    text = PAGE.read_text(encoding="utf-8")
    assert '`${(Code).output}: ambiguous node name "Code": ...; rename one of them`' in text


def test_the_second_of_two_equal_names_has_the_key_with_the_start_of_its_id(
    client: TestClient, tmp_path: Path
) -> None:
    use_runtime(client, HostRuntime(tmp_path))
    pipeline, _, (_first, second, reader) = chain(
        client,
        [
            ("script", {"code": 'result = {"output": "one"}'}),
            ("script", {"code": 'result = {"output": "two"}'}),
            ("script", {"code": "print(sorted(context['nodes']))"}),
        ],
    )
    _, run = _run(client, pipeline, "done")
    assert _step(run, reader)["output"].strip() == str(["Code", f"Code~{second['id'][:8]}"])


def test_a_name_made_at_run_time_is_written_by_the_workbench_as_the_page_says(
    client: TestClient, tmp_path: Path
) -> None:
    use_runtime(client, HostRuntime(tmp_path))
    pipeline, _, (_code_node, add) = chain(
        client,
        [
            ("script", _code("dynamic-name")),
            (
                "workbench",
                {
                    "operation": "Add",
                    "file_name": _setting("dynamic-name", "file_name"),
                    "source": _setting("dynamic-name", "source"),
                },
            ),
        ],
    )
    _, run = _run(client, pipeline, "done")
    [(path, text)] = _files(client)
    assert re.fullmatch(r"report-\d{8}-\d{6}\.txt", path)
    assert text.rstrip() == "Report text"
    assert _step(run, add)["data"]["path"] == path


def test_a_workbench_read_hands_the_file_over_under_a_fixed_name_as_the_page_says(
    client: TestClient, tmp_path: Path
) -> None:
    use_runtime(client, HostRuntime(tmp_path))
    pipeline, definition, (_add, read, reader) = chain(
        client,
        [
            (
                "workbench",
                {"operation": "Add", "file_name": "notes.txt", "source": "Hello World"},
            ),
            (
                "workbench",
                {"operation": "Read", "file_name": "notes.txt", "hand_over_as": "current"},
            ),
            (
                "script",
                lambda made: {
                    "code": EXAMPLES["read-current"].code,
                    "input_files": _ids(_setting("read-current", "input_files"), {"Read": made[1]}),
                },
            ),
        ],
    )
    _name(client, definition, read, "Read")
    _, run = _run(client, pipeline, "done")
    assert _step(run, reader)["output"] == EXAMPLES["read-current"].output.text.strip()  # type: ignore[union-attr]
    assert _step(run, read)["output"] == "Read notes.txt (11 bytes), handed over as current"
