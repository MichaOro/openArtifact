"""The action *Notify* of the rules: every family (the rules of a lane, of the board, the retention rules and the guards) tells the user, with one
notification of the type success, that one of its rules was executed. One notification per execution of a rule, never when the rule is off, never
for a dry run or a hidden card, never with text of a card, and a failure to notify never fails the rule."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from openartifact import i18n
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import retention
from openartifact.events import EventBus
from openartifact.notifications import EVENT, Notifications
from openartifact.rules.catalog import BOARD, GUARD, LANE, RETENTION
from openartifact.tasks.card_rules import Rule
from tests.helpers import (
    build_pipeline,
    make_task,
    post,
    wait_for_run,
    wait_until,
)
from tests.test_history import HEADERS, TOKEN
from tests.test_history_global import Seed

Published = list[tuple[str, dict[str, Any]]]
NOTIFY = {"action": "notify"}


@pytest.fixture
def client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(
        update={"api_token": TOKEN, "secret_key": "k" * 40, "card_sweep_interval_seconds": 0}
    )
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        yield c


@pytest.fixture
def db(migrated_settings: Settings) -> Path:
    return migrated_settings.data_dir / migrated_settings.database_filename


@pytest.fixture
def published(client: TestClient) -> Published:
    events: Published = []
    bus = client.app.state.event_bus  # type: ignore[attr-defined]
    original = bus.publish

    def spy(event_type: str, data: dict[str, Any]) -> Any:
        events.append((event_type, data))
        return original(event_type, data)

    bus.publish = spy
    return events


def sent(published: Published) -> list[dict[str, Any]]:
    return [data for name, data in published if name == EVENT]


def titled(title: str) -> dict[str, Any]:
    return {
        "type": "group",
        "mode": "all",
        "items": [{"type": "condition", "field": "title", "op": "contains", "value": title}],
    }


def lane_ids(client: TestClient) -> dict[str, str]:
    return {lane["title"]: lane["id"] for lane in client.get("/api/lanes").json()}


def add_lane(client: TestClient, title: str) -> str:
    assert client.post("/api/lanes", json={"title": title}).status_code in (200, 201)
    return lane_ids(client)[title]


def card(client: TestClient, title: str, lane: str = "Backlog", **extra: Any) -> dict[str, Any]:
    reply = client.post("/api/tasks", json={"title": title, "status": lane, **extra})
    assert reply.status_code == 201, reply.text
    return cast(dict[str, Any], reply.json())


def put_lane(client: TestClient, lane: str, *rules: dict[str, Any]) -> Any:
    return client.put(f"/api/lanes/{lane}/rules", json={"rules": list(rules)})


def put_board(client: TestClient, *rules: dict[str, Any]) -> Any:
    return client.put("/api/board/rules", json={"rules": list(rules)})


def archive_rule(when: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
    return {
        "actions": [{"action": "archive", "params": {}}, NOTIFY],
        **({"when": when} if when else {}),
        **extra,
    }


def move_rule(target: str, when: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
    return {
        "actions": [{"action": "move", "params": {"lane_id": target}}, NOTIFY],
        **({"when": when} if when else {}),
        **extra,
    }


# ── the service ───────────────────────────────────────────────────────


def test_a_named_rule_is_a_success_with_its_name_and_the_link() -> None:
    bus = EventBus()
    queue = bus.subscribe()
    Notifications(bus).rule_executed("Tidy up", 2, link="/executions")
    data = queue.get_nowait().data  # type: ignore[union-attr]
    assert (data["type"], data["kind"]) == ("success", "rule.executed")
    assert data["params"] == {"name": "Tidy up"}
    assert data["text"] == 'Rule "Tidy up" was executed'
    assert data["link"] == "/executions"


def test_an_unnamed_rule_is_called_what_the_list_of_rules_calls_it() -> None:
    bus = EventBus()
    queue = bus.subscribe()
    Notifications(bus).rule_executed(None, 3, link="/")
    data = queue.get_nowait().data  # type: ignore[union-attr]
    assert (data["type"], data["kind"]) == ("success", "rule.executed_unnamed")
    assert data["params"] == {"number": 3}
    assert data["text"] == f"{i18n.t('components.rule_set.rule', number=3)} was executed"
    assert data["text"] == "Rule 3 was executed"


def test_a_blank_name_is_no_name() -> None:
    bus = EventBus()
    queue = bus.subscribe()
    Notifications(bus).rule_executed("   ", 1, link="/")
    assert queue.get_nowait().data["kind"] == "rule.executed_unnamed"  # type: ignore[union-attr]


def test_a_notification_that_cannot_be_sent_is_swallowed() -> None:
    class Broken(EventBus):
        def publish(self, event_type: str, data: dict[str, Any]) -> Any:
            raise RuntimeError("the bus is broken")

    Notifications(Broken()).rule_executed("Tidy up", 1, link="/")  # does not raise
    Notifications(EventBus()).rule_executed(
        "Tidy up", 1, link="//evil.example"
    )  # a bad link neither


@pytest.mark.parametrize("language", ["en", "de"])
def test_both_kinds_have_a_text_in_the_dictionary(language: str) -> None:
    named = i18n.t("notifications.rule.executed", language, name="Aufräumen")
    unnamed = i18n.t("notifications.rule.executed_unnamed", language, number=4)
    assert "Aufräumen" in named and "4" in unnamed
    assert "notifications.rule" not in named + unnamed
    if language == "de":
        assert "ausgeführt" in named and "ausgeführt" in unnamed


# ── the catalog and the rules as saved ────────────────────────────────


@pytest.mark.parametrize("schema", [LANE, BOARD, RETENTION, GUARD])
def test_every_family_offers_notify_as_an_available_consequence(schema: Any) -> None:
    spec = schema.consequence("notify")
    assert spec is not None and spec.available is True and spec.needs is None


def test_the_schemas_endpoint_lists_notify_for_each_family(client: TestClient) -> None:
    schemas = {s["purpose"]: s for s in client.get("/api/rules/schemas").json()}
    for purpose in ("lane", "board", "retention", "guard"):
        found = {c["key"]: c for c in schemas[purpose]["consequences"]}
        assert found["notify"]["available"] is True and found["notify"]["needs"] is None


def test_a_card_rule_may_carry_notify_with_an_action_that_is_executed() -> None:
    for acting in (
        {"action": "archive"},
        {"action": "move", "params": {"lane_id": "x"}},
        {"action": "labels", "params": {"labels": {"l": "add"}}},
        {"action": "set_state", "params": {"state": "s"}},
    ):
        rule = Rule.model_validate({"actions": [acting, NOTIFY]})
        assert [a.action for a in rule.actions] == [acting["action"], "notify"]


@pytest.mark.parametrize(
    ("actions", "message"),
    [
        ([NOTIFY], "Notify needs another action"),
        ([{"action": "label", "params": {"text": "Old", "tone": "red"}}, NOTIFY], "Notify needs"),
        ([{"action": "archive"}, NOTIFY, NOTIFY], "only once"),
        ([{"action": "archive"}, {"action": "notify", "params": {"type": "error"}}], "unknown"),
    ],
)
def test_a_notify_that_has_nothing_to_tell_or_a_setting_is_refused(
    actions: list[dict[str, Any]], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        Rule.model_validate({"actions": actions})


def test_the_places_accept_notify_and_say_so_when_they_save(client: TestClient) -> None:
    assert put_lane(client, "Backlog", archive_rule(titled("x"))).status_code == 200
    assert put_board(client, archive_rule(titled("x"))).status_code == 200
    refused = put_board(client, {"actions": [NOTIFY]})
    assert refused.status_code == 422 and "Notify needs another action" in refused.text


def test_a_retention_rule_notifies_only_with_the_action_that_deletes() -> None:
    both = retention.Rule.model_validate({"actions": [{"action": "delete"}, NOTIFY]})
    assert [a.action for a in both.actions] == ["delete", "notify"]
    assert both.model_dump(mode="json")["action"] == "delete"  # the first action stays where it was
    with pytest.raises(ValidationError, match="Notify needs another action"):
        retention.Rule.model_validate({"actions": [NOTIFY]})
    with pytest.raises(ValidationError, match="unknown action"):
        retention.Rule.model_validate({"actions": [{"action": "delete"}, {"action": "tell"}]})
    old = retention.Rule.model_validate({"action": "delete"})  # the shape before: one action
    assert [a.action for a in old.actions] == ["delete"]


# ── lane and board rules: where a rule is executed ────────────────────


def test_a_move_by_a_lane_rule_with_notify_sends_one_success_that_links_to_the_card(
    client: TestClient, published: Published
) -> None:
    review = add_lane(client, "Review")
    assert (
        put_lane(client, "Backlog", move_rule(review, titled("go"), name="Send on")).status_code
        == 200
    )
    stay = card(client, "stay")
    moved = card(client, "go now")
    assert client.get(f"/api/tasks/{moved['id']}").json()["lane_name"] == "Review"
    assert client.get(f"/api/tasks/{stay['id']}").json()["lane_name"] == "Backlog"
    (note,) = sent(published)
    assert (note["type"], note["kind"]) == ("success", "rule.executed")
    assert note["text"] == 'Rule "Send on" was executed'
    assert note["link"] == f"/?artifact={moved['number']}"


def test_an_unnamed_rule_says_its_place_in_its_list(
    client: TestClient, published: Published
) -> None:
    review = add_lane(client, "Review")
    never = move_rule(review, titled("never-matches-anything"))
    assert put_lane(client, "Backlog", never, move_rule(review, titled("go"))).status_code == 200
    card(client, "go now")
    (note,) = sent(published)
    assert (note["kind"], note["params"]) == ("rule.executed_unnamed", {"number": 2})
    assert note["text"] == "Rule 2 was executed"


def test_a_board_rule_counts_in_the_list_of_the_board(
    client: TestClient, published: Published
) -> None:
    review = add_lane(client, "Review")
    assert put_board(client, move_rule(review, titled("go"), name="Everywhere")).status_code == 200
    made = card(client, "go now", "In Progress")
    (note,) = sent(published)
    assert note["text"] == 'Rule "Everywhere" was executed'
    assert note["link"] == f"/?artifact={made['number']}"


def test_a_rule_that_is_off_or_has_no_notify_sends_nothing(
    client: TestClient, published: Published
) -> None:
    review = add_lane(client, "Review")
    silent = {"actions": [{"action": "move", "params": {"lane_id": review}}], "when": titled("go")}
    assert put_lane(client, "Backlog", silent).status_code == 200
    card(client, "go quietly")
    assert (
        put_lane(client, "Backlog", move_rule(review, titled("go"), enabled=False)).status_code
        == 200
    )
    made = card(client, "go on")
    assert client.get(f"/api/tasks/{made['id']}").json()["lane_name"] == "Backlog"
    assert sent(published) == []


def test_a_card_that_comes_into_a_lane_with_entry_rules_and_notify_sends_one_each(
    client: TestClient, published: Published
) -> None:
    assert client.post("/api/board/labels", json={"name": "Seen"}).status_code in (200, 201)
    labels = client.get("/api/board/labels").json()["labels"]
    label_id = next(x["id"] for x in labels if x["name"] == "Seen")
    entry = {"actions": [{"action": "labels", "params": {"labels": {label_id: "add"}}}, NOTIFY]}
    assert put_lane(client, "Backlog", {**entry, "name": "Mark"}).status_code == 200
    first, second = card(client, "one"), card(client, "two")
    notes = sent(published)
    assert [n["link"] for n in notes] == [
        f"/?artifact={first['number']}",
        f"/?artifact={second['number']}",
    ]
    assert {n["text"] for n in notes} == {'Rule "Mark" was executed'}


def test_the_sweeper_sends_one_per_archived_card_and_the_link_is_the_card(
    client: TestClient, published: Published
) -> None:
    cards = [card(client, f"old {i}") for i in range(3)]
    other = card(client, "fresh")
    assert (
        put_lane(client, "Backlog", archive_rule(titled("old"), name="Shelve")).status_code == 200
    )
    notes = sent(published)
    assert len(notes) == 3 and {n["text"] for n in notes} == {'Rule "Shelve" was executed'}
    assert {n["link"] for n in notes} == {f"/?artifact={c['number']}" for c in cards}
    assert client.get(f"/api/tasks/{other['id']}").json()["archived_at"] is None
    client.post("/api/board/rules/sweep")
    assert len(sent(published)) == 3, "a card that is archived is not executed on again"


def test_a_sweep_that_only_reports_sends_nothing(client: TestClient, published: Published) -> None:
    card(client, "old one")
    assert (
        put_lane(client, "Backlog", archive_rule(titled("old"), enabled=False)).status_code == 200
    )
    assert put_lane(client, "Backlog", archive_rule(titled("old"))).status_code == 200
    published.clear()
    made = card(client, "old two")
    dry = client.post("/api/board/rules/sweep", params={"dry_run": "true"}).json()
    assert dry["archive"] == 1
    assert client.get(f"/api/tasks/{made['id']}").json()["archived_at"] is None
    assert sent(published) == []


def test_a_deleted_card_is_gone_so_the_link_is_the_board(
    client: TestClient, published: Published, db: Path
) -> None:
    made = card(client, "old news")
    then = (datetime.now(UTC) - timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S.%f")
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE tasks SET archived_at = ? WHERE id = ?", (then, made["id"]))
    rule = {
        "actions": [{"action": "delete", "params": {}}, NOTIFY],
        "when": titled("old"),
        "enabled": True,
        "name": "Clear out",
    }
    assert put_board(client, rule).status_code == 200
    assert client.get(f"/api/tasks/{made['id']}").status_code == 404
    (note,) = sent(published)
    assert note["text"] == 'Rule "Clear out" was executed' and note["link"] == "/"


def test_a_failure_to_notify_neither_fails_nor_undoes_the_rule(
    client: TestClient, published: Published
) -> None:
    bus = client.app.state.event_bus  # type: ignore[attr-defined]
    spy = bus.publish

    def refusing(event_type: str, data: dict[str, Any]) -> Any:
        if event_type == EVENT:
            raise RuntimeError("the bus is broken")
        return spy(event_type, data)

    bus.publish = refusing
    review = add_lane(client, "Review")
    assert put_lane(client, "Backlog", move_rule(review, titled("go"))).status_code == 200
    made = card(client, "go now")
    assert client.get(f"/api/tasks/{made['id']}").json()["lane_name"] == "Review"
    assert put_lane(client, "Review", archive_rule(titled("go"))).status_code == 200
    assert client.get(f"/api/tasks/{made['id']}").json()["archived_at"] is not None


def test_a_hidden_technical_card_sends_nothing(
    client: TestClient, published: Published, db: Path
) -> None:
    review = add_lane(client, "Review")
    assert put_lane(client, "Backlog", move_rule(review, titled("go"))).status_code == 200
    quiet = card(client, "quiet")
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE tasks SET technical = 1 WHERE id = ?", (quiet["id"],))
    published.clear()
    assert (
        client.patch(f"/api/tasks/{quiet['id']}", json={"title": "go quietly"}).status_code == 200
    )
    assert sent(published) == []


def test_the_text_of_a_rule_notification_carries_nothing_of_the_card(
    client: TestClient, published: Published
) -> None:
    review = add_lane(client, "Review")
    assert put_lane(client, "Backlog", move_rule(review, titled("go"))).status_code == 200
    card(client, "go sk-live-TITLESECRET", body="password=hunter2-BODYSECRET")
    (note,) = sent(published)
    everything = json.dumps(note)
    assert "TITLESECRET" not in everything and "hunter2" not in everything


# ── retention ─────────────────────────────────────────────────────────


def _retention_rule(**extra: Any) -> dict[str, Any]:
    when = {
        "type": "group",
        "mode": "all",
        "items": [{"type": "condition", "field": "age", "op": "older_than", "value": 86400}],
    }
    return {"when": when, "actions": [{"action": "delete"}, NOTIFY], **extra}


@pytest.fixture
def old_executions(client: TestClient) -> list[str]:
    seed = Seed(client)
    task = make_task(client, "Alpha")
    then = datetime.now(UTC) - timedelta(days=5)
    return [seed.add(task, at=then + timedelta(minutes=i), status="done") for i in range(3)]


def test_a_retention_run_is_one_notification_however_many_executions_it_deletes(
    client: TestClient, published: Published, old_executions: list[str]
) -> None:
    saved = client.put("/api/settings/retention", json={"rules": [_retention_rule(name="Tidy up")]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["deleted"] == 3
    (note,) = sent(published)
    assert (note["type"], note["kind"]) == ("success", "rule.executed")
    assert note["text"] == 'Rule "Tidy up" was executed'
    assert note["link"] == "/executions"


def test_a_retention_rule_that_matches_nothing_or_is_off_or_does_not_notify_is_silent(
    client: TestClient, published: Published, old_executions: list[str]
) -> None:
    nothing = {
        "type": "group",
        "mode": "all",
        "items": [{"type": "condition", "field": "status", "op": "is", "value": ["failed"]}],
    }
    quiet = {**_retention_rule(), "actions": [{"action": "delete"}], "name": "Quiet"}
    for rules in (
        [_retention_rule(when=nothing)],
        [_retention_rule(enabled=False)],
        [quiet],
    ):
        saved = client.put("/api/settings/retention", json={"rules": rules})
        assert saved.status_code == 200, saved.text
    assert sent(published) == []


def test_each_retention_rule_that_executed_tells_by_its_own_name_and_place(
    client: TestClient, published: Published, old_executions: list[str]
) -> None:
    nothing = {
        "type": "group",
        "mode": "all",
        "items": [{"type": "condition", "field": "status", "op": "is", "value": ["failed"]}],
    }
    rules = [_retention_rule(when=nothing, name="First"), _retention_rule()]
    assert client.put("/api/settings/retention", json={"rules": rules}).status_code == 200
    (note,) = sent(published)
    assert (note["kind"], note["params"]) == ("rule.executed_unnamed", {"number": 2})


def test_a_retention_rule_stored_with_one_action_still_reads_and_writes_as_before(
    client: TestClient,
) -> None:
    saved = client.put(
        "/api/settings/retention",
        json={"rules": [{"when": _retention_rule()["when"], "action": "delete"}]},
    )
    assert saved.status_code == 200, saved.text
    (stored,) = client.get("/api/settings/retention").json()["rules"]
    assert stored["action"] == "delete" and "actions" not in stored


# ── guards ────────────────────────────────────────────────────────────


def _guard(client: TestClient, pipeline: dict[str, Any], stage_id: str, **extra: Any) -> None:
    created = post(
        client,
        "/api/guards",
        **{
            "name": "Stage guard",
            "trigger": {"type": "event", "events": ["enter"]},
            "when": {
                "type": "group",
                "mode": "all",
                "items": [{"type": "condition", "field": "runs", "op": "at_least", "value": 1}],
            },
            "consequence": "notify",
            **extra,
        },
    )
    assert client.post(f"/api/guards/{created['id']}/publish").status_code == 200
    post(
        client,
        "/api/guard-attachments",
        guard_id=created["id"],
        pipeline_id=pipeline["id"],
        scope_type="stage",
        scope_id=stage_id,
    )


def _execution_id(client: TestClient, task: dict[str, Any]) -> str:
    return str(client.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]["id"])


def test_a_guard_with_notify_tells_that_it_fired_and_links_to_the_execution(
    client: TestClient, published: Published
) -> None:
    pipeline = build_pipeline(client, stages=1)
    _guard(client, pipeline, pipeline["stages"][0][0]["id"])
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, "done")
    wait_until(lambda: sent(published), lambda found: bool(found))
    notes = sent(published)
    assert [n["kind"] for n in notes] == ["rule.executed"], (
        "only the guard's box, not the ending's too"
    )
    assert notes[0]["type"] == "success" and notes[0]["text"] == 'Rule "Stage guard" was executed'
    assert (
        notes[0]["link"] == f"/artifacts/{task['number']}/executions/{_execution_id(client, task)}"
    )


def test_the_ending_of_an_execution_whose_guard_notified_stays_silent_even_when_it_is_aborted(
    client: TestClient, published: Published
) -> None:
    pipeline = build_pipeline(client, stages=1)
    stage = pipeline["stages"][0][0]["id"]
    _guard(client, pipeline, stage)
    _guard(client, pipeline, stage, name="Stopper", consequence="abort")
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, "failed")
    wait_until(
        lambda: [n for n, _ in published if n == "execution.updated"], lambda found: len(found) >= 2
    )
    kinds = [n["kind"] for n in sent(published)]
    assert kinds == ["rule.executed"], kinds


def test_a_guard_that_does_not_notify_leaves_the_ending_to_the_first_notification(
    client: TestClient, published: Published
) -> None:
    pipeline = build_pipeline(client, stages=1)
    _guard(client, pipeline, pipeline["stages"][0][0]["id"], consequence="continue")
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, "done")
    wait_until(lambda: sent(published), lambda found: bool(found))
    assert [n["kind"] for n in sent(published)] == ["execution.done"]


def test_a_dry_run_of_a_guard_with_notify_sends_nothing(
    client: TestClient, published: Published
) -> None:
    pipeline = build_pipeline(client, stages=1)
    _guard(client, pipeline, pipeline["stages"][0][0]["id"])
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"], dry_run=True)
    wait_for_run(client, task, "done")
    execution = client.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]
    assert execution["dry_run"] is True
    wait_until(
        lambda: [n for n, _ in published if n == "execution.updated"], lambda found: len(found) >= 2
    )
    assert sent(published) == []


def test_a_guard_whose_notification_fails_does_not_stop_the_run_and_the_ending_is_told(
    client: TestClient, published: Published
) -> None:
    bus = client.app.state.event_bus  # type: ignore[attr-defined]
    spy = bus.publish

    def refusing(event_type: str, data: dict[str, Any]) -> Any:
        if event_type == EVENT and data.get("kind") == "rule.executed":
            raise RuntimeError("the bus is broken")
        return spy(event_type, data)

    bus.publish = refusing
    pipeline = build_pipeline(client, stages=1)
    _guard(client, pipeline, pipeline["stages"][0][0]["id"])
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, "done")
    wait_until(lambda: sent(published), lambda found: bool(found))
    assert [n["kind"] for n in sent(published)] == ["execution.done"], (
        "nothing was told by the guard, so the ending still is"
    )
