"""Chapter 16 of the handbook (``guards*.md``, ``automation-*.md``): the front matter of its pages follows the contract, the guards and rules the pages
write are built and run through the application, the notes, questions and messages the pages quote are the real ones, and the labels, ranges and
defaults the pages state are the ones of the code. Nothing here calls a model or the network."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.guards import condition_text
from openartifact.rules.catalog import BOARD, GUARD, LANE, RETENTION
from tests.handbook_examples import Block, check_page, parse_blocks, split_front_matter
from tests.helpers import (
    build_pipeline,
    graph_url,
    kind_of,
    link,
    make_task,
    post,
    wait_for_run,
    wait_until,
)
from tests.test_execution_nodes import _definition as node_definition
from tests.test_guards import (
    ATTACHMENTS,
    GUARDS,
    _activity,
    _at_least,
    _attach_to,
    _code_definition,
    _definition,
    _group,
    _guard_on,
    _looping_pipeline,
    _published,
)
from tests.test_history import HEADERS, TOKEN

ROOT = Path(__file__).parent.parent
HANDBOOK = ROOT / "docs" / "handbook"
PAGES = {
    "guards": 1600,
    "guards-basics": 1610,
    "guards-editor": 1620,
    "guards-inputs": 1625,
    "guards-conditions": 1630,
    "guards-consequences": 1640,
    "guards-runs": 1650,
    "automation-card-rules": 1660,
    "automation-retention": 1670,
    "automation-notifications": 1680,
    "guards-mistakes": 1690,
}
TEXTS = {name: (HANDBOOK / f"{name}.md").read_text(encoding="utf-8") for name in PAGES}
EN = json.loads((ROOT / "openartifact" / "i18n" / "locales" / "en.json").read_text("utf-8"))


def block(page: str, **attrs: str) -> Block:
    """The one fenced block of a page whose info string has these ``key=value`` words."""
    body = split_front_matter(TEXTS[page])[1]
    found = [b for b in parse_blocks(body) if all(b.attrs.get(k) == v for k, v in attrs.items())]
    assert len(found) == 1, f"{page}: {len(found)} blocks with {attrs}"
    return found[0]


def said(page: str, text: str) -> None:
    """The page says ``text`` in so many words."""
    assert text in TEXTS[page], f"{page}.md does not say {text!r}"


def en(key: str, **values: Any) -> str:
    """A text of the English dictionary of the editor, with its ``{name}`` parts filled."""
    text = str(EN[key])
    for name, value in values.items():
        text = text.replace("{" + name + "}", str(value))
    return text


@pytest.fixture
def client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    """A short minimum interval and a small cap are not set here: the application as the page describes it, with a token."""
    settings = migrated_settings.model_copy(
        update={"api_token": TOKEN, "secret_key": "k" * 40, "card_sweep_interval_seconds": 0}
    )
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        yield c


@pytest.fixture
def quick(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    """The same with a short minimum interval and the heartbeat spacing of half a second, for the pages that run an interval guard."""
    settings = migrated_settings.model_copy(
        update={
            "guard_min_interval_seconds": 0.2,
            "heartbeat_min_spacing_seconds": 0.5,
            "api_token": TOKEN,
            "secret_key": "k" * 40,
            "card_sweep_interval_seconds": 0,
        }
    )
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        yield c


# ── the pages ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", PAGES)
def test_the_front_matter_of_every_page_follows_the_contract(name: str) -> None:
    meta = check_page(HANDBOOK / f"{name}.md")
    assert (meta["id"], meta["order"]) == (name, PAGES[name])
    assert 1600 <= meta["order"] <= 1699


def test_every_page_of_the_chapter_is_in_the_index_and_in_the_chapter_page() -> None:
    index = (HANDBOOK / "index.md").read_text(encoding="utf-8")
    section = index.split("## 16 Guards and automation")[1].split("\n## ")[0]
    for name in PAGES:
        assert f"]({name}.md)" in section, name
        if name != "guards":
            assert f"]({name}.md)" in TEXTS["guards"], name
    assert "(guards.md)" in (HANDBOOK / "task-index.md").read_text(encoding="utf-8")


# ── what a guard can be, and what no guard or rule can do ─────────────


def test_a_guard_has_exactly_the_consequences_the_chapter_lists_and_none_starts_a_pipeline() -> (
    None
):
    keys = [c.key for c in GUARD.consequences]
    assert keys == ["pause", "abort", "continue", "run_action", "notify", "handover"]
    assert all(c.available for c in GUARD.consequences)
    labels = {
        "pause": "Pause the run",
        "abort": "Abort the run",
        "continue": "Continue (only record it)",
        "run_action": "Run the guard's action",
        "notify": "Notify",
        "handover": "Ask the user",
    }
    for key, label in labels.items():
        assert en(f"guards.consequence.{key}") == label
        said("guards-consequences", f"**{label}**")
    assert "start" not in " ".join(keys)
    # the actions of a card rule and of a retention rule: none starts a pipeline either
    for schema in (LANE, BOARD, RETENTION):
        assert not [c.key for c in schema.consequences if "start" in c.key or "run" in c.key]
    assert [c.key for c in RETENTION.consequences] == ["delete", "notify"]
    said("automation-notifications", "No consequence and no rule starts a pipeline")


def test_the_scopes_the_events_and_the_limits_of_a_definition_are_the_ones_of_the_pages() -> None:
    from openartifact.guards import schemas

    assert schemas.SCOPES == ("pipeline", "stage", "action", "definition", "node")
    assert schemas.EVENTS == ("enter", "pass", "error", "leave", "fail")
    assert (schemas.MAX_NAME, schemas.MAX_DESCRIPTION, schemas.MAX_ESCALATION_STEPS) == (
        120,
        500,
        10,
    )
    assert schemas.MAX_INTERVAL_SECONDS == 7 * 24 * 3600
    from openartifact.guards import service
    from openartifact.rules import tree

    assert (service.MAX_DEFINITIONS, service.MAX_GUARDS_PER_PIPELINE) == (1000, 100)
    assert (tree.MAX_DEPTH, tree.MAX_CONDITIONS) == (4, 50)
    for text in ("1,000", "100", "120", "500", "7 days", "50", "four levels"):
        assert text in TEXTS["guards-editor"] or text in TEXTS["guards-mistakes"], text
    for key, label in {
        "enter": "Entered (each round)",
        "pass": "An action passed",
        "error": "An action erred",
        "leave": "Left",
        "fail": "The run fails",
    }.items():
        said("guards-editor", f"**{label}**")
        assert f"`{key}`" in TEXTS["guards-basics"]
    # the form of the editor: the trigger kinds, the firing and the fallback the page names
    form = (ROOT / "openartifact" / "ui" / "forms" / "guard.yaml").read_text(encoding="utf-8")
    for label in (
        "On an event",
        "Every few seconds",
        "Check every (seconds)",
        "Held for (seconds)",
        "Quiet after firing (seconds)",
        "If its action fails",
        "Every time",
        "First time only",
        "Entered (each round)",
    ):
        assert label in form, label
        said("guards-editor", label.removesuffix(" (seconds)"))
    assert "default: 60" in form


# ── a first guard (guards-basics) ─────────────────────────────────────


def test_the_first_guard_of_the_page_pauses_the_loop_in_its_fifth_round(client: TestClient) -> None:
    definition = json.loads(block("guards-basics", guard="round-limit").text)
    pipeline, stage = _looping_pipeline(client)
    made = post(client, GUARDS, **definition)
    assert made["published_version"] is None  # a new guard is a draft and watches nothing
    unpublished = post(
        client,
        ATTACHMENTS,
        guard_id=made["id"],
        pipeline_id=pipeline["id"],
        scope_type="stage",
        scope_id=stage["id"],
    )
    assert unpublished["guard_published"] is False
    assert client.post(f"{GUARDS}/{made['id']}/publish").status_code == 200
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(client, task, "stopped", timeout=20)
    assert run["note"] == block("guards-basics", result="round-limit-note").text
    assert block("guards-consequences", result="pause-note").text == run["note"]
    (entry,) = _activity(client, task)
    assert (entry["data"]["outcome"], entry["data"]["facts"]["runs"], entry["data"]["event"]) == (
        "pause",
        5,
        "enter",
    )
    assert entry["data"]["guard_version"] == 1
    assert (entry["actor_kind"], entry["actor_name"]) == ("system", "Round limit")
    said("guards-basics", "Not published yet: it watches nothing until it is published.")
    assert en("guards.not_published_note") == (
        "Not published yet: it watches nothing until it is published."
    )


def test_an_unpublished_guard_watches_nothing_and_the_run_ends_by_the_step_limit(
    client: TestClient,
) -> None:
    """The cause the chapter names first for a guard that does nothing."""
    pipeline = build_pipeline(client, stages=1, name="Short")
    stage, action = pipeline["stages"][0]
    link(
        client,
        pipeline,
        action,
        node_definition(client, "artifact", operation="Add comment", text="ran"),
    )
    guard = post(client, GUARDS, **_definition(consequence="pause"))  # never published
    post(
        client,
        ATTACHMENTS,
        guard_id=guard["id"],
        pipeline_id=pipeline["id"],
        scope_type="stage",
        scope_id=stage["id"],
    )
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, "done")
    assert _activity(client, task) == []


# ── the library, versions (guards-editor) ─────────────────────────────


def test_publishing_discarding_and_deleting_answer_as_the_pages_say(client: TestClient) -> None:
    pipeline, stage = _looping_pipeline(client)
    guard, place = _guard_on(client, pipeline, "stage", stage["id"], name="Round limit")
    again = client.post(f"{GUARDS}/{guard['id']}/publish")
    assert (again.status_code, again.json()["detail"]) == (
        409,
        "Nothing changed since version 1: there is nothing new to publish",
    )
    said("guards-mistakes", "`Nothing changed since version 1: there is nothing new to publish`")
    detail = client.get(f"{GUARDS}/{guard['id']}/versions/7")
    assert (detail.status_code, detail.json()["detail"]) == (404, "Version 7 does not exist")
    said("guards-mistakes", "`Version 7 does not exist`")
    nothing = client.post(f"{GUARDS}/{guard['id']}/draft/discard")
    assert nothing.status_code == 409
    assert nothing.json()["detail"] == "The draft equals version 1: there is nothing to discard"
    said("guards-mistakes", "`The draft equals version 1: there is nothing to discard`")
    never = post(client, GUARDS, **_definition(name="Draft only"))
    discard = client.post(f"{GUARDS}/{never['id']}/draft/discard")
    assert discard.json()["detail"] == "Nothing is published yet: there is no version to go back to"
    said("guards-mistakes", "`Nothing is published yet: there is no version to go back to`")
    republish = client.post(f"{GUARDS}/{guard['id']}/versions/1/republish")
    assert republish.json()["detail"] == "Version 1 is the published one already"
    said("guards-mistakes", "`Version 1 is the published one already`")
    used = client.delete(f"{GUARDS}/{guard['id']}")
    assert (
        used.json()["detail"] == "The guard 'Round limit' is attached in 1 place: detach it first"
    )
    said("guards-mistakes", "`The guard 'Round limit' is attached in 1 place: detach it first`")
    assert client.delete(f"{ATTACHMENTS}/{place['id']}").status_code == 204
    assert client.delete(f"{GUARDS}/{guard['id']}").status_code == 204
    assert client.get(f"{GUARDS}/{guard['id']}").json()["detail"] == "Guard not found"
    assert (
        client.get(f"{ATTACHMENTS}/{place['id']}").json()["detail"] == "Guard attachment not found"
    )


# ── conditions and facts (guards-conditions) ──────────────────────────

#: The label the editor shows for a field of a guard condition, by key (the dictionary of the editor; the catalog keeps a copy that may differ).
FIELD_LABELS = {
    "runs": "Rounds of the scope",
    "elapsed": "Time in the scope",
    "idle": "Time without progress",
    "errors": "Errors (On Error)",
    "passes": "Passes (On Pass)",
    "last_status": "Last action",
    "guard.runs": "Times this guard fired",
    "cost": "Cost",
    "var.": "Result field",
    "agent.turns": "Agent rounds",
    "agent.tool_calls": "Agent tool calls",
    "agent.tool_errors": "Failed tool calls",
    "agent.repeat": "Same call in a row",
    "agent.same_tool": "Same tool in a row",
    "agent.repeat_total": "Same call in the run",
    "agent.tokens": "Agent tokens",
    "agent.idle": "Agent idle time",
    "agent.since_tool_call": "Time since tool call",
    "lane.": "Artifacts in lane",
}
OPERATOR_WORDS = {
    "at_least": "at least",
    "below": "below",
    "equals": "equals",
    "is": "is",
    "is_not": "is not",
}


def test_every_fact_of_the_catalog_is_on_the_page_with_its_label_key_and_operators() -> None:
    page = TEXTS["guards-conditions"]
    assert {f.key for f in GUARD.fields} == set(FIELD_LABELS)
    for spec in GUARD.fields:
        label = FIELD_LABELS[spec.key]
        row = next(line for line in page.splitlines() if line.startswith(f"| {label} |"))
        key = (
            spec.key + "NAME"
            if spec.key == "var."
            else spec.key + "ID"
            if spec.key == "lane."
            else spec.key
        )
        assert f"`{key}`" in row, (label, row)
        if spec.key not in ("var.", "lane.") and spec.kind != "choice":
            has = ("at least" in row, "below" in row, "equals" in row)
            assert has == tuple(op in spec.operators for op in ("at_least", "below", "equals")), row
    # the dictionary of the editor says the same labels
    for key, label in FIELD_LABELS.items():
        dotted = key.replace(".", "_") if key != "var." and key != "lane." else key.rstrip(".")
        assert en(f"guards.field.{dotted}") == label, key


def test_the_ranges_the_page_states_are_the_ranges_of_the_catalog() -> None:
    by_key = {f.key: f for f in GUARD.fields}
    for key in ("runs", "errors", "passes", "guard.runs", "agent.turns", "agent.tool_calls"):
        assert (by_key[key].minimum, by_key[key].maximum) == (0, 1_000_000)
    for key in ("elapsed", "idle", "agent.idle", "agent.since_tool_call"):
        assert (by_key[key].minimum, by_key[key].maximum) == (0, 30 * 24 * 3600)
        assert by_key[key].units == ("hours", "minutes", "seconds")
    assert (by_key["cost"].maximum, by_key["var."].minimum, by_key["var."].maximum) == (
        1e9,
        -1e12,
        1e12,
    )
    assert by_key["last_status"].options == ("pass", "error", "none")
    for text in (
        "0 to 1,000,000",
        "0 to 30 days",
        "0 to 1,000,000,000",
        "-1e12 to 1e12",
        "passed, erred, none yet",
    ):
        said("guards-conditions", text)
    assert en("guards.last_status.pass") == "passed"
    assert en("guards.last_status.error") == "erred"
    assert en("guards.last_status.none") == "none yet"


def test_the_condition_in_words_is_the_sentence_of_the_page() -> None:
    from openartifact.guards.schemas import GuardGroup

    group = GuardGroup.model_validate(_group(_at_least("runs", 5)))
    assert condition_text.sentence(group.items[0], {"runs": 5}) == (
        block("guards-conditions", result="condition-sentence").text
    )
    assert condition_text.MAX_NAMED == 3
    said("guards-conditions", "At most three tests are named")
    assert condition_text.span(14 * 60) == "14 min"
    said("guards-conditions", "14 min without progress")


def test_an_empty_condition_and_a_fact_that_does_not_exist_never_fire(client: TestClient) -> None:
    pipeline = build_pipeline(client, stages=1, name="Short")
    stage, action = pipeline["stages"][0]
    link(
        client,
        pipeline,
        action,
        node_definition(client, "artifact", operation="Add comment", text="ran"),
    )
    for name, when in (
        ("Empty", _group()),
        ("Empty group", _group(_group())),
        ("No agent", _group(_at_least("agent.turns", 0))),
        ("No cost", _group(_at_least("cost", 0))),
    ):
        _guard_on(client, pipeline, "stage", stage["id"], name=name, when=when, consequence="abort")
    _guard_on(
        client, pipeline, "stage", stage["id"], name="Control", when=_group(_at_least("runs", 1))
    )
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, "done")
    assert [e["data"]["guard"] for e in _activity(client, task)] == ["Control"]
    for text in ("A group with no test at all is **false**", "never fires", "**never fires**"):
        assert text in TEXTS["guards-conditions"]


def test_a_condition_on_a_lane_is_stored_by_the_id_of_the_lane(client: TestClient) -> None:
    lanes = {lane["title"]: lane["id"] for lane in client.get("/api/lanes").json()}
    made = post(client, GUARDS, **_definition(when=_group(_at_least("lane.Backlog", 1))))
    assert made["when"]["items"][0]["field"] == f"lane.{lanes['Backlog']}"
    bad = client.post(GUARDS, json=_definition(when=_group(_at_least("lane.Nope", 1))))
    assert bad.status_code == 422
    assert bad.json()["detail"] == "Unknown lane 'Nope'. Lanes: Backlog, In Progress, Done"
    said("guards-conditions", "`Unknown lane 'Nope'. Lanes: Backlog, In Progress, Done`")


#: The messages of the page "Guard messages and limits" for a condition or a definition that does not fit: what is sent, what the answer holds.
SAVE_MESSAGES = [
    (
        {"trigger": {"type": "event", "events": ["enter"]}, "consequence": "stop"},
        "unknown consequence 'stop': use pause, abort, continue, run_action, notify, handover",
    ),
    (
        {"when": _group({"type": "condition", "field": "runs", "op": "is", "value": 1})},
        "runs: the operator 'is' does not fit; use at_least, below, equals",
    ),
    ({"when": _group(_at_least("runs", -1))}, "runs: give a value from 0 to 1e+06"),
    (
        {
            "when": _group(
                {"type": "condition", "field": "last_status", "op": "is", "value": ["fine"]}
            )
        },
        "last_status: 'fine' is not one of pass, error, none",
    ),
    (
        {"when": _group(_at_least("var.Gain", 1))},
        "'var.Gain': name a result field as var.NAME (lower case letters, digits and _, starting with a letter)",
    ),
    (
        {"escalation": [{"from_firing": 1}]},
        "an escalation step says every N runs or every N seconds (one of them)",
    ),
    (
        {
            "escalation": [
                {"from_firing": 2, "every_runs": 1},
                {"from_firing": 1, "every_runs": 1},
            ]
        },
        "escalation steps go up by their first firing, each once",
    ),
    ({"name": "   "}, "a guard needs a name"),
    ({"scope_types": ["guard"]}, "A guard cannot watch a guard (no guards on guards)"),
]


@pytest.mark.parametrize(("change", "message"), SAVE_MESSAGES)
def test_a_guard_that_does_not_fit_is_refused_with_the_message_of_the_page(
    client: TestClient, change: dict[str, Any], message: str
) -> None:
    response = client.post(GUARDS, json={**_definition(), **change})
    assert response.status_code == 422
    assert message in response.text
    said("guards-mistakes", f"`{message}`")


def test_the_nesting_the_size_and_the_library_have_the_limits_of_the_page(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    deep: dict[str, Any] = _group(_at_least("runs", 1))
    for _ in range(4):
        deep = _group(deep)
    assert client.post(GUARDS, json=_definition(when=deep)).status_code == 422
    assert (
        "groups are nested too deep (at most 4 levels)"
        in client.post(GUARDS, json=_definition(when=deep)).text
    )
    many = _group(*[_at_least("runs", 1)] * 51)
    assert (
        "at most 50 conditions in a rule" in client.post(GUARDS, json=_definition(when=many)).text
    )
    assert (
        client.post(GUARDS, json=_definition(when=_group(*[_at_least("runs", 1)] * 50))).status_code
        == 201
    )
    for text in (
        "groups are nested too deep (at most 4 levels)",
        "at most 50 conditions in a rule",
    ):
        said("guards-mistakes", f"`{text}`")
        said("guards-conditions", text)
    from openartifact.guards import service

    monkeypatch.setattr(service, "MAX_DEFINITIONS", 2)
    assert client.post(GUARDS, json=_definition()).status_code == 201
    full = client.post(GUARDS, json=_definition())
    assert full.json()["detail"] == "The library holds at most 2 guards"
    said("guards-mistakes", "`The library holds at most 1000 guards`")
    assert "The library holds at most {MAX_DEFINITIONS} guards" in (
        ROOT / "openartifact" / "guards" / "service.py"
    ).read_text(encoding="utf-8")


# ── consequences (guards-consequences) ────────────────────────────────


def _notifications(client: TestClient, queue: Any) -> list[dict[str, Any]]:
    """The notifications that were sent since ``queue`` was made (nothing is stored: only the bus knows them)."""
    import asyncio

    async def drain() -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        while True:
            try:
                event = queue.get_nowait()
            except asyncio.QueueEmpty:
                return found
            if event is not None and event.type == "notification.sent":
                found.append(event.data)

    assert client.portal is not None
    result: list[dict[str, Any]] = client.portal.call(drain)
    return result


def _short_pipeline(
    client: TestClient, action_name: str = "Check", stages: int = 1
) -> dict[str, Any]:
    """Stages that each add a comment to the card; the first action is called ``action_name``."""
    pipeline = build_pipeline(client, stages=stages, name="Short")
    for number, (_stage, action) in enumerate(pipeline["stages"]):
        definition = node_definition(
            client, "artifact", operation="Add comment", text=f"Stage {number + 1} ran"
        )
        if number == 0:  # the scope of an action is named after the definition it runs
            client.patch(graph_url(definition), json={"name": action_name}).raise_for_status()
        link(client, pipeline, action, definition)
    return pipeline


def _comments(client: TestClient, task: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = client.get(f"/api/tasks/{task['id']}/comments").json()
    return found


def test_abort_fails_the_run_with_the_note_of_the_page(client: TestClient) -> None:
    pipeline, stage = _looping_pipeline(client)
    _guard_on(
        client,
        pipeline,
        "stage",
        stage["id"],
        name="Round limit",
        consequence="abort",
        when=_group(_at_least("runs", 5)),
    )
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(client, task, "failed", timeout=20)
    assert run["note"] == block("guards-consequences", result="abort-note").text


def test_continue_only_records_and_the_run_goes_on(client: TestClient) -> None:
    pipeline = _short_pipeline(client)
    action = pipeline["stages"][0][1]
    _guard_on(
        client,
        pipeline,
        "action",
        action["id"],
        name="Watcher",
        consequence="continue",
        trigger={"type": "event", "events": ["pass"]},
    )
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, "done")
    (entry,) = _activity(client, task)
    assert (entry["data"]["outcome"], entry["data"]["event"], entry["data"]["scope_label"]) == (
        "continue",
        "pass",
        "Check",
    )
    assert [c["body"] for c in _comments(client, task) if c["kind"] == "comment"] == ["Stage 1 ran"]


def test_a_guard_that_runs_an_action_passes_or_falls_back_as_the_page_says(
    client: TestClient,
) -> None:
    said("guards-consequences", "`its action passed: ANSWER`")
    # no action named: saving makes an empty guard action called "NAME (guard)"
    made = post(client, GUARDS, **_definition(name="Judge me", consequence="run_action"))
    assert made["action_id"]
    graph = next(a for a in client.get("/api/actions").json() if a["id"] == made["action_id"])
    assert graph["name"] == "Judge me (guard)" and graph["purpose"] == "guard"
    said("guards-consequences", '"NAME (guard)"')
    # an action for pipelines is refused
    plain = post(client, "/api/actions", name="Check")
    refused = client.post(GUARDS, json=_definition(consequence="run_action", action_id=plain["id"]))
    message = "'Check' is an action for pipelines: a guard runs a guard action (make one in the actions, or change its type there)"
    assert refused.status_code == 422 and refused.json()["detail"] == message
    said("guards-consequences", message.replace("'Check'", "'NAME'"))
    said("guards-mistakes", message)
    not_an_action = client.post(
        GUARDS, json=_definition(consequence="run_action", action_id=made["id"])
    )
    assert not_an_action.json()["detail"] == "The guard's action must be an action definition"
    said("guards-mistakes", "`The guard's action must be an action definition`")
    # the fallback: the action passes -> the run goes on, the action fails -> pause (the default), abort or continue
    for fallback, status in (("pause", "stopped"), ("abort", "failed"), ("continue", "done")):
        pipeline = _short_pipeline(client)
        action = pipeline["stages"][0][1]
        body = _code_definition(client, f"Fail {fallback}", "exit 1", purpose="guard")
        _guard_on(
            client,
            pipeline,
            "action",
            action["id"],
            name="Judge",
            consequence="run_action",
            fallback=fallback,
            action_id=body["id"],
            trigger={"type": "event", "events": ["pass"]},
        )
        task = make_task(client, fallback)
        post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
        wait_for_run(client, task, status)
        (entry,) = _activity(client, task)
        assert entry["data"]["detail"] == f"its action failed: Exit code 1; {fallback}"
    said("guards-consequences", "`its action failed: Exit code 1; pause`")
    pipeline = _short_pipeline(client)
    action = pipeline["stages"][0][1]
    body = _code_definition(client, "Passes", "echo fine", purpose="guard")
    _guard_on(
        client,
        pipeline,
        "action",
        action["id"],
        name="Judge",
        consequence="run_action",
        action_id=body["id"],
        trigger={"type": "event", "events": ["pass"]},
    )
    task = make_task(client, "passes")
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, "done")
    (entry,) = _activity(client, task)
    assert entry["data"]["outcome"] == "continue"
    assert entry["data"]["detail"].startswith("its action passed")
    assert entry["data"]["reason"].strip().endswith("fine")


def test_an_input_of_the_guard_action_that_cannot_be_given_is_quoted_as_the_binding_says_it() -> (
    None
):
    """ADR-177: the record of a firing whose action's input cannot be given (tests/test_guard_inputs.py runs it through the application)."""
    from openartifact.engine.context import ContextError, RunView, bind_inputs

    with pytest.raises(ContextError) as missing:
        bind_inputs(
            {"config": {"input_values": {}}},
            "Logic Health Guard",
            [{"name": "history", "type": "text", "required": True}],
            RunView(),
        )
    assert block("guards-consequences", result="input-missing").text == (
        f"its action failed: {missing.value}; pause"
    )
    with pytest.raises(ContextError) as gone:
        bind_inputs(
            {"config": {"input_values": {"history": "${input.x}"}}},
            "Logic Health Guard",
            [{"name": "history", "type": "text", "required": True}],
            RunView(),
        )
    # at the event "The run fails" the copy has no inputs: the page writes the name as NAME
    said(
        "guards-consequences",
        str(gone.value).split("${input.x}: ", 1)[1].replace("'x'", "'NAME'"),
    )


