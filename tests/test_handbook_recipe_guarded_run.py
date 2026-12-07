"""The recipe ``docs/handbook/recipes-guarded-run.md``: the page is the configuration. An agent runs for real (the model is the fake of the agent tests, it
answers from a script), two guards of the page are made, published and attached through the application, and the run is started three times on a card: a normal
run, a run in which the agent needs four rounds (the guard asks, an approval goes on) and a run in which the agent does not stop (its limit fails the step, the
guard on the pipeline notifies). Nothing reaches a real model or the network. The notes, the question and the box the page quotes are the real ones."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from openartifact.config import Settings
from tests.agent_support import FakeLlm, completion
from tests.handbook_flow_example import Flow, check_flows, step_named
from tests.handbook_recipe_agents import api, llm, make_agent, provider, script
from tests.handbook_recipe_support import (
    Spec,
    Stage,
    build_definition,
    build_recipe_pipeline,
    check_front,
    page,
    start_and_wait,
)
from tests.helpers import make_task, post, wait_for_run
from tests.test_agent_tools_run import tool_answer
from tests.test_handbook_examples_guards import _notifications

__all__ = ["api", "llm"]  # fixtures, used by name

STEM = "recipes-guarded-run"
PATH, TEXT, EXAMPLES = page(STEM)
ANSWER = EXAMPLES["guarded-answer"].code
CALL = ("c%d", "get_artifact", {"artifact": "1"})


def _guard(client: TestClient, name: str, scope: str, scope_id: str | None, pipeline: Any) -> Any:
    """The guard of the page: made, published and attached."""
    definition = json.loads(EXAMPLES["guarded"].settings()[f"{name}.definition"])
    made = post(client, "/api/guards", **definition)
    published = client.post(f"/api/guards/{made['id']}/publish")
    assert published.status_code == 200, published.text
    attached = post(
        client,
        "/api/guard-attachments",
        guard_id=made["id"],
        pipeline_id=pipeline["id"],
        scope_type=scope,
        scope_id=scope_id,
    )
    return attached


def _build(client: TestClient, model: FakeLlm) -> dict[str, Any]:
    provider(client, model)
    agent = make_agent(client, EXAMPLES["guarded-look"], "Reader")
    look_spec: Spec = {
        "Read": ("agent", {"agent_id": agent["id"]}),
        "Board": ("openartifact_tool", {}),
    }
    look = build_definition(client, EXAMPLES["guarded-look"], look_spec, name="Look")
    report = build_definition(
        client,
        EXAMPLES["guarded-report"],
        {"Note": ("artifact", {"resource": "Comment"})},
        name="Report",
    )
    pipeline = build_recipe_pipeline(
        client, EXAMPLES["guarded"], [Stage("Gather", look), Stage("Publish", report)], {}
    )
    _guard(client, "AskGuard", "action", pipeline["stages"][0][1]["id"], pipeline)
    _guard(client, "TellGuard", "pipeline", None, pipeline)
    return pipeline


def _rounds(model: FakeLlm, calls: int) -> None:
    script(
        model,
        *[(200, tool_answer((CALL[0] % n, CALL[1], CALL[2]))) for n in range(1, calls + 1)],
        (200, completion(ANSWER)),
    )


def _comments(client: TestClient, task: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = client.get(f"/api/tasks/{task['id']}/comments").json()
    return found


def test_the_front_matter_follows_the_contract() -> None:
    check_front(STEM, 2395, "0.6.0")


def test_a_normal_run_goes_through_and_the_guards_stay_quiet(
    api: TestClient, llm: FakeLlm, tmp_path: Path
) -> None:
    pipeline = _build(api, llm)
    _rounds(llm, 1)
    made = start_and_wait(api, tmp_path, pipeline, title="Update the license file")
    assert check_flows(api, [Flow(EXAMPLES["guarded"], pipeline, {})], made) == 1
    assert [c for c in _comments(api, made.task) if c["kind"] == "question"] == []
    assert step_named(made.run, "Read")["data"]["iterations"] == 2
    assert api.get(f"/api/tasks/{made.task['id']}/activity").json()["items"] == [] or all(
        e["kind"] != "guard"
        for e in api.get(f"/api/tasks/{made.task['id']}/activity").json()["items"]
    )


def _start(
    client: TestClient, tmp_path: Path, pipeline: dict[str, Any], status: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    from tests.script_support import HostRuntime, use_runtime

    use_runtime(client, HostRuntime(tmp_path))
    task = make_task(client, "Update the license file")
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    return task, wait_for_run(client, task, status, timeout=60)


def test_an_agent_with_four_rounds_makes_the_guard_ask_and_an_approval_goes_on(
    api: TestClient, llm: FakeLlm, tmp_path: Path
) -> None:
    pipeline = _build(api, llm)
    _rounds(llm, 3)
    task, run = _start(api, tmp_path, pipeline, "stopped")
    assert run["note"] == EXAMPLES["guarded-stopped"].code
    (question,) = [c for c in _comments(api, task) if c["kind"] == "question"]
    assert question["body"] == EXAMPLES["guarded-question"].code and question["approval"] is True
    assert [c["body"] for c in _comments(api, task) if c["kind"] == "comment"] == []
    assert step_named(run, "Read")["data"]["iterations"] == 4
    answered = api.post(
        f"/api/tasks/{task['id']}/questions/{question['id']}/answer", json={"decision": "approve"}
    )
    assert answered.status_code == 201, answered.text
    done = wait_for_run(api, task, "done", lambda r: r["execution_id"] != run["execution_id"])
    assert [c["body"] for c in _comments(api, task) if c["kind"] == "comment"] == [
        "Summary: " + ANSWER
    ]
    assert "Read" not in [s["node_name"] for s in done["node_results"]], "Look did not run again"
    assert len(llm.completions()) == 4, "no further request to the model"


def test_an_agent_that_does_not_stop_fails_at_its_limit_and_the_pipeline_guard_notifies(
    api: TestClient, llm: FakeLlm, tmp_path: Path
) -> None:
    pipeline = _build(api, llm)
    queue = api.app.state.event_bus.subscribe()  # type: ignore[attr-defined]
    script(
        llm, *[(200, tool_answer((f"c{n}", "get_artifact", {"artifact": "1"}))) for n in range(8)]
    )
    task, run = _start(api, tmp_path, pipeline, "failed")
    reason = "The limit of 6 iterations was reached"
    read = step_named(run, "Read")
    assert (read["outcome"], read["reason"], read["error_kind"]) == (
        "fail",
        reason,
        "iterations_limit",
    )
    assert run["note"] == f'"Look" failed: {reason}' and f"`{reason}`" in TEXT
    sent = _notifications(api, queue)
    assert [n["text"] for n in sent] == [EXAMPLES["guarded-box"].code]
    entries = [
        e
        for e in api.get(f"/api/tasks/{task['id']}/activity").json()["items"]
        if e["kind"] == "guard"
    ]
    assert [(e["data"]["consequence"], e["data"]["detail"]) for e in entries] == [
        ("notify", "notified")
    ]
    assert len(llm.completions()) == 6, "the agent made six requests and no more"


def test_the_limit_of_the_agent_with_wrap_up_passes_with_a_note(
    api: TestClient, llm: FakeLlm, tmp_path: Path
) -> None:
    pipeline = _build(api, llm)
    detail = api.get("/api/agents/Reader").json()
    draft = {**detail["draft"], "on_limit": "wrap_up"}
    assert api.put(f"/api/agents/{detail['id']}/draft", json=draft).status_code == 200
    assert api.post(f"/api/agents/{detail['id']}/publish").status_code == 200
    script(
        llm,
        *[(200, tool_answer((f"c{n}", "get_artifact", {"artifact": "1"}))) for n in range(6)],
        (200, completion(ANSWER)),
    )
    _, run = _start(api, tmp_path, pipeline, "stopped")
    read = step_named(run, "Read")
    assert read["outcome"] == "pass" and read["reason"].startswith(
        "Note: the limit of 6 iterations was reached"
    )
    assert "`wrap_up`" in TEXT


def test_an_interval_guard_pauses_an_agent_while_it_works(
    migrated_settings: Settings, llm: FakeLlm, tmp_path: Path
) -> None:
    from openartifact.app import _create_app
    from tests.agent_support import HEADERS, SECURE

    settings = migrated_settings.model_copy(
        update={**SECURE, "guard_min_interval_seconds": 0.2, "http_allow_private_networks": True}
    )
    with TestClient(_create_app(settings)) as client:
        client.headers.update(HEADERS)
        pipeline = _build(client, llm)
        definition = json.loads(EXAMPLES["guarded"].settings()["StopGuard.definition"])
        assert definition["trigger"] == {"type": "interval", "every_seconds": 30}
        refused = client.post("/api/guards", json=definition)
        assert refused.status_code == 201, (
            "30 seconds is the minimum of an instance that kept its default"
        )
        assert Settings.model_fields["guard_min_interval_seconds"].default == 30
        assert "30 seconds unless it was changed" in TEXT
        definition["trigger"]["every_seconds"] = 1
        made = post(client, "/api/guards", **definition)
        assert client.post(f"/api/guards/{made['id']}/publish").status_code == 200
        action = pipeline["stages"][0][1]
        post(
            client,
            "/api/guard-attachments",
            guard_id=made["id"],
            pipeline_id=pipeline["id"],
            scope_type="action",
            scope_id=action["id"],
        )
        # every answer takes 2.5 s: the guard checks every second (its smallest interval), so a check always falls between round 5 and
        # round 6 with more than a second to spare, also on a slow machine
        slow = [
            (200, tool_answer((f"c{n}", "get_artifact", {"artifact": str(n)})), None, 2.5)
            for n in range(8)
        ]
        llm.script = list(slow)
        _task, run = _start(client, tmp_path, pipeline, "stopped")
        assert "`Paused by guard Stop a long agent fired at Look: round 1, ...`" in TEXT
        assert run["note"].startswith("Paused by guard Stop a long agent fired at Look:")
        assert 5 <= len(llm.completions()) <= 6
        assert "limit of 6" not in run["note"], (
            "the guard paused the run before the limit failed it"
        )


def test_the_labels_the_page_names_are_those_of_the_editor() -> None:
    import re

    en = json.loads(
        (Path(__file__).parent.parent / "openartifact/i18n/locales/en.json").read_text("utf-8")
    )
    labels = set(en.values())
    for shown in (
        "Agent rounds",
        "Ask the user",
        "Notify",
        "Rounds of the scope",
        "The run fails",
        "An action passed",
        "Add guard",
    ):
        assert shown in labels or shown.lower() in labels, shown
        assert shown in TEXT or shown.lower() in TEXT, shown
    assert re.search(r"Max iterations", TEXT) and re.search(r"On limit", TEXT)
