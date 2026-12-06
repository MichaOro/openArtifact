"""The check before publishing reads the code of a node as the node's language says: a syntax error is an error finding (the node cannot work),
a check that could not happen (the runner is not reachable) is a note and never a finding, and one text is checked once."""

from __future__ import annotations

import dataclasses
from typing import Any

from fastapi.testclient import TestClient

from openartifact.runtime.protocol import refusal
from tests.helpers import graph_url, node, post
from tests.test_syntax_check_api import AnsweringRuntime
from tests.test_syntax_checks import ProgramRuntime

BROKEN = "value = 1\nif value == 1\n    print(value)\n"


def _use(client: TestClient, runtime: Any) -> None:
    engine = client.app.state.engine  # type: ignore[attr-defined]
    engine._limits = dataclasses.replace(engine._limits, runtime=runtime)


def _action_with(client: TestClient, *nodes: tuple[str, str, dict[str, Any]]) -> dict[str, Any]:
    action = post(client, "/api/actions", name="Syntax")
    for kind, name, config in nodes:
        node(client, action, kind, name=name, config=config)
    return action


def _check(client: TestClient, action: dict[str, Any]) -> dict[str, Any]:
    response = client.get(f"{graph_url(action)}/check")
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def test_a_syntax_error_in_the_code_of_a_node_is_an_error_finding(client: TestClient) -> None:
    _use(client, ProgramRuntime())
    action = _action_with(client, ("code", "Build", {"language": "python", "code": BROKEN}))
    body = _check(client, action)
    assert [(f["level"], f["code"], f["node_name"]) for f in body["findings"]] == [
        ("error", "code_syntax", "Build")
    ]
    assert body["findings"][0]["message"] == (
        "the code has a syntax error in line 2, column 14: expected ':'"
    )
    assert body["errors"] == 1


def test_the_language_of_the_node_decides_which_checker_reads_its_code(client: TestClient) -> None:
    _use(client, ProgramRuntime())
    action = _action_with(
        client,
        ("code", "Shell fine", {"language": "sh", "code": "echo hi\n"}),
        ("code", "Shell broken", {"language": "sh", "code": "if true; then\n  echo hi\n"}),
        ("code", "Default shell", {"code": "echo hi\n"}),  # sh is the setting's default
        ("script", "Code", {"code": BROKEN}),  # a Code node is always Python
    )
    found = {f["node_name"]: f["message"] for f in _check(client, action)["findings"]}
    assert found == {
        "Shell broken": 'the code has a syntax error in line 3: Syntax error: end of file unexpected (expecting "fi")',
        "Code": "the code has a syntax error in line 2, column 14: expected ':'",
    }


def test_valid_code_and_empty_code_have_no_findings(client: TestClient) -> None:
    _use(client, ProgramRuntime())
    action = _action_with(
        client,
        ("code", "Fine", {"language": "python", "code": "print(1)\n"}),
        ("code", "Empty", {"language": "python", "code": ""}),
    )
    assert _check(client, action)["findings"] == []


def test_one_text_is_checked_once_however_many_nodes_hold_it(client: TestClient) -> None:
    runtime = ProgramRuntime()
    _use(client, runtime)
    action = _action_with(
        client,
        ("code", "One", {"language": "python", "code": BROKEN}),
        ("code", "Two", {"language": "python", "code": BROKEN}),
        ("script", "Three", {"code": BROKEN}),
    )
    body = _check(client, action)
    assert sorted(f["node_name"] for f in body["findings"]) == ["One", "Three", "Two"]
    assert len(runtime.jobs) == 1


def test_an_unreachable_runner_is_a_note_and_no_finding(client: TestClient) -> None:
    _use(client, AnsweringRuntime(refusal("The sandbox runner is not reachable", "unavailable")))
    action = _action_with(client, ("code", "Build", {"language": "python", "code": BROKEN}))
    body = _check(client, action)
    assert body["findings"] == []
    assert body["notes"] == ["Build: the code was not checked: The sandbox runner is not reachable"]


def test_a_publication_with_a_syntax_error_needs_the_acknowledgement(client: TestClient) -> None:
    _use(client, ProgramRuntime())
    action = _action_with(client, ("code", "Build", {"language": "python", "code": BROKEN}))
    refused = client.post(f"{graph_url(action)}/publish")
    assert refused.status_code == 409
    assert [f["code"] for f in refused.json()["findings"]] == ["code_syntax"]
    assert (
        client.post(f"{graph_url(action)}/publish", json={"acknowledge": True}).status_code == 200
    )


def test_a_node_of_another_kind_with_a_code_like_text_is_not_read(client: TestClient) -> None:
    runtime = ProgramRuntime()
    _use(client, runtime)
    action = _action_with(client, ("http", "Call", {"url": "http://example.test/", "body": BROKEN}))
    assert _check(client, action)["findings"] == []
    assert runtime.jobs == []