def test_the_messages_of_the_inputs_of_a_guards_action_are_the_ones_the_page_lists(
    client: TestClient,
) -> None:
    """ADR-177: each refusal of a place's values that guards-mistakes lists is the sentence of the 422 (tests/test_guard_attachment_inputs.py
    covers the rules; here the words of the table)."""
    from tests.test_guard_attachment_inputs import (
        _attach,
        _guard_action,
        _watched_action,
    )
    from tests.test_guard_attachment_inputs import _guard as _published_guard

    holder, _summarise = _watched_action(client)
    pausing = _published_guard(client, None, name="Pause only")
    judge = _published_guard(client, _guard_action(client, "Judge"))
    pipeline = build_pipeline(client, 1, name="Release")
    stage = pipeline["stages"][0][0]
    refused = [
        (
            _attach(client, pausing, holder, "definition", None, input_values={"history": "x"}),
            "The guard 'Pause only' runs no action that takes inputs",
        ),
        (
            _attach(client, judge, holder, "definition", None, input_values={"nope": "x"}),
            "The action 'Judge' declares no input 'nope' (its inputs: history, rounds)",
        ),
        (
            _attach(
                client,
                judge,
                holder,
                "definition",
                None,
                input_values={"history": "${secret:TOKEN}"},
            ),
            "The input 'history' cannot name a secret (${secret:NAME}): a guard's action reads its own "
            "credentials, and a mapping is shown and logged",
        ),
        (
            _attach(
                client,
                judge,
                pipeline,
                "stage",
                stage["id"],
                input_values={"history": "${input.x}"},
            ),
            "The input 'history' cannot read ${input.x} on a stage: only a guard on a node of an action knows "
            "the inputs and the loop of the action that runs",
        ),
        (
            _attach(
                client, judge, holder, "definition", None, input_values={"history": "x" * 100_001}
            ),
            "'input_values': the value of 'history' is a text of at most 100000 characters "
            "(the content length, Settings > Personal > Execution, Content length)",
        ),
        (
            _attach(
                client,
                judge,
                holder,
                "definition",
                None,
                input_values={f"i{n}": "x" for n in range(31)},
            ),
            "'input_values' maps at most 30 inputs",
        ),
    ]
    for response, message in refused:
        assert (response.status_code, response.json()["detail"]) == (422, message)
        said("guards-mistakes", f"`{message}`")


