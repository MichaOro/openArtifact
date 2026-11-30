"""Helpers for tests that run Code nodes through the engine with a stand-in for the runner (ADR-118, ADR-119)."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any

from fastapi.testclient import TestClient

from openartifact.runtime.base import Job
from openartifact.runtime.protocol import JobOutcome, StreamOutput
from tests.helpers import build_pipeline, connect, graph_url, kind_of, link, node, post

Responder = Callable[[Job], Awaitable[JobOutcome]]


def script_outcome(result: Any = None, *, printed: str = "", **changes: Any) -> JobOutcome:
    """The outcome of a script job that ended well and handed ``result`` back."""
    base: dict[str, Any] = {
        "exit_code": 0,
        "stdout": StreamOutput(head=printed),
        "duration": 0.1,
        "result": json.dumps({"ok": True, "result": result}),
    }
    return JobOutcome(**{**base, **changes})


class ScriptedRuntime:
    """Stands in for the sandbox runtime: answers each job by the id of its node (a fixed outcome, or a function of the job) and keeps the jobs."""

    name = "sandbox"

    def __init__(self) -> None:
        self.answers: dict[str, JobOutcome | Responder] = {}
        self.jobs: list[Job] = []

    async def run(self, job: Job) -> JobOutcome:
        self.jobs.append(job)
        answer = self.answers[job.node_id]
        return answer if isinstance(answer, JobOutcome) else await answer(job)


def use_runtime(client: TestClient, runtime: Any) -> None:
    """Let the application's engine run Code nodes on ``runtime`` (the tests of the engine have no runner)."""
    engine = client.app.state.engine  # type: ignore[attr-defined]
    engine._limits = replace(engine._limits, runtime=runtime, code_blocked_in_open_mode=False)


def chain(
    client: TestClient,
    steps: list[tuple[str, dict[str, Any] | Callable[[list[dict[str, Any]]], dict[str, Any]]]],
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """A pipeline of one stage whose action runs a definition ``trigger -> step 1 -> step 2 ... -> Output``; each step is ``(kind, config)``
    where the config may be a function of the nodes made before (to refer to them by id). Returns the pipeline, the definition and the nodes."""
    pipeline = build_pipeline(client, stages=1)
    definition = post(client, "/api/actions", name="Chain")
    trigger = kind_of(client, definition, "trigger")
    output = kind_of(client, definition, "output")
    for edge in client.get(graph_url(definition)).json()["edges"]:
        client.delete(f"{graph_url(definition)}/edges/{edge['id']}")
    made: list[dict[str, Any]] = []
    previous, port = trigger, "out"
    for kind, config in steps:
        settings = config(made) if callable(config) else config
        item = node(client, definition, kind, config=settings)
        connect(client, definition, previous, port, item, "in")
        made.append(item)
        previous, port = item, "pass"
    connect(client, definition, previous, port, output, "pass")
    link(client, pipeline, pipeline["stages"][0][1], definition)
    return pipeline, definition, made
