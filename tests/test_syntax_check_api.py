"""``POST /api/node-types/syntax-check``: the text of a code setting is checked as a language in the sandbox (``graph/syntax_checks.py``)."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.runtime.base import Job
from openartifact.runtime.protocol import JobOutcome, StreamOutput, refusal

URL = "/api/node-types/syntax-check"


class AnsweringRuntime:
    """A runtime named ``sandbox`` that answers every job with one line of output; it keeps the jobs."""

    name = "sandbox"

    def __init__(self, outcome: JobOutcome) -> None:
        self.outcome = outcome
        self.jobs: list[Job] = []

    async def run(self, job: Job) -> JobOutcome:
        self.jobs.append(job)
        return self.outcome


def _said(text: str) -> JobOutcome:
    return JobOutcome(exit_code=0, stdout=StreamOutput(head=text, tail=text))


def _use(client: TestClient, runtime: Any) -> None:
    engine = client.app.state.engine  # type: ignore[attr-defined]
    engine._limits = dataclasses.replace(engine._limits, runtime=runtime)


def test_a_text_without_a_syntax_problem_is_ok(client: TestClient) -> None:
    runtime = AnsweringRuntime(_said('{"ok": true}'))
    _use(client, runtime)
    response = client.post(URL, json={"language": "python", "text": "x = 1\n"})
    assert response.status_code == 200, response.text
    assert response.json() == {
        "status": "ok",
        "language": "python",
        "line": None,
        "column": None,
        "end_line": None,
        "end_column": None,
        "message": None,
    }
    assert [job.code.count("compile") > 0 for job in runtime.jobs] == [True]


def test_a_syntax_problem_comes_with_its_position_and_reason(client: TestClient) -> None:
    answer = '{"ok": false, "line": 3, "column": 14, "end_line": 3, "end_column": 15, "message": "expected \':\'"}'
    _use(client, AnsweringRuntime(_said(answer)))
    body = client.post(URL, json={"language": "python", "text": "a\nb\nif x == 1\n"}).json()
    assert (body["status"], body["line"], body["column"]) == ("error", 3, 14)
    assert (body["end_line"], body["end_column"]) == (3, 15)
    assert body["message"] == "expected ':'"


def test_an_unreachable_runner_is_a_note_and_no_error(client: TestClient) -> None:
    _use(client, AnsweringRuntime(refusal("The sandbox runner is not reachable", "unavailable")))
    response = client.post(URL, json={"language": "sh", "text": "echo hi\n"})
    assert response.status_code == 200
    assert response.json()["status"] == "not_checked"
    assert response.json()["message"] == "The sandbox runner is not reachable"


def test_without_the_sandbox_nothing_is_checked_in_the_application(client: TestClient) -> None:
    body = client.post(URL, json={"language": "python", "text": "x = (\n"}).json()
    assert body["status"] == "not_checked"
    assert "needs the runner" in body["message"]


def test_an_unknown_language_is_refused_with_422_and_the_known_ones(client: TestClient) -> None:
    response = client.post(URL, json={"language": "ruby", "text": "puts 1"})
    assert response.status_code == 422
    assert "no syntax checker for 'ruby'" in response.text
    assert "python, sh" in response.text


@pytest.mark.parametrize(
    ("text", "message"),
    [("x" * 100_001, "at most 100000"), ("x = 1\x00", "NUL character")],
    ids=["too-long", "null-byte"],
)
def test_a_text_that_cannot_be_checked_is_refused_with_422(
    client: TestClient, text: str, message: str
) -> None:
    runtime = AnsweringRuntime(_said('{"ok": true}'))
    _use(client, runtime)
    response = client.post(URL, json={"language": "python", "text": text})
    assert response.status_code == 422
    assert message in response.text
    assert runtime.jobs == []


def test_the_route_is_documented_with_its_answers(client: TestClient) -> None:
    operation = client.get("/openapi.json").json()["paths"][URL]["post"]
    assert operation["summary"] == "Check the syntax of a code text"
    assert {"200", "422"} <= set(operation["responses"])
    schema = client.get("/openapi.json").json()["components"]["schemas"]["SyntaxCheckRead"]
    assert set(schema["properties"]) >= {"status", "language", "line", "column", "message"}


def test_the_node_types_name_the_language_of_their_code(client: TestClient) -> None:
    kinds = {k["kind"]: k for k in client.get("/api/node-types").json()}
    (code,) = [s for s in kinds["code"]["settings"] if s["key"] == "code"]
    assert code["syntax"] == {"by": "language", "languages": ["python", "sh"]}
    (script,) = [s for s in kinds["script"]["settings"] if s["key"] == "code"]
    assert script["syntax"] == {"language": "python", "languages": ["python", "sh"]}