def test_the_guard_action_gets_the_variables_the_page_lists(client: TestClient) -> None:
    names = (
        "guard_name",
        "guard_firing",
        "guard_runs",
        "guard_elapsed",
        "guard_idle",
        "guard_errors",
        "guard_passes",
        "guard_last_status",
        "guard_execution",
        "guard_task",
    )
    for name in names:
        assert f"`{name}`" in TEXTS["guards-consequences"], name
    judge = (
        "import json, sys\nv = json.load(open('context.json'))['vars']\n"
        f"sys.exit(0 if all(k in v for k in {names!r}) and v['guard_name'] == 'Judge' and v['guard_firing'] == 1 else 1)"
    )
    pipeline = _short_pipeline(client)
    action = pipeline["stages"][0][1]
    body = _code_definition(client, "Vars", judge, "python", purpose="guard")
    _guard_on(
        client,
        pipeline,
        "action",
        action["id"],
        name="Judge",
        consequence="run_action",
        fallback="abort",
        action_id=body["id"],
        trigger={"type": "event", "events": ["pass"]},
    )
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(
        client, task, "done"
    )  # a missing variable would have made the fallback abort the run
    # its steps are not steps of the execution
    run = client.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]
    steps = client.get(f"/api/tasks/{task['id']}/executions/{run['id']}").json()["steps"]
    assert "Check" not in [s["node_name"] for s in steps if s["kind"] == "code"]


