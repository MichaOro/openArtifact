"""The files of a mock (ADR-172): a mocked node hands over the text files it would have made, so a later node can read ``${node:ID.file:PATH}``."""

from __future__ import annotations

import asyncio
from collections.abc import Generator
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine.agent_prompt_files import prompt_files_of
from openartifact.engine.dry_run import mocked
from openartifact.engine.results import FileLimits
from tests.helpers import build_pipeline, graph_url, make_task, wait_for_run
from tests.test_dry_run import TOKEN, _comment_then_read, _dry, _steps
from tests.test_execution_nodes import _definition, _use
from tests.test_mock_data import HEADERS, MOCK, _comment_node, _set_mock


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        yield c


REPORT = {"path": "report.md", "content": "# Report\n\nwhat the node would have written"}


def test_a_later_node_reads_a_file_of_a_mocked_node(api: TestClient) -> None:
    pipeline, task = build_pipeline(api, stages=1), make_task(api)
    action = _comment_then_read(api, "PLACEHOLDER")
    comment = _comment_node(api, action)
    say = next(n for n in api.get(graph_url(action)).json()["nodes"] if n["name"] == "Say")
    reply = api.patch(
        f"{graph_url(action)}/nodes/{say['id']}",
        json={"config": {"fields": f"seen = ${{node:{comment['id']}.file:report.md}}"}},
    )
    assert reply.status_code == 200, reply.text
    _use(api, pipeline, action)
    assert _set_mock(api, action, comment, {**MOCK, "files": [REPORT]}).status_code == 200
    _dry(api, pipeline, task)
    run = wait_for_run(api, task, "done")
    (shown,) = _steps(run, "artifact")
    assert shown["data"]["files"] == [
        {
            "path": "report.md",
            "size": len(REPORT["content"]),
            "sha256": shown["data"]["files"][0]["sha256"],
        }
    ], "the step names the file it carries, never the text"
    assert REPORT["content"] not in str(shown)
    (seen,) = _steps(run, "set")
    assert seen["outcome"] == "pass", seen["reason"]
    assert seen["data"]["seen"] == REPORT["content"]


def test_a_mock_without_the_file_still_says_which_files_it_has(api: TestClient) -> None:
    pipeline, task = build_pipeline(api, stages=1), make_task(api)
    action = _comment_then_read(api, "PLACEHOLDER")
    comment = _comment_node(api, action)
    say = next(n for n in api.get(graph_url(action)).json()["nodes"] if n["name"] == "Say")
    api.patch(
        f"{graph_url(action)}/nodes/{say['id']}",
        json={"config": {"fields": f"seen = ${{node:{comment['id']}.file:other.md}}"}},
    )
    _use(api, pipeline, action)
    _set_mock(api, action, comment, {**MOCK, "files": [REPORT]})
    _dry(api, pipeline, task)
    run = wait_for_run(api, task, "failed")
    (seen,) = _steps(run, "set")
    assert "other.md" in seen["reason"] and "report.md" in seen["reason"]


def test_the_files_of_a_mock_are_stored_and_returned_and_can_be_removed(api: TestClient) -> None:
    action = _definition(api, "code", language="sh", code="echo hi", read_only=True)
    stored = _set_mock(api, action, action["node"], {**MOCK, "files": [REPORT]})
    assert stored.status_code == 200, stored.text
    assert stored.json()["mock"]["files"] == [REPORT]
    cleared = _set_mock(api, action, action["node"], {**MOCK, "files": []})
    assert "files" not in cleared.json()["mock"]


def test_what_the_files_of_a_mock_may_not_be(api: TestClient) -> None:
    action = _definition(api, "code", language="sh", code="echo hi", read_only=True)
    assert api.put("/api/secrets/MOCK_KEY", json={"value": "s3cr3t-value-123"}).status_code < 300
    cases: list[tuple[Any, str]] = [
        ([{"path": "../x.md", "content": "a"}], "The files of a mock"),
        ([{"path": "a.md", "content": 5}], "not text"),
        ([REPORT, REPORT], "The files of a mock"),
        ([{"path": "a.md", "content": "key ${secret:MOCK_KEY}"}], "must not name a secret"),
        ([{"path": "a.md", "content": "see s3cr3t-value-123"}], "must not hold the value"),
        ([{"path": "a.md", "content": "x" * (257 * 1024)}], "at most 256 KiB"),
        ("report.md", "The files of a mock"),
    ]
    for files, message in cases:
        response = _set_mock(api, action, action["node"], {**MOCK, "files": files})
        assert response.status_code == 422, files
        assert message in response.text, response.text


def test_a_mocked_agent_with_a_long_answer_also_has_the_file_output_md() -> None:
    node = {
        "kind": "agent",
        "name": "Integrate",
        "mock": {"enabled": True, "outcome": "pass", "output": "word " * 4000, "data": {}},
    }
    limits = SimpleNamespace(files=FileLimits())
    result = asyncio.run(mocked(node, limits))
    assert [f.path for f in result.files] == ["output.md"]
    assert result.files[0].content == "word " * 4000


def test_the_prompts_of_a_step_are_the_files_a_mock_takes_from_the_last_run() -> None:
    detail = {"system_prompt": "be brief", "user_prompt": "", "tries": []}
    assert prompt_files_of(detail) == [{"path": "system_prompt.md", "content": "be brief"}]
    assert prompt_files_of(None) == []


def test_a_mock_that_names_the_file_of_a_long_text_without_holding_it_says_so() -> None:
    marker = {"body": {"spilled_to_file": "answer_body.md", "characters": 12878}}
    node: dict[str, Any] = {
        "kind": "agent",
        "name": "A",
        "mock": {"enabled": True, "outcome": "pass", "output": "x", "data": marker},
    }
    limits = SimpleNamespace(files=FileLimits())
    said = asyncio.run(mocked(node, limits)).reason or ""
    assert "answer_body.md" in said and "holds no such file" in said
    held = {**node["mock"], "files": [{"path": "answer_body.md", "content": "text"}]}
    assert asyncio.run(mocked({**node, "mock": held}, limits)).reason is None
