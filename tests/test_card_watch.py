"""Watching a card (ADR-149): the types, the watch per person, what is kept of what was missed, and the two hooks that decide between telling at
once and keeping. No route, no run: the service and the hooks on a migrated database."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Generator
from datetime import datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from openartifact import card_watch
from openartifact.card_watch import CardWatch, MissedCard
from openartifact.events import EventBus
from openartifact.exceptions import ArtifactError
from openartifact.models import MissedNotification
from tests.helpers import make_task

T0 = datetime(2026, 12, 1, 8, 0, 0)


@pytest.fixture
def app(client: TestClient) -> Generator[TestClient, None, None]:
    card_watch.bind(client.app.state.event_bus)  # type: ignore[attr-defined]
    yield client
    card_watch.bind(None)


def _run[T](client: TestClient, work: Callable[[Any], Awaitable[T]], commit: bool = True) -> T:
    opener = client.app.state.engine._session  # type: ignore[attr-defined]

    async def go() -> T:
        async with opener() as db:
            result = await work(db)
            if commit:
                await db.commit()
        return result

    return client.portal.call(go)  # type: ignore[union-attr]


def _service(client: TestClient) -> CardWatch:
    return CardWatch(
        client.app.state.engine._session,  # type: ignore[attr-defined]
        client.app.state.event_bus,  # type: ignore[attr-defined]
    )


def _call[T](client: TestClient, work: Awaitable[T]) -> T:
    async def go() -> T:
        return await work

    return client.portal.call(go)  # type: ignore[union-attr]


def _bus(client: TestClient) -> EventBus:
    return client.app.state.event_bus  # type: ignore[no-any-return,attr-defined]


def _missed_rows(client: TestClient) -> list[MissedNotification]:
    async def read(db: Any) -> list[MissedNotification]:
        return list(
            await db.scalars(select(MissedNotification).order_by(MissedNotification.created_at))
        )

    return _run(client, read)


# ── the types ─────────────────────────────────────────────────────────


def test_the_types_are_the_kinds_of_the_history_and_the_end_of_a_run() -> None:
    assert card_watch.WATCH_TYPES == (
        "run", "lane", "state", "title", "description", "labels",
        "parent", "comment", "field", "archived", "pinned", "guard",
    )  # fmt: skip
    assert card_watch.DEFAULT_TYPES == ("run", "lane", "comment", "archived")
    assert set(card_watch.ENTRY_TYPES.values()) <= set(card_watch.WATCH_TYPES)
    # the action Notify of a rule hangs on the rule, not on the card, and the card's creation is no type
    assert "rule" not in card_watch.WATCH_TYPES
    assert "created" not in card_watch.ENTRY_TYPES


def test_types_are_kept_in_the_order_of_the_list_without_repeats() -> None:
    assert card_watch.clean_types(["comment", "run", "comment", "lane"]) == [
        "run",
        "lane",
        "comment",
    ]


@pytest.mark.parametrize("bad", [[], None, "lane", {"lane": 1}, 3])
def test_no_type_at_all_is_refused_with_what_to_do_instead(bad: Any) -> None:
    with pytest.raises(ArtifactError, match="Choose at least one type") as refused:
        card_watch.clean_types(bad)
    assert refused.value.status == 422


def test_a_type_that_does_not_exist_is_refused_with_the_list() -> None:
    with pytest.raises(ArtifactError, match="Not a type of notification: rule, loud") as refused:
        card_watch.clean_types(["lane", "rule", "loud"])
    assert refused.value.status == 422
    assert "Types: run, lane" in refused.value.message


# ── the watch, per person ─────────────────────────────────────────────


def test_a_card_is_watched_changed_and_left_by_one_person_without_touching_another(
    client: TestClient,
) -> None:
    task = make_task(client)
    service = _service(client)
    assert _call(client, service.get("owner", task["id"])) is None
    assert _call(client, service.watch("owner", task["id"], ["lane", "run"])) == ["run", "lane"]
    assert _call(client, service.watch("anna", str(task["number"]), ["guard"])) == ["guard"]
    assert _call(client, service.get("owner", task["id"])) == ["run", "lane"]
    assert _call(client, service.watch("owner", f"#{task['number']}", ["comment"])) == ["comment"]
    assert _call(client, service.get("owner", task["id"])) == ["comment"]
    _call(client, service.unwatch("owner", task["id"]))
    assert _call(client, service.get("owner", task["id"])) is None
    assert _call(client, service.get("anna", task["id"])) == ["guard"]


def test_watching_a_card_that_does_not_exist_is_a_404(client: TestClient) -> None:
    with pytest.raises(ArtifactError, match="Artifact not found") as refused:
        _call(client, _service(client).watch("owner", "999", ["lane"]))
    assert refused.value.status == 404


def test_the_watch_goes_with_the_card(client: TestClient) -> None:
    task = make_task(client)
    _call(client, _service(client).watch("owner", task["id"], ["lane"]))
    assert client.delete(f"/api/tasks/{task['id']}").status_code in (200, 204)
    rows = _run(client, lambda db: db.execute(text("SELECT count(*) FROM card_watches")))
    assert rows.scalar() == 0


# ── the entry of a history: told at once, kept, or silent ─────────────


def _entry(
    client: TestClient,
    task: dict[str, Any],
    kind: str,
    actor: str = "api",
    data: dict[str, Any] | None = None,
    commit: bool = True,
) -> None:
    _run(
        client,
        lambda db: card_watch.entry_recorded(db, task["id"], kind, actor, data or {}),
        commit,
    )


def test_with_a_page_connected_the_notice_is_sent_when_the_change_commits_and_nothing_is_kept(
    app: TestClient,
) -> None:
    task = make_task(app, "Secret plans")
    _call(app, _service(app).watch("owner", task["id"], ["lane"]))
    tab = _bus(app).subscribe()
    _entry(app, task, "lane", "mcp", {"from": "Backlog", "to": "Review"})
    event = tab.get_nowait()
    assert event is not None and event.type == "notification.sent"
    assert event.data["type"] == "info"
    assert event.data["kind"] == "card.lane"
    assert event.data["params"] == {"number": task["number"], "to": "Review"}
    assert event.data["text"] == f'Card #{task["number"]} moved to "Review"'
    assert event.data["link"] == f"/?artifact={task['number']}&tab=history"
    assert "Secret plans" not in json.dumps(event.data)
    assert tab.empty()
    assert _missed_rows(app) == []


def test_a_change_that_is_rolled_back_tells_nothing(app: TestClient) -> None:
    task = make_task(app)
    _call(app, _service(app).watch("owner", task["id"], ["lane"]))
    tab = _bus(app).subscribe()
    _entry(app, task, "lane", "api", {"to": "Review"}, commit=False)
    assert tab.empty()
    assert _missed_rows(app) == []


def test_with_no_page_connected_the_notice_is_kept_for_the_person_who_watches(
    app: TestClient,
) -> None:
    task = make_task(app)
    service = _service(app)
    _call(app, service.watch("owner", task["id"], ["lane"]))
    _call(app, service.watch("anna", task["id"], ["comment"]))
    _entry(app, task, "lane", "run", {"from": "Backlog", "to": "Review"})
    [row] = _missed_rows(app)
    assert (row.person, row.task_id, row.type, row.actor_kind, row.hint) == (
        "owner",
        task["id"],
        "lane",
        "run",
        "Review",
    )
    assert row.created_at is not None


def test_a_type_that_was_not_chosen_and_a_kind_that_is_no_type_tell_nothing(
    app: TestClient,
) -> None:
    task = make_task(app)
    _call(app, _service(app).watch("owner", task["id"], ["lane"]))
    tab = _bus(app).subscribe()
    _entry(app, task, "comment", "api")  # a type, but not chosen
    _entry(app, task, "created", "api")  # no type
    _entry(app, task, "comment_deleted", "api")
    assert tab.empty()
    assert _missed_rows(app) == []


def test_what_the_user_does_in_the_browser_tells_nothing_but_the_others_do(app: TestClient) -> None:
    task = make_task(app)
    _call(app, _service(app).watch("owner", task["id"], ["lane"]))
    tab = _bus(app).subscribe()
    _entry(app, task, "lane", "user", {"to": "Review"})
    assert tab.empty() and _missed_rows(app) == []
    for actor in ("api", "mcp", "run", "system", "assistant"):
        _entry(app, task, "lane", actor, {"to": "Review"})
        assert tab.get_nowait() is not None, actor


def test_a_card_that_nobody_watches_costs_no_notice(app: TestClient) -> None:
    task = make_task(app)
    tab = _bus(app).subscribe()
    _entry(app, task, "lane", "api")
    assert tab.empty() and _missed_rows(app) == []


def test_a_hidden_technical_card_tells_nothing(app: TestClient) -> None:
    task = make_task(app)
    _call(app, _service(app).watch("owner", task["id"], ["lane"]))
    _run(app, lambda db: db.execute(text("UPDATE tasks SET technical = 1")))
    _entry(app, task, "lane", "api")
    assert _missed_rows(app) == []


def test_without_a_bus_the_hooks_do_nothing(client: TestClient) -> None:
    task = make_task(client)
    _call(client, _service(client).watch("owner", task["id"], ["lane"]))
    card_watch.bind(None)
    _entry(client, task, "lane", "api")
    assert _missed_rows(client) == []


@pytest.mark.parametrize(
    ("kind", "data", "hint", "text_of"),
    [
        ("lane", {"from": "A", "to": "Review"}, "Review", 'moved to "Review"'),
        ("lane", {}, "", "moved to another lane"),
        ("state", {"from": "x", "to": "Blocked"}, "Blocked", 'is now "Blocked"'),
        ("title", {"from": "Old secret title", "to": "New secret title"}, "", "the title changed"),
        ("description", {}, "", "the description changed"),
        ("labels", {"added": ["Private label"]}, "", "the labels changed"),
        ("parent", {"to": "Parent card title"}, "", "the parent card changed"),
        ("comment", {"comment_id": "c1"}, "", "a comment was added"),
        ("field", {"label": "Budget", "to": "a long value"}, "", "a field changed"),
        ("archived", {}, "archived", "was archived"),
        ("unarchived", {"to": "Backlog"}, "unarchived", "was taken out of the archive"),
        ("pinned", {}, "pinned", "was pinned"),
        ("unpinned", {}, "unpinned", "was unpinned"),
        ("guard", {"facts": {"runs": 3}, "reason": "an answer of the guard"}, "", "a guard acted"),
    ],
)
def test_every_type_has_its_text_and_a_hint_that_never_carries_a_text_of_the_card(
    app: TestClient, kind: str, data: dict[str, Any], hint: str, text_of: str
) -> None:
    task = make_task(app, "Private card title")
    watched = card_watch.ENTRY_TYPES[kind]
    _call(app, _service(app).watch("owner", task["id"], [watched]))
    tab = _bus(app).subscribe()
    _entry(app, task, kind, "api", data)
    event = tab.get_nowait()
    assert event is not None
    assert text_of in event.data["text"]
    assert event.data["text"].startswith(f"Card #{task['number']}")
    assert card_watch.hint_of(kind, data) == hint
    wire = json.dumps(event.data)
    for secret in (
        "secret title",
        "Private",
        "Parent card title",
        "a long value",
        "an answer of the guard",
    ):
        assert secret not in wire
    # and the same for what is kept
    tab2 = _bus(app).subscribe()
    _bus(app).unsubscribe(tab)
    _bus(app).unsubscribe(tab2)
    _entry(app, task, kind, "api", data)
    [row] = _missed_rows(app)
    assert row.hint == hint
    assert "secret" not in json.dumps([row.person, row.type, row.actor_kind, row.hint])


def test_a_long_hint_is_cut(app: TestClient) -> None:
    assert len(card_watch.hint_of("lane", {"to": "L" * 300})) == card_watch.HINT_LIMIT


# ── the end of a run ──────────────────────────────────────────────────


def _ended(client: TestClient, task: dict[str, Any]) -> bool:
    return _run(client, lambda db: card_watch.run_ended(db, task["id"], "failed"))


def test_the_end_of_a_run_of_a_watched_card_is_told_by_the_ending_itself_and_kept_when_nobody_is_there(
    app: TestClient,
) -> None:
    task = make_task(app)
    assert _ended(app, task) is False  # nobody watches
    _call(app, _service(app).watch("owner", task["id"], ["lane"]))
    assert _ended(app, task) is False  # watched, but not for runs
    _call(app, _service(app).watch("owner", task["id"], ["run"]))
    assert _missed_rows(app) == []
    assert _ended(app, task) is True
    [row] = _missed_rows(app)
    assert (row.type, row.actor_kind, row.hint) == ("run", "run", "failed")


def test_with_a_page_connected_the_end_of_a_run_is_not_kept(app: TestClient) -> None:
    task = make_task(app)
    _call(app, _service(app).watch("owner", task["id"], ["run"]))
    _bus(app).subscribe()
    assert _ended(app, task) is True
    assert _missed_rows(app) == []


# ── what was missed ───────────────────────────────────────────────────


def _keep(
    client: TestClient, task: dict[str, Any], kind: str, at: datetime, person: str = "owner"
) -> None:
    async def write(db: Any) -> None:
        db.add(
            MissedNotification(
                id=f"{task['number']}-{kind}-{at.timestamp()}-{person}",
                person=person,
                task_id=task["id"],
                type=kind,
                actor_kind="api",
                hint="",
                created_at=at,
            )
        )

    _run(client, write)


def test_what_was_missed_is_grouped_by_card_newest_card_first_and_seen_by_card_or_all(
    client: TestClient,
) -> None:
    one, two, three = make_task(client, "One"), make_task(client, "Two"), make_task(client, "Three")
    service = _service(client)
    _keep(client, one, "comment", T0)
    _keep(client, one, "lane", T0 + timedelta(minutes=5))
    _keep(client, one, "comment", T0 + timedelta(minutes=6))
    _keep(client, two, "run", T0 + timedelta(minutes=9))
    _keep(client, three, "lane", T0 + timedelta(minutes=1), person="anna")
    cards = _call(client, service.missed("owner"))
    assert cards == [
        MissedCard(number=two["number"], count=1, types=["run"], last_at=T0 + timedelta(minutes=9)),
        MissedCard(
            number=one["number"],
            count=3,
            types=["lane", "comment"],
            last_at=T0 + timedelta(minutes=6),
        ),
    ]
    assert _call(client, service.seen("owner", [two["number"]])) == 1
    assert [c.number for c in _call(client, service.missed("owner"))] == [one["number"]]
    assert _call(client, service.seen("owner")) == 3
    assert _call(client, service.missed("owner")) == []
    assert [c.number for c in _call(client, service.missed("anna"))] == [
        three["number"]
    ]  # another person's stay


def test_at_most_two_hundred_are_kept_per_person_and_the_oldest_drop(app: TestClient) -> None:
    task = make_task(app)
    _call(app, _service(app).watch("owner", task["id"], ["lane"]))
    _call(app, _service(app).watch("anna", task["id"], ["lane"]))
    _keep(app, task, "lane", T0 - timedelta(days=1), person="anna")
    for index in range(card_watch.MISSED_LIMIT + 5):
        _entry(app, task, "lane", "api", {"to": f"Lane {index}"})
    owners = [r for r in _missed_rows(app) if r.person == "owner"]
    assert len(owners) == card_watch.MISSED_LIMIT
    assert owners[0].hint == "Lane 5"  # the five oldest are gone
    assert owners[-1].hint == f"Lane {card_watch.MISSED_LIMIT + 4}"
    assert (
        len([r for r in _missed_rows(app) if r.person == "anna"]) == card_watch.MISSED_LIMIT
    )  # anna got them too, her own cap


def test_nothing_of_a_card_is_stored(client: TestClient) -> None:
    columns = _run(
        client,
        lambda db: db.execute(text("SELECT name FROM pragma_table_info('missed_notifications')")),
    )
    assert [c for (c,) in columns] == [
        "id",
        "person",
        "task_id",
        "type",
        "actor_kind",
        "hint",
        "created_at",
    ]
    columns = _run(
        client, lambda db: db.execute(text("SELECT name FROM pragma_table_info('card_watches')"))
    )
    assert [c for (c,) in columns] == ["person", "task_id", "types", "created_at"]


def test_the_english_text_the_server_sends_is_the_text_the_page_builds() -> None:
    """The page words a notification from its kind and params; the server's own sentence is the fallback, so the two must agree."""
    from pathlib import Path

    english = json.loads(
        (Path(card_watch.__file__).parent / "i18n" / "locales" / "en.json").read_text("utf8")
    )
    for kind, sentence in card_watch.TEXTS.items():
        assert english[f"notifications.{kind}"] == sentence, kind