def test_notify_tells_you_once_and_the_ending_is_not_told_again(client: TestClient) -> None:
    pipeline = _short_pipeline(client)
    stage = pipeline["stages"][0][0]
    _guard_on(
        client,
        pipeline,
        "stage",
        stage["id"],
        name="Tell me",
        consequence="notify",
        trigger={"type": "event", "events": ["leave"]},
    )
    queue = client.app.state.event_bus.subscribe()  # type: ignore[attr-defined]
    task = make_task(client)
    started = post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, "done")
    sent = _notifications(client, queue)
    assert [(n["type"], n["text"]) for n in sent] == [("success", 'Rule "Tell me" was executed')]
    assert sent[0]["link"] == f"/artifacts/{task['number']}/executions/{started['execution_id']}"
    (entry,) = _activity(client, task)
    assert (entry["data"]["consequence"], entry["data"]["detail"]) == ("notify", "notified")
    assert en("notifications.rule.executed", name="Tell me") == sent[0]["text"]
    said(
        "guards-consequences",
        'A short green box appears on the pages that are open: `Rule "NAME" was executed`',
    )
    # the same run without the guard: the ending is told
    other = _short_pipeline(client)
    queue = client.app.state.event_bus.subscribe()  # type: ignore[attr-defined]
    again = make_task(client, "No guard")
    post(client, f"/api/tasks/{again['id']}/run", pipeline_id=other["id"])
    wait_for_run(client, again, "done")
    assert [n["text"] for n in _notifications(client, queue)] == [
        f"Execution #{again['number']} successful"
    ]


def test_a_dry_run_notifies_and_asks_nothing_and_says_so(client: TestClient) -> None:
    for consequence, record, note in (
        ("notify", "would notify (dry run)", None),
        ("handover", "would ask the user", "(dry run: would have asked the user)"),
    ):
        pipeline = _short_pipeline(client)
        action = pipeline["stages"][0][1]
        _guard_on(
            client,
            pipeline,
            "action",
            action["id"],
            name="Dry",
            consequence=consequence,
            trigger={"type": "event", "events": ["pass"]},
        )
        task = make_task(client, consequence)
        queue = client.app.state.event_bus.subscribe()  # type: ignore[attr-defined]
        post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"], dry_run=True)
        run = wait_for_run(client, task, "done" if note is None else "stopped")
        assert _activity(client, task)[0]["data"]["detail"] == record
        assert [n for n in _notifications(client, queue) if "Dry" in n["text"]] == []
        if note:
            assert note in run["note"]
            assert [c for c in _comments(client, task) if c["kind"] == "question"] == []
        said("guards-consequences", record if note is None else note)
    said("guards-consequences", "`would ask the user`")


def test_ask_the_user_writes_the_question_of_the_page_and_an_approval_goes_on(
    client: TestClient,
) -> None:
    pipeline = _short_pipeline(client, "Check", stages=2)
    action = pipeline["stages"][0][1]
    _guard_on(
        client,
        pipeline,
        "action",
        action["id"],
        name="Release check",
        consequence="handover",
        trigger={"type": "event", "events": ["pass"]},
        when=_group(_at_least("runs", 1)),
    )
    task = make_task(client, "Release")
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(client, task, "stopped")
    assert run["note"].startswith("Stopped by guard Release check fired at Check: round 1")
    assert run["note"].endswith(": waiting for your answer")
    (question,) = [c for c in _comments(client, task) if c["kind"] == "question"]
    assert question["body"] == block("guards-consequences", result="handover-question").text
    assert (question["author"], question["approval"]) == ("Release check", True)
    said(
        "guards-consequences",
        "`Stopped by guard NAME fired at SCOPE: FACTS: waiting for your answer`",
    )
    assert (en("tasks.approval.approve"), en("tasks.approval.reject")) == ("Approve", "Reject")
    answered = client.post(
        f"/api/tasks/{task['id']}/questions/{question['id']}/answer", json={"decision": "approve"}
    )
    assert answered.status_code == 201, answered.text
    wait_for_run(client, task, "done", lambda r: r["execution_id"] != run["execution_id"])
    bodies = [c["body"] for c in _comments(client, task) if c["kind"] == "comment"]
    assert bodies == ["Stage 1 ran", "Stage 2 ran"]  # what had passed did not run again
    # a second stop while the question is open does not ask again
    again = make_task(client, "Twice")
    post(client, f"/api/tasks/{again['id']}/run", pipeline_id=pipeline["id"])
    first = wait_for_run(client, again, "stopped")
    post(client, f"/api/tasks/{again['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, again, "stopped", lambda r: r["execution_id"] != first["execution_id"])
    assert len([c for c in _comments(client, again) if c["kind"] == "question"]) == 1
    assert _activity(client, again)[0]["data"]["detail"] == "a question of this run is still open"
    said("guards-consequences", "`a question of this run is still open`")


def test_ask_the_user_where_nothing_follows_asks_nothing(client: TestClient) -> None:
    pipeline = _short_pipeline(client)
    _guard_on(
        client,
        pipeline,
        "pipeline",
        None,
        name="Last",
        consequence="handover",
        trigger={"type": "event", "events": ["leave"]},
        when=_group(_at_least("runs", 1)),
    )
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, "done")
    assert [c for c in _comments(client, task) if c["kind"] == "question"] == []
    assert (
        _activity(client, task)[0]["data"]["detail"]
        == "nothing follows here: there is nothing to ask about"
    )
    said("guards-consequences", "`nothing follows here: there is nothing to ask about`")
    source = (ROOT / "openartifact" / "guards" / "monitor.py").read_text(encoding="utf-8")
    called = (
        "inside a called pipeline the run cannot go on after an answer: paused without a question"
    )
    assert called in source
    said("guards-consequences", f"`{called}`")


# ── how a guard works in a run (guards-runs) ──────────────────────────


@pytest.fixture
def capped(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    """A cap of two firings, so that the cap is reached in a short loop."""
    settings = migrated_settings.model_copy(
        update={"guard_max_firings": 2, "api_token": TOKEN, "secret_key": "k" * 40}
    )
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        yield c


def _rounds(client: TestClient, task: dict[str, Any], guard: str) -> list[int]:
    entries = reversed(_activity(client, task))
    return [e["data"]["facts"]["runs"] for e in entries if e["data"]["guard"] == guard]


def test_an_escalation_table_slows_a_guard_down_as_the_pages_say(client: TestClient) -> None:
    pipeline, stage = _looping_pipeline(client)
    _guard_on(
        client,
        pipeline,
        "stage",
        stage["id"],
        name="Observer",
        consequence="continue",
        escalation=[{"from_firing": 1, "every_runs": 5}, {"from_firing": 2, "every_runs": 3}],
    )
    _guard_on(
        client,
        pipeline,
        "stage",
        stage["id"],
        name="Limit",
        consequence="pause",
        when=_group(_at_least("runs", 12)),
    )
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, "stopped", timeout=20)
    assert _rounds(client, task, "Observer") == [5, 8, 11]
    said("guards-runs", "fires in round 5, then in round 8, then in round 11")
    said(
        "guards-editor",
        "fire in round 5 (its first firing), then not before round 8, then every 3 rounds",
    )
    # without a step it fires at every round, and "First time only" fires once
    pipeline, stage = _looping_pipeline(client)
    _guard_on(client, pipeline, "stage", stage["id"], name="Every", consequence="continue")
    _guard_on(
        client, pipeline, "stage", stage["id"], name="Once", consequence="continue", fire="once"
    )
    _guard_on(
        client,
        pipeline,
        "stage",
        stage["id"],
        name="Limit",
        consequence="pause",
        when=_group(_at_least("runs", 4)),
    )
    task = make_task(client, "again")
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, "stopped", timeout=20)
    assert _rounds(client, task, "Every") == [
        1,
        2,
        3,
        4,
    ]  # it is asked before the guard that pauses
    assert _rounds(client, task, "Once") == [1]


