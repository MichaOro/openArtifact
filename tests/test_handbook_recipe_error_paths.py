"""The recipe ``docs/handbook/recipes-error-paths.md``: the page is the configuration. The HTTP node runs for real against a recorded answer (no network);
the test builds the definition and the pipeline from the blocks of the page, runs the four cases of the page and compares the steps, the comments
and the notes with what the page states."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.handbook_flow_example import Flow, check_flows, step_named
from tests.handbook_pipeline_example import wiring
from tests.handbook_recipe_support import (
    FakeHttp,
    Spec,
    Stage,
    build_definition,
    build_recipe_pipeline,
    check_front,
    fake_http,
    page,
    parsed_settings,
    reply,
    start_and_wait,
)
from tests.helpers import build_pipeline, connect, graph_url, link, node

STEM = "recipes-error-paths"
PATH, TEXT, EXAMPLES = page(STEM)
GOOD = '{"base":"EUR","rates":{"USD":1.0832}}'
SPEC: Spec = {
    "Fetch": ("http", {}),
    "Live": ("set", {}),
    "Kind": ("if", {}),
    "Fallback": ("set", {}),
    "Report": ("artifact", {"resource": "Comment"}),
}


def _service(monkeypatch: pytest.MonkeyPatch, statuses: list[int], body: str = GOOD) -> FakeHttp:
    """A service that answers with these statuses in turn (the last one for ever); the body is the good one with a 200 and a word otherwise."""

    def answer(request: httpx.Request, count: int) -> httpx.Response:
        status = statuses[min(count, len(statuses) - 1)]
        return reply(body if status == 200 else "no", status, "application/json")

    return fake_http(monkeypatch, answer)


def _build(client: TestClient) -> tuple[Flow, dict[str, Any]]:
    flow = build_definition(client, EXAMPLES["lookup"], SPEC, name="Lookup")
    pipeline = build_recipe_pipeline(client, EXAMPLES["check-pipeline"], [Stage("Check", flow)], {})
    return flow, pipeline


def test_the_front_matter_follows_the_contract() -> None:
    check_front(STEM, 2340, "0.1.0")


CASES = {"flaky": "done", "down": "done", "refused": "failed", "moved": "failed"}


def _statuses(case: str) -> list[int]:
    return [int(word) for word in EXAMPLES[case].code.split(",")]


def _step_detail(client: TestClient, made: Any, name: str) -> dict[str, Any]:
    execution = made.run["execution_id"]
    step = step_named(made.run, name)
    url = f"/api/tasks/{made.task['id']}/executions/{execution}/steps/{step['id']}"
    return client.get(url).json()  # type: ignore[no-any-return]


@pytest.mark.parametrize("case", list(CASES))
def test_each_case_gives_what_the_page_states(
    case: str, client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    served = _service(monkeypatch, _statuses(case))
    _, pipeline = _build(client)
    made = start_and_wait(client, tmp_path, pipeline, title="Rates", status=CASES[case])
    assert len(served.requests) == 3, "three tries, whatever the answer"
    assert check_flows(client, [Flow(EXAMPLES[case], pipeline, {})], made) > 0
    fetch = step_named(made.run, "Fetch")
    assert fetch["attempts"] == 3
    tries = _step_detail(client, made, "Fetch")["detail"]
    if case == "flaky":
        assert fetch["outcome"] == "pass"
        assert [t["reason"] for t in tries["tries"]] == [
            "HTTP 503 is not an accepted status (200-299)"
        ] * 2
    else:
        assert (fetch["outcome"], len(tries["tries"])) == ("fail", 2)
    kinds = {"down": "unavailable", "refused": "permission_denied", "moved": "not_found"}
    assert fetch["error_kind"] == kinds.get(case, "")
    assert made.run["status"] == CASES[case]


# ── the failures the page quotes ─────────────────────────────────────


def _edit(client: TestClient, flow: Flow, node: str, **config: Any) -> Any:
    return client.patch(
        f"{graph_url(flow.action)}/nodes/{flow.nodes[node]['id']}", json={"config": config}
    )


def _cut(client: TestClient, flow: Flow, source: str, port: str) -> None:
    for edge in client.get(graph_url(flow.action)).json()["edges"]:
        if edge["source_id"] == flow.nodes[source]["id"] and edge["source_port"] == port:
            client.delete(f"{graph_url(flow.action)}/edges/{edge['id']}")


def _typo(client: TestClient, flow: Flow) -> None:
    kind = {
        "type": "condition",
        "value_type": "string",
        "operator": "equals",
        "left": "${(Fetsh).error_kind}",
        "right": "unavailable",
    }
    assert _edit(client, flow, "Kind", conditions={"type": "group", "mode": "all", "items": [kind]})


FAILURES: dict[str, tuple[int, Callable[[TestClient, Flow], Any], str]] = {
    "unconnected-on-fail": (
        503,
        lambda c, f: _cut(c, f, "Fetch", "fail"),
        '"Lookup" failed: HTTP 503 is not an accepted status (200-299)',
    ),
    "unconnected-not-pass": (
        401,
        lambda c, f: _cut(c, f, "Kind", "not_pass"),
        '"Lookup" failed: not_pass',
    ),
    "typo": (
        503,
        _typo,
        '"Lookup" failed: Condition items[0]: ${(Fetsh).error_kind}: no node is named "Fetsh"',
    ),
}


@pytest.mark.parametrize("name", list(FAILURES))
def test_the_failures_of_a_wrong_build_say_what_the_page_says(
    name: str, client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    status, change, note = FAILURES[name]
    _service(monkeypatch, [status])
    flow, pipeline = _build(client)
    change(client, flow)
    made = start_and_wait(client, tmp_path, pipeline, title="Rates", status="failed")
    assert made.run["note"] == note
    assert f"`{note}`" in TEXT


def test_one_try_is_refused_and_continue_goes_on_with_the_failure_in_the_step(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _service(monkeypatch, [503])
    flow, pipeline = _build(client)
    one = _edit(client, flow, "Fetch", retry={"enabled": True, "max_tries": 1, "wait_ms": 0})
    assert one.status_code == 422
    refusal = one.json()["detail"]
    assert refusal == "Max. tries must be a whole number from 2 to 10 (the first try counts)"
    assert f"`{refusal}`" in TEXT
    assert _edit(client, flow, "Fetch", on_failure="continue").status_code == 200
    made = start_and_wait(client, tmp_path, pipeline, title="Rates")
    fetch = step_named(made.run, "Fetch")
    reason = "HTTP 503 is not an accepted status (200-299) (continued through On Pass)"
    assert (fetch["outcome"], fetch["reason"], step_named(made.run, "Live")["outcome"]) == (
        "fail",
        reason,
        "pass",
    )
    assert f"`{reason}`" in TEXT


# ── the other way: the pipeline decides ──────────────────────────────


def test_the_pipeline_takes_the_error_output_of_the_action(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    served = _service(monkeypatch, [503])
    base = EXAMPLES["lookup"].settings()
    ask = EXAMPLES["ask"]
    merged = replace(
        ask,
        _settings={
            **{k: v for k, v in base.items() if k.startswith("Fetch.") and k != "Fetch.on_failure"},
            **ask.settings(),
        },
    )
    asked = build_definition(client, merged, {"Fetch": ("http", {})}, name="Ask")
    notify = build_definition(
        client, EXAMPLES["notify"], {"Say": ("artifact", {"resource": "Comment"})}, name="Notify"
    )
    example = EXAMPLES["two-actions"]
    pipeline = build_pipeline(client, stages=1, name=example.name, stage_name="Check")
    stage, first = pipeline["stages"][0]
    link(client, pipeline, first, asked.action)
    second = node(client, pipeline, "action", stage_id=stage["id"], x=24, y=120)
    link(client, pipeline, second, notify.action)
    settings = parsed_settings(example)
    patched = client.patch(
        f"{graph_url(pipeline)}/nodes/{first['id']}",
        json={"config": {"on_failure": settings["Ask.on_failure"]}},
    )
    assert patched.status_code == 200, patched.text
    patched = client.patch(
        f"{graph_url(pipeline)}/nodes/{second['id']}",
        json={"config": {"input_values": settings["Notify.input_values"]}},
    )
    assert patched.status_code == 200, patched.text
    connect(client, pipeline, first, "error", second, "in")
    connect(client, pipeline, second, "pass", stage, "end")
    names = {first["id"]: "Ask", second["id"]: "Notify", stage["id"]: "Check"}
    graph = client.get(graph_url(pipeline)).json()
    label = {n["id"]: names.get(n["id"], n["name"]) for n in graph["nodes"]}
    made_edges = {
        (label[e["source_id"]], e["source_port"], label[e["target_id"]], e["target_port"])
        for e in graph["edges"]
    }
    assert made_edges == set(wiring(example.code))
    made = start_and_wait(client, tmp_path, pipeline, title="Rates")
    assert len(served.requests) == 3
    assert check_flows(client, [Flow(example, pipeline, {})], made) == 1