def test_the_cap_of_firings_is_recorded_once_and_the_guard_stays_quiet(capped: TestClient) -> None:
    pipeline, stage = _looping_pipeline(capped)
    _guard_on(capped, pipeline, "stage", stage["id"], name="Every", consequence="continue")
    _guard_on(
        capped,
        pipeline,
        "stage",
        stage["id"],
        name="Limit",
        consequence="pause",
        when=_group(_at_least("runs", 6)),
    )
    task = make_task(capped)
    post(capped, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(capped, task, "stopped", timeout=20)
    entries = [
        e["data"] for e in reversed(_activity(capped, task)) if e["data"]["guard"] == "Every"
    ]
    assert [(e["outcome"], e["facts"].get("runs")) for e in entries] == [
        ("continue", 1),
        ("continue", 2),
        ("capped", 3),
    ]
    assert entries[2]["detail"] == "the cap of 2 firings per scope and run is reached"
    assert en("tasks.activity.guard_capped", scope="Stage 1") == (
        "reached its cap of firings at Stage 1 and stays quiet in this run"
    )
    said("guards-runs", "reached its cap of firings at SCOPE and stays quiet in this run")
    said("guards-mistakes", "reached its cap of firings at SCOPE and stays quiet in this run")


def test_the_words_of_the_history_are_the_ones_of_the_dictionary() -> None:
    assert en(
        "tasks.activity.guard_fired", scope="Stage 1", outcome="paused the run", facts="round 8"
    ) == ("fired at Stage 1: paused the run (round 8)")
    for key in ("pause", "abort", "continue"):
        words = {
            "pause": "paused the run",
            "abort": "aborted the run",
            "continue": "the run went on",
        }[key]
        assert en(f"tasks.activity.guard_outcome.{key}") == words
        said("guards-runs", words)
    assert en("tasks.activity.guard_failed", scope="SCOPE", reason="REASON") == (
        "failed at SCOPE and the run went on: REASON"
    )
    said("guards-runs", "failed at SCOPE and the run went on: REASON")
    assert en("tasks.activity.guard_unavailable", scope="SCOPE") == (
        "fired at SCOPE, but its consequence is not available yet; the run went on"
    )
    said("guards-runs", "fired at SCOPE, but its consequence is not available yet; the run went on")
    assert en("tasks.activity.guard_answer", text="...") == ". It answered: ..."
    assert en("execution.flow_guards.summary.other", count=2, active=1) == "2 guards, 1 active"
    assert en("execution.flow_guards.fired", names="X") == "Fired in this run: X"
    assert en("execution_flow.guard_firings") == "What the guards did"
    said("guards-runs", "**What the guards did**")


def test_the_flow_of_an_execution_lists_the_firings_and_the_counters(client: TestClient) -> None:
    pipeline, stage = _looping_pipeline(client)
    _guard_on(
        client,
        pipeline,
        "stage",
        stage["id"],
        name="Limit",
        consequence="pause",
        when=_group(_at_least("runs", 3)),
    )
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(client, task, "stopped", timeout=20)
    flow = client.get(f"/api/tasks/{task['id']}/executions/{run['execution_id']}/flow").json()[
        "guards"
    ]
    assert [f["outcome"] for f in flow["firings"]] == ["pause"]
    assert flow["scopes"][f"|stage:{stage['id']}"]["runs"] == 3
    assert {"passes", "errors", "last_status", "active"} <= set(
        flow["scopes"][f"|stage:{stage['id']}"]
    )


def test_an_interval_guard_stops_the_running_node_and_the_record_names_the_event(
    quick: TestClient,
) -> None:
    pipeline = build_pipeline(quick, stages=1, name="Slow")
    _stage, action = pipeline["stages"][0]
    link(quick, pipeline, action, _code_definition(quick, "Sleeper", "sleep 8"))
    _guard_on(
        quick,
        pipeline,
        "action",
        action["id"],
        name="Stall",
        consequence="pause",
        trigger={"type": "interval", "every_seconds": 1},
        when=_group(_at_least("idle", 1)),
    )
    task = make_task(quick)
    post(quick, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(quick, task, "stopped", timeout=10)
    assert run["note"].startswith("Paused by guard Stall fired at ")
    (entry,) = _activity(quick, task)
    assert (entry["data"]["event"], entry["data"]["trigger"]) == ("interval", "interval")
    said("guards-runs", "The record of such a firing has the event `interval`.")


def test_a_node_is_named_in_a_firing_as_the_page_says(quick: TestClient) -> None:
    definition = _code_definition(quick, "Slow", "sleep 1")
    code = next(n for n in quick.get(graph_url(definition)).json()["nodes"] if n["kind"] == "code")
    guard = _published(
        quick,
        **_definition(
            name="Node watch", consequence="continue", trigger={"type": "event", "events": ["pass"]}
        ),
    )
    assert _attach_to(quick, guard, definition, "node", code["id"]).status_code == 201
    pipeline = build_pipeline(quick, stages=1, name="Holder")
    link(quick, pipeline, pipeline["stages"][0][1], definition)
    task = make_task(quick)
    post(quick, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(quick, task, "done")
    (entry,) = _activity(quick, task)
    assert entry["data"]["scope_label"] == f"node '{code['name']}' of action 'Slow'"
    said("guards-runs", "`node 'X' of action 'Y'`")


def test_the_heartbeat_answers_as_the_page_says(quick: TestClient) -> None:
    pipeline = build_pipeline(quick, stages=1, name="Beat")
    _stage, action = pipeline["stages"][0]
    link(quick, pipeline, action, _code_definition(quick, "Sleeper", "sleep 3"))
    _guard_on(
        quick,
        pipeline,
        "action",
        action["id"],
        name="Stall",
        consequence="abort",
        trigger={"type": "interval", "every_seconds": 1},
        when=_group(_at_least("idle", 100)),
    )
    task = make_task(quick)
    started = post(quick, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    url = f"/api/v1/executions/{started['execution_id']}/heartbeat"
    first = wait_until(
        lambda: quick.post(url, json={"note": "busy"}),
        lambda r: r.status_code == 200 and r.json()["count"] == 1,
    )
    assert set(first.json()) == {"execution_id", "at", "count"}
    close = quick.post(url, json={})
    assert (close.status_code, close.json()["detail"]) == (429, "At most one heartbeat per 0.5 s")
    assert (
        quick.post("/api/v1/executions/nothing/heartbeat", json={}).json()["detail"]
        == "Execution not found"
    )
    assert quick.post(url, json={"note": "x" * 201}).status_code == 422
    wait_for_run(quick, task, "done", timeout=10)
    over = quick.post(url, json={})
    assert (over.status_code, over.json()["detail"]) == (409, "The execution is not running")
    from openartifact.guards.monitor import GuardSettings

    assert GuardSettings().heartbeat_spacing_seconds == 1.0
    for text in (
        "`At most one heartbeat per 1 s`",
        "`Execution not found`",
        "`The execution is not running`",
        "200 characters",
    ):
        assert text in TEXTS["guards-mistakes"] or text in TEXTS["guards-runs"], text


def test_the_defaults_of_the_limits_are_the_ones_of_the_pages() -> None:
    settings = Settings()
    assert (
        settings.guard_min_interval_seconds,
        settings.guard_max_firings,
        settings.guard_timeout_seconds,
    ) == (30, 20, 600)
    assert settings.card_sweep_interval_seconds == 900
    assert settings.max_concurrent_runs == 8
    for text in (
        "30 seconds",
        "20",
        "600 seconds",
        "OPENARTIFACT_GUARD_MIN_INTERVAL_SECONDS",
        "OPENARTIFACT_GUARD_MAX_FIRINGS",
        "OPENARTIFACT_GUARD_TIMEOUT_SECONDS",
        "OPENARTIFACT_HEARTBEAT_MIN_SPACING_SECONDS",
    ):
        assert text in TEXTS["guards-mistakes"], text
    from openartifact.guards import monitor

    assert monitor.REASON_KEPT == 2000 and monitor.MAX_FIRINGS_KEPT == 100
    assert settings.heartbeat_min_spacing_seconds == 1.0


# ── attaching and the interval (guards-mistakes) ──────────────────────


def test_an_interval_shorter_than_the_minimum_is_refused(client: TestClient) -> None:
    short = client.post(GUARDS, json=_definition(trigger={"type": "interval", "every_seconds": 10}))
    assert short.status_code == 422
    assert (
        short.json()["detail"]
        == "An interval guard checks at most every 30 s (the minimum interval)"
    )
    said("guards-mistakes", "`An interval guard checks at most every 30 s (the minimum interval)`")
    assert (
        client.post(
            GUARDS, json=_definition(trigger={"type": "interval", "every_seconds": 30})
        ).status_code
        == 201
    )


def test_attaching_answers_with_the_messages_of_the_page(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    pipeline, stage = _looping_pipeline(client)
    other = build_pipeline(client, stages=1, name="Other")
    action = pipeline["stages"][0][1]
    guard = post(client, GUARDS, **_definition(name="Round limit", scope_types=["stage"]))
    body = {"guard_id": guard["id"], "pipeline_id": pipeline["id"], "scope_type": "stage"}
    assert client.post(ATTACHMENTS, json={**body, "scope_id": stage["id"]}).status_code == 201
    expected = {
        "The guard 'Round limit' is attached there already": client.post(
            ATTACHMENTS, json={**body, "scope_id": stage["id"]}
        ),
        "The guard 'Round limit' watches a stage, not a action": client.post(
            ATTACHMENTS, json={**body, "scope_type": "action", "scope_id": action["id"]}
        ),
        "The scope is not a stage of this pipeline": client.post(
            ATTACHMENTS, json={**body, "scope_id": other["stages"][0][0]["id"]}
        ),
    }
    for message, response in expected.items():
        assert response.status_code in (409, 422) and response.json()["detail"] == message
        said("guards-mistakes", f"`{message}`")
    narrowed = client.patch(f"{GUARDS}/{guard['id']}", json={"scope_types": ["pipeline"]})
    assert narrowed.json()["detail"] == "The guard is attached to a stage: detach it there first"
    said("guards-mistakes", "`The guard is attached to a stage: detach it there first`")
    # a node of an action definition that does not run as a step
    definition = _code_definition(client, "Holder", "true")
    trigger = kind_of(client, definition, "trigger")
    watch = _published(client, **_definition(name="Node watch"))
    refused = _attach_to(client, watch, definition, "node", trigger["id"])
    assert (
        refused.json()["detail"]
        == "A guard cannot watch a trigger node (it does not run as a step)"
    )
    said("guards-mistakes", "`A guard cannot watch a trigger node (it does not run as a step)`")
    from openartifact.guards import service

    monkeypatch.setattr(service, "MAX_GUARDS_PER_PIPELINE", 1)
    more = _published(client, **_definition(name="One more"))
    full = _attach_to(client, more, pipeline, "pipeline", None)
    assert full.json()["detail"] == "A graph has at most 1 guards"
    said("guards-mistakes", "`A graph has at most 100 guards`")
    assert "A graph has at most {MAX_GUARDS_PER_PIPELINE} guards" in (
        ROOT / "openartifact" / "guards" / "service.py"
    ).read_text("utf-8")


# ── card rules (automation-card-rules) ────────────────────────────────

DAY = 86400


def _when(field: str, op: str, value: Any) -> dict[str, Any]:
    return {
        "type": "group",
        "mode": "all",
        "items": [{"type": "condition", "field": field, "op": op, "value": value}],
    }


def _put_lane(client: TestClient, lane: str, *rules: dict[str, Any]) -> Any:
    return client.put(f"/api/lanes/{lane}/rules", json={"rules": list(rules)})


def _put_board(client: TestClient, *rules: dict[str, Any]) -> Any:
    return client.put("/api/board/rules", json={"rules": list(rules)})


def _marks(client: TestClient, card: dict[str, Any]) -> dict[str, Any]:
    return client.get(f"/api/tasks/{card['id']}").json()["marks"] or {}


def _lane_name(client: TestClient, card: dict[str, Any]) -> str:
    return str(client.get(f"/api/tasks/{card['id']}").json()["lane_name"])


def test_the_conditions_and_actions_of_the_page_are_those_of_the_catalog() -> None:
    from openartifact.rules.catalog import CARD_FIELDS

    page = TEXTS["automation-card-rules"]
    keys = {f.key for f in CARD_FIELDS}
    assert keys == {
        "lane",
        "state",
        "label",
        "in_lane",
        "idle",
        "age",
        "archived_for",
        "title",
        "body",
        "has_parent",
        "phase",
        "field.",
    }
    for spec in CARD_FIELDS:
        label = en(f"cards_rules.field.{spec.key.rstrip('.')}")
        row = next(line for line in page.splitlines() if line.startswith(f"| {label}"))
        assert f"`{spec.key}NAME`" in row if spec.key == "field." else f"`{spec.key}`" in row, row
        for op in spec.operators:
            word = {
                "is": "is",
                "is_not": "is not",
                "has": "has",
                "has_not": "does not have",
                "contains": "contains",
                "at_least": "is at least",
                "below": "is below",
            }[op]
            assert word in row, (spec.key, word)
    assert "lane" not in {f.key for f in LANE.fields}
    assert {c.key for c in LANE.consequences} == {
        "format",
        "archive",
        "label",
        "unmark",
        "colour",
        "phase",
        "set_state",
        "labels",
        "move",
        "notify",
        "set_done",
    }
    assert {c.key for c in BOARD.consequences} == {
        "archive",
        "delete",
        "label",
        "unmark",
        "colour",
        "format",
        "move",
        "notify",
    }
    shown = {
        "label": en("cards_rules.action.label"),
        "unmark": en("cards_rules.action.unmark"),
        "colour": en("cards_rules.action.colour"),
        "format": en("cards_rules.action.format"),
        "phase": en("cards_rules.action.phase"),
        "set_state": en("cards_rules.action.set_state"),
        "labels": en("cards_rules.action.labels"),
        "move": en("cards_rules.action.move"),
        "archive": en("cards_rules.action.archive"),
        "delete": en("cards_rules.action.delete"),
        "notify": en("cards_rules.action.notify"),
        "set_done": en("cards_rules.action.set_done"),
    }
    for key, label in shown.items():
        row = next(line for line in page.splitlines() if line.startswith(f"| `{key}` |"))
        assert f"**{label}**" in row, (key, row)
        lane, board = (
            ("yes" if key in {c.key for c in LANE.consequences} else "no"),
            ("yes" if key in {c.key for c in BOARD.consequences} else "no"),
        )
        if key == "set_done":
            lane = "old rules only"
        assert f"| {lane} | {board} |" in row, (key, row)


def test_the_limits_of_a_card_rule_are_the_ones_of_the_page(client: TestClient) -> None:
    from openartifact.tasks import card_rules, rule_moves

    assert (
        card_rules.MAX_RULES,
        card_rules.MAX_NAME,
        card_rules.MAX_LABEL,
        card_rules.MAX_ACTIONS,
    ) == (20, 80, 24, 6)
    assert (rule_moves.LOOP_MOVES, rule_moves.LOOP_WINDOW_SECONDS) == (5, 30.0)
    assert card_rules.TONES == ("green", "red", "yellow", "blue", "neutral")
    assert card_rules.FORMAT_EFFECTS == ("bold", "italic", "strikethrough", "underline")
    assert card_rules.PHASES == ("backlog", "in_progress", "done")
    for text in (
        "20 rules",
        "80 characters",
        "1 to 24 characters",
        "five moves of one card by rules within 30 seconds",
        "3,650 days",
        "every 15 minutes",
    ):
        said("automation-card-rules", text)
    rules = [{"when": _when("title", "contains", "x"), "actions": [{"action": "archive"}]}]
    assert _put_board(client, *rules * 20).status_code == 200
    assert _put_board(client, *rules * 21).status_code == 422
    seven = {
        "when": _when("title", "contains", "x"),
        "actions": [
            {"action": "label", "params": {"text": f"L{n}", "tone": "red"}} for n in range(7)
        ],
    }
    assert "a rule has 1 to 6 actions, not 7" in _put_board(client, seven).text
    named = {"name": "n" * 81, "actions": [{"action": "archive"}]}
    assert "the name is at most 80 characters" in _put_board(client, named).text


def test_a_lane_rule_moves_a_card_with_a_label_and_tells_you(client: TestClient) -> None:
    label = post(client, "/api/board/labels", name="bug")["labels"][-1]
    lanes = {lane["title"]: lane["id"] for lane in client.get("/api/lanes").json()}
    text = (
        block("automation-card-rules", rule="move-bugs")
        .text.replace("LABEL-ID", label["id"])
        .replace("LANE-ID", lanes["In Progress"])
    )
    rule = json.loads(text)
    queue = client.app.state.event_bus.subscribe()  # type: ignore[attr-defined]
    assert _put_lane(client, "Backlog", rule).status_code == 200
    broken = post(client, "/api/tasks", title="Broken", status="backlog", labels=["bug"])
    fine = post(client, "/api/tasks", title="Fine", status="backlog")
    assert (_lane_name(client, broken), _lane_name(client, fine)) == ("In Progress", "Backlog")
    sent = _notifications(client, queue)
    assert [(n["type"], n["text"]) for n in sent] == [("success", 'Rule "Bugs go on" was executed')]
    client.patch(f"/api/tasks/{fine['id']}", json={"labels": ["bug"]}).raise_for_status()
    assert (
        _lane_name(client, fine) == "In Progress"
    )  # after every saved change, not only at the creation


def test_a_board_rule_marks_and_frames_and_the_first_colour_wins(client: TestClient) -> None:
    rule = json.loads(block("automation-card-rules", rule="mark-hot").text)
    assert _put_board(client, rule).status_code == 200
    fine = post(client, "/api/tasks", title="Fine", status="backlog")
    other = post(client, "/api/tasks", title="Other", status="backlog")
    marks = _marks(client, fine)
    assert marks["labels"] == [{"text": "Hot", "tone": "red"}]
    assert marks["colour"] == {"tone": "red", "mode": "border"}
    assert _marks(client, other).get("labels", []) == []
    # the rule of the lane comes before the rule of the board
    lane_rule = {"actions": [{"action": "colour", "params": {"tone": "blue", "mode": "fill"}}]}
    assert _put_lane(client, "Backlog", lane_rule).status_code == 200
    assert _marks(client, fine)["colour"] == {"tone": "blue", "mode": "fill"}
    said(
        "automation-card-rules",
        "**the first rule that colours wins** (the rules of the card's lane before those of the board",
    )
    # taking a mark off wins, whatever the order
    unmark = {"actions": [{"action": "unmark", "params": {"text": "Hot"}}]}
    assert _put_lane(client, "Backlog", unmark).status_code == 200
    assert _marks(client, fine).get("labels", []) == []


def test_the_sweeper_archives_what_stays_too_long_and_saving_applies_the_rules(
    client: TestClient, migrated_settings: Settings
) -> None:
    db = migrated_settings.data_dir / migrated_settings.database_filename
    old, fresh = (post(client, "/api/tasks", title=t, status="backlog") for t in ("Old", "Fresh"))
    then = (datetime.now(UTC) - timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S.%f")
    with sqlite3.connect(db) as conn:
        conn.execute(
            "UPDATE tasks SET created_at = ?, updated_at = ? WHERE id = ?", (then, then, old["id"])
        )
        conn.execute("DELETE FROM task_activity WHERE task_id = ?", (old["id"],))
        conn.execute(
            "INSERT INTO task_activity (id, task_id, kind, actor_kind, actor_name, data, created_at) VALUES (?, ?, 'lane', 'user', 'You', '{}', ?)",
            (f"a-{old['id']}", old["id"], then),
        )
    rule = {"actions": [{"action": "archive"}], "when": _when("in_lane", "at_least", 14 * DAY)}
    assert _put_lane(client, "Backlog", rule).status_code == 200
    shown = {t["title"] for t in client.get("/api/tasks").json()}
    assert shown == {"Fresh"} and fresh["id"]
    assert {
        t["title"] for t in client.get("/api/tasks", params={"archived": "include"}).json()
    } == {"Old", "Fresh"}
    assert en("cards_rules.sweep_result", archive=2, delete=1, spared=1) == (
        "A pass now would archive 2 and delete 1 cards; 1 are spared."
    )
    said("automation-card-rules", '"A pass now would archive 2 and delete 1 cards; 1 are spared."')


def test_a_rule_that_deletes_needs_a_condition_starts_off_and_asks_twice(
    client: TestClient,
) -> None:
    from openartifact.tasks import card_rules as card_rules_module
    from openartifact.tasks.card_rules import Rule

    assert (
        Rule.model_validate(
            {"actions": [{"action": "delete"}], "when": _when("archived_for", "at_least", DAY)}
        ).enabled
        is False
    )
    refused = _put_board(client, {"actions": [{"action": "delete"}]})
    assert (
        "delete: give at least one condition (an empty rule would hit every archived card)"
        in refused.text
    )
    assert (
        en("cards_rules.delete_needs_condition")
        == "A rule that deletes needs at least one condition."
    )
    assert "delete" not in {c.key for c in LANE.consequences}
    assert en("cards_rules.confirm_delete.other", count=3) == (
        "These rules delete 3 archived cards for good. Press the button again to confirm."
    )
    source = (ROOT / "openartifact" / "tasks" / "card_rules.py").read_text(encoding="utf-8")
    assert '"it has child cards"' in source and '"it is being processed"' in source
    for text in (
        "A rule that deletes needs at least one condition.",
        "These rules delete 3 archived cards for good. Press the button again to confirm.",
        '"it has child cards", "it is being processed"',
        "What the rules deleted",
        "the last 100",
    ):
        said("automation-card-rules", text)
    assert card_rules_module.LOG_KEEP == 100


def test_the_messages_of_the_card_rules_page_are_the_real_ones(client: TestClient) -> None:
    quoted = [
        en("cards_rules.move_lane_missing"),
        en("components.rule_list.off_reason_loop"),
        en("cards_rules.labels_no_effect"),
        en("cards_rules.only_when_needs_condition"),
        en("cards_rules.rule_touches.other", count=3),
        en("tasks.activity.rule_move_skipped_processing", to="LANE"),
        en("tasks.activity.rule_move_skipped_cycle", to="LANE"),
    ]
    for text in quoted:
        said("automation-card-rules", text)
    assert (
        en("tasks.activity.rule_move_skipped_archived", to="LANE")
        == "did not move the card to LANE: it is archived"
    )
    said("automation-card-rules", "`...: it is archived`")
    label = {"actions": [{"action": "label", "params": {"tone": "red"}}]}
    assert _put_board(client, label).status_code == 422
    pages: dict[str, dict[str, Any]] = {
        "A rule asks for a label that does not exist.": {
            "when": _when("label", "has", ["nothing"]),
            "actions": [{"action": "archive"}],
        },
        "A rule sets a state that does not exist.": {
            "actions": [{"action": "set_state", "params": {"state": "x"}}]
        },
        "a rule can have the action colour only once (two of them would contradict each other)": {
            "actions": [
                {"action": "colour", "params": {"tone": "red"}},
                {"action": "colour", "params": {"tone": "blue"}},
            ]
        },
        "age: the operator 'contains' does not fit; use at_least, below": {
            "when": _when("age", "contains", 3),
            "actions": [{"action": "archive"}],
        },
        "in_lane: give seconds": {
            "when": _when("in_lane", "at_least", 5.5),
            "actions": [{"action": "archive"}],
        },
        "title: give a text of 1 to 120 characters": {
            "when": _when("title", "is", ""),
            "actions": [{"action": "archive"}],
        },
        "Notify needs another action that is carried out on a card: hide it, delete it, move it, set its state or labels (marks are only drawn, a rule with only marks is never executed)": {
            "actions": [
                {"action": "label", "params": {"text": "Hot", "tone": "red"}},
                {"action": "notify"},
            ]
        },
    }
    for message, rule in pages.items():
        response = _put_board(client, rule)
        assert response.status_code == 422 and message in response.text, (message, response.text)
        said("automation-card-rules", f"`{message}`")


def test_an_unnamed_rule_notifies_by_its_place_in_the_list(client: TestClient) -> None:
    from openartifact.notifications import Notifications

    queue = client.app.state.event_bus.subscribe()  # type: ignore[attr-defined]
    Notifications(client.app.state.event_bus).rule_executed(None, 2, link="/")  # type: ignore[attr-defined]
    assert [n["text"] for n in _notifications(client, queue)] == ["Rule 2 was executed"]
    said("automation-card-rules", "`Rule 2 was executed`")


# ── retention rules (automation-retention) ────────────────────────────

RETENTION_URL = "/api/settings/retention"


def _personal() -> list[dict[str, Any]]:
    """Every field of the form of the personal settings, as the manifest declares it."""
    import yaml

    form = yaml.safe_load(
        (ROOT / "openartifact" / "ui" / "forms" / "personal.yaml").read_text("utf-8")
    )
    return [
        dict(field, section=section["key"])
        for section in form["sections"]
        for field in section["fields"]
    ]


def _setting(label: str) -> dict[str, Any]:
    (found,) = [f for f in _personal() if f["label"].strip('"') == label]
    return found


def test_the_retention_conditions_and_actions_are_those_of_the_page() -> None:
    page = TEXTS["automation-retention"]
    assert [f.key for f in RETENTION.fields] == [
        "status",
        "started_by",
        "pipeline",
        "age",
        "position",
    ]
    for key in ("status", "started_by", "pipeline", "age", "position"):
        assert f"`{key}`" in page
    status, age, position = (RETENTION.field_for(k) for k in ("status", "age", "position"))
    assert status is not None and age is not None and position is not None
    assert status.options == ("done", "failed", "stopped")
    assert (age.minimum, age.maximum) == (60, 10 * 365 * 24 * 3600)
    assert position.maximum == 100_000
    for text in (
        "at least 60 seconds and at most 10 years",
        "1 to 100,000",
        "At most 20 rules",
        "at most 80 characters",
    ):
        said("automation-retention", text)
    for key in (
        "executions.retention_dialog.no_rules_nothing_happens_executions",
        "executions.retention_dialog.all_rules_are_off",
        "executions.retention_dialog.position_among_artifact_s_executions",
        "executions.retention_dialog.delete_execution",
    ):
        said("automation-retention", en(key).rstrip("."))
    assert (
        en("executions.retention_dialog.preview_deletes.other", count=2)
        == "2 executions match now: saving deletes them."
    )
    said("automation-retention", "2 executions match now: saving deletes them.")
    assert en("executions.retention_dialog.save_delete_matching", matching=2) == "Save and delete 2"
    said("automation-retention", "Save and delete 2")
    assert en("executions.retention_dialog.notify_help").startswith(
        "Shows a short box that says this rule was executed"
    )
    from openartifact.engine import retention

    assert (retention.MAX_RULES, retention.MAX_NAME) == (20, 80)


def test_the_example_of_the_retention_page_keeps_five_and_deletes_old_failures(
    client: TestClient,
) -> None:
    from tests.test_history_global import Seed

    seed = Seed(client)
    busy, quiet = make_task(client, "Busy"), make_task(client, "Quiet")
    now = datetime.now(UTC)
    busy_ids = [
        seed.add(busy, at=now - timedelta(hours=n), status="done") for n in range(10, 0, -1)
    ]  # oldest first: the newest have the highest numbers
    quiet_ids = {
        "old failure": seed.add(quiet, at=now - timedelta(days=9), status="failed"),
        "old done": seed.add(quiet, at=now - timedelta(days=8), status="done"),
        "new failure": seed.add(quiet, at=now - timedelta(hours=1), status="failed"),
    }
    body = json.loads(block("automation-retention", rule="keep-five").text)
    preview = client.post(f"{RETENTION_URL}/preview", json=body)
    assert preview.json()["matching"] == 6 and preview.json()["per_rule"] == [5, 1]
    saved = client.put(RETENTION_URL, json=body)
    assert saved.status_code == 200 and saved.json()["deleted"] == 6
    left = {
        item["id"] for item in client.get("/api/executions", params={"limit": 100}).json()["items"]
    }
    assert left == set(busy_ids[-5:]) | {quiet_ids["old done"], quiet_ids["new failure"]}
    stored = client.get(RETENTION_URL).json()["rules"]
    assert [(r["name"], r["action"], r["enabled"]) for r in stored] == [
        ("Keep five", "delete", True),
        ("Old failures", "delete", True),
    ]


def test_a_running_execution_is_never_deleted_and_an_empty_rule_deletes_nothing(
    client: TestClient,
) -> None:
    from tests.test_history_global import Seed

    seed = Seed(client)
    task = make_task(client)
    old = datetime.now(UTC) - timedelta(days=30)
    running = seed.add(task, at=old, status="running")
    seed.add(task, at=old, status="done")
    rule = {"when": _when("age", "older_than", 3600), "action": "delete"}
    assert client.put(RETENTION_URL, json={"rules": [rule]}).json()["deleted"] == 1
    assert {
        i["id"] for i in client.get("/api/executions", params={"limit": 100}).json()["items"]
    } == {running}
    empty = client.put(
        RETENTION_URL,
        json={
            "rules": [{"when": {"type": "group", "mode": "all", "items": []}, "action": "delete"}]
        },
    )
    assert empty.json()["deleted"] == 0
    said("automation-retention", "A running execution is never deleted.")
    said("automation-retention", "an empty rule deletes nothing")


def test_the_messages_of_the_retention_page_are_the_real_ones(client: TestClient) -> None:
    cases = {
        "status: 'running' is not one of done, failed, stopped (a running execution is never deleted)": {
            "when": _when("status", "is", ["running"]),
            "action": "delete",
        },
        "age: give seconds, 60 (a minute) or more": {
            "when": _when("age", "older_than", 5),
            "action": "delete",
        },
        "position: give how many of the newest to keep, 1 to 100000": {
            "when": _when("position", "beyond", 0),
            "action": "delete",
        },
        "unknown action 'explode': use delete, notify": {
            "when": _when("age", "older_than", 3600),
            "actions": [{"action": "explode"}],
        },
        "Notify needs another action that is carried out: delete the executions (a rule that deletes nothing is never executed)": {
            "when": _when("age", "older_than", 3600),
            "actions": [{"action": "notify"}],
        },
    }
    for message, rule in cases.items():
        response = client.put(RETENTION_URL, json={"rules": [rule]})
        assert response.status_code == 422 and message in response.text, (message, response.text)
        said("automation-retention", f"`{message}`")
    many = [{"when": _when("age", "older_than", 3600), "action": "delete"}] * 21
    assert (
        "List should have at most 20 items after validation, not 21"
        in client.put(RETENTION_URL, json={"rules": many}).text
    )
    said("automation-retention", "`List should have at most 20 items after validation, not 21`")
    assert client.get(RETENTION_URL).json()["rules"] == []  # nothing was stored
    for key in (
        "executions.retention_dialog.rules_could_not_be_saved",
        "executions.retention_dialog.complete_every_condition_value_missing",
    ):
        said("automation-retention", f"`{en(key)}`")
    ok = {
        "when": _when("age", "older_than", 3600),
        "actions": [{"action": "delete"}, {"action": "notify"}],
    }
    assert client.put(RETENTION_URL, json={"rules": [ok]}).status_code == 200


def test_the_data_storage_settings_are_those_of_the_page() -> None:
    page = TEXTS["automation-retention"]
    rows = {
        "Executions kept per artifact": ("storage_keep_executions", 0, 100000),
        "Longest stored output of a step": ("storage_step_output_kib", 1, 960),
        "Longest stored output of an execution": ("storage_run_output_kib", 1, 1024),
        "Empty step outputs after": ("storage_step_data_days", 1, 36500),
        "Workbench after archive": ("storage_workbench_days", 1, 36500),
        "Limit for the data of all executions": ("storage_run_data_mib", 1, 1000000),
        "Clean automatically": ("storage_clean_interval_hours", 1, 8760),
        "Warn when the database is larger than": ("storage_warn_mib", 1, 10000000),
    }
    for label, (key, low, high) in rows.items():
        field = _setting(label)
        assert (field["key"], field["min"], field["max"], field["section"]) == (
            key,
            low,
            high,
            "storage",
        )
        row = next(line for line in page.splitlines() if line.startswith(f"| {label} |"))
        assert f"{low} to {high:,}" in row, (label, row)
    assert _setting("Executions kept per artifact")["config"]["default_value"] == 50
    assert _setting("Longest stored output of a step")["config"]["default_value"] == 960
    assert _setting("Longest stored output of an execution")["config"]["default_value"] == 1024
    said("automation-retention", "the operator's number (50)")


# ── notifications and limits (automation-notifications) ───────────────


def test_the_notification_settings_are_those_of_the_page() -> None:
    page = TEXTS["automation-notifications"]
    expected = {
        "Success notifications stay for": ("notification_duration_success", 2, 60, 5),
        "Information notifications stay for": ("notification_duration_info", 2, 60, 5),
        "Warning notifications stay for": ("notification_duration_warning", 2, 60, 8),
        "Error notifications stay for": ("notification_duration_error", 2, 60, 8),
        "Notifications shown at once": ("notification_max_visible", 1, 10, 4),
    }
    for label, (key, low, high, default) in expected.items():
        field = _setting(label)
        assert (
            field["key"],
            field["min"],
            field["max"],
            field["config"]["default_value"],
            field["section"],
        ) == (key, low, high, default, "notifications")
        row = next(line for line in page.splitlines() if line.startswith(f"| {label} |"))
        assert row.endswith(f"| {default} |"), row
        assert f"{low} to {high}" in row
    assert en("notifications.more.other", count=3) == "+3 more"
    assert en("notifications.close") == "Close notification"
    for text in (
        "+N more",
        "Close notification",
        "An error never stays for good",
        "at most 200 characters",
    ):
        said("automation-notifications", text)
    assert "An error never stays for good" in _setting("Error notifications stay for")["help"]
    from openartifact import notifications

    assert (notifications.TEXT_LIMIT, notifications.TYPES) == (
        200,
        ("error", "success", "warning", "info"),
    )


def test_an_ending_execution_tells_you_its_number_and_nothing_else(client: TestClient) -> None:
    from openartifact.notifications import Notifications

    queue = client.app.state.event_bus.subscribe()  # type: ignore[attr-defined]
    told = Notifications(client.app.state.event_bus)  # type: ignore[attr-defined]
    for status in ("done", "failed", "stopped"):
        told.execution_ended(status, 12, "execution-id")
    sent = _notifications(client, queue)
    assert [(n["type"], n["text"], n["link"]) for n in sent] == [
        ("success", "Execution #12 successful", "/executions"),
        ("error", "Execution #12 failed", "/executions"),
        ("warning", "Execution #12 stopped", "/executions"),
    ]
    for key, status in (("done", "successful"), ("failed", "failed"), ("stopped", "stopped")):
        assert en(f"notifications.execution.{key}", number=12) == f"Execution #12 {status}"
    for text in (
        "`Execution #<number> successful`",
        "`Execution #<number> failed`",
        "`Execution #<number> stopped`",
    ):
        said("automation-notifications", text)
    # a link is a path of the application, never an address outside it
    from openartifact.notifications import clean_link

    with pytest.raises(ValueError, match="path of the application"):
        clean_link("https://example.com")
    said("automation-notifications", "never an address outside it")


def test_the_application_has_no_sound_no_desktop_notification_and_no_mail() -> None:
    code = ""
    for folder in ("static", "templates"):
        for path in (ROOT / "openartifact" / folder).rglob("*"):
            if path.suffix in (".js", ".html"):
                code += path.read_text(encoding="utf-8", errors="ignore")
    for word in (
        "new Audio",
        "AudioContext",
        "requestPermission",
        "new Notification(",
        ".mp3",
        ".wav",
    ):
        assert word not in code, word
    for path in (ROOT / "openartifact").rglob("*.py"):
        assert not re.search(
            r"^\s*(import|from) smtplib", path.read_text(encoding="utf-8"), re.M
        ), path
    for text in (
        "**No sound.**",
        "**No notification of the browser or of the desktop.**",
        "**No mail and no chat message",
    ):
        said("automation-notifications", text)


def test_the_run_limits_are_those_of_the_page() -> None:
    from openartifact.engine import limits

    expected = {
        "Steps per execution": (
            limits.MAX_STEPS_MIN,
            limits.MAX_STEPS_MAX,
            limits.MAX_STEPS_DEFAULT,
            "run_limits.steps_per_execution",
        ),
        "Items per list": (
            limits.LIST_MAX_ITEMS_MIN,
            limits.LIST_MAX_ITEMS_MAX,
            limits.LIST_MAX_ITEMS_DEFAULT,
            "run_limits.items_per_list",
        ),
        "Rounds per Repeat": (
            limits.LOOP_MAX_ROUNDS_MIN,
            limits.LOOP_MAX_ROUNDS_MAX,
            limits.LOOP_MAX_ROUNDS_DEFAULT,
            "run_limits.rounds_per_repeat",
        ),
        "Workbench files": (
            limits.WORKBENCH_MAX_FILES_MIN,
            limits.WORKBENCH_MAX_FILES_MAX,
            limits.WORKBENCH_MAX_FILES_DEFAULT,
            "run_limits.workbench_files",
        ),
        "Workbench file size": (
            limits.WORKBENCH_MAX_FILE_KIB_MIN,
            limits.WORKBENCH_MAX_FILE_KIB_MAX,
            limits.WORKBENCH_MAX_FILE_KIB_DEFAULT,
            "run_limits.workbench_file_size",
        ),
        "Workbench total size": (
            limits.WORKBENCH_MAX_TOTAL_KIB_MIN,
            limits.WORKBENCH_MAX_TOTAL_KIB_MAX,
            limits.WORKBENCH_MAX_TOTAL_KIB_DEFAULT,
            "run_limits.workbench_total_size",
        ),
    }
    page = TEXTS["automation-notifications"]
    for label, (low, high, default, key) in expected.items():
        assert en(key) == label
        row = next(line for line in page.splitlines() if line.startswith(f"| **{label}** |"))
        assert f"{low:,} to {high:,}" in row and row.rstrip().endswith(f"| {default:,} |"), row
    assert (limits.TIME_LIMIT_MIN, limits.TIME_LIMIT_MAX, limits.TIME_LIMIT_DEFAULT) == (
        0,
        10080,
        0,
    )
    assert en("run_limits.time_limit_per_execution") == "Time limit per execution"
    said("automation-notifications", "minutes, 0 (none) to 10,080")
    steps = block("automation-notifications", result="steps-message").text
    assert (
        steps
        == f"The pipeline does not come to an end: more than {limits.MAX_STEPS_DEFAULT} steps (Settings > Personal > Execution)"
    )
    source = (ROOT / "openartifact" / "engine" / "runner.py").read_text(encoding="utf-8")
    assert 'f"The execution took longer than its time limit of {minutes} minutes "' in source
    said(
        "automation-notifications",
        "`The execution took longer than its time limit of 30 minutes (Settings > Personal > Execution)`",
    )


def test_the_start_limits_are_those_of_the_page() -> None:
    parallel = _setting("Limit parallel executions")
    assert (parallel["min"], parallel["max"], parallel["section"], parallel["default"]) == (
        1,
        999,
        "stop",
        None,
    )
    assert _setting("Show the emergency stop")["default"] is False
    assert _setting("Quota")["section"] == "quota" and _setting("Quota")["default"] is None
    for text in (
        "Limit parallel executions",
        "1 to 999",
        "Weight of ...",
        "Show the emergency stop",
        "OPENARTIFACT_MAX_CONCURRENT_RUNS",
        "Runs at the same time",
    ):
        said("automation-notifications", text)
    assert en("run_limits.runs_at_the_same_time") == "Runs at the same time:"
    assert [en(f"settings.personal_page.tab_{t}") for t in ("general", "execution", "storage")] == [
        "General",
        "Execution",
        "Data storage",
    ]


# ── the texts of the editor that the pages quote ──────────────────────


def test_the_texts_of_the_editor_that_the_pages_quote_are_the_ones_of_the_dictionary() -> None:
    quoted: dict[str, list[str]] = {
        "guards-editor": [
            en("guards.empty"),
            en("guards.delete_blocked.other", count=2),
            en("guards.name_needed"),
            en("guards.fix_marked"),
            en("guards.used_note"),
            en("guards.not_published_note"),
            en("guards.event_needed"),
            en("guards.logic_off"),
            en("guards.preview_empty"),
            en("guards.preview_unattached"),
            en("guards.preview_none_running"),
            en("guards.preview_fires.other", count=1, running=2),
            en("guards.from_firing"),
            en("guards.every_amount"),
            en("guards.every_unit"),
            en("guards.add_step"),
            en("guards.remove_step"),
            en("guards.use_action"),
            en("guards.delete_question", name="NAME"),
            en("editor.navigation.back_guard"),
            "Used in N places",
            en("guards.panel.off"),
            en("guards.panel.not_published"),
            en("guards.tab_versions"),
            en("guards.save_draft"),
        ],
        "guards-basics": [
            en("guards.nothing_to_attach"),
            en("guards.add_a_guard"),
            en("guards.attach_guard"),
            en("guards.new_guard"),
            en("guards.attached_here"),
            en("guards.shield_tooltip.other", count=2),
            en("guards.not_published_note"),
        ],
        "guards-mistakes": [
            en("guards.name_needed"),
            en("guards.event_needed"),
            en("guards.fix_marked"),
            en("guards.condition_incomplete"),
            en("guards.summary.no_condition"),
            en("guards.not_published_note"),
        ],
    }
    for page, texts in quoted.items():
        for text in texts:
            assert text in TEXTS[page], (page, text)
    assert "This guard belongs to the action" in TEXTS["guards-basics"]
    assert en("guards.library") == "Guard library"
    tabs = [
        en("graph_list.tab_overview"),
        en("graph_list.tab_usage"),
        en("guards.tab_versions"),
        en("changes.tab"),
        en("guards.panel.tab_preview"),
    ]
    assert tabs == ["Overview", "Usage", "Versions", "Changes", "Preview"]
    for tab in tabs:
        assert f"**{tab}**" in TEXTS["guards-editor"]
    assert (
        en("guards.attach_after_save_stage", name="X")
        == "Saving adds it to the library and attaches it to the stage X."
    )
    assert en("guards.logic_off") in TEXTS["guards-editor"]
