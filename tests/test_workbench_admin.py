"""The Workbench at the edges (card #241, ADR-123): the days after archiving in the cleaning pass, the read-only API of the card's view, the check before
publishing and the migration."""

from __future__ import annotations

import sqlite3
import zlib
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from alembic import command
from tests.helpers import alembic_config, connect, graph_url, node
from tests.test_history_global import _db
from tests.test_list_nodes import _check, _empty
from tests.test_workbench import _add, _execution, _rows

PERSONAL = "/api/settings/personal"
STORAGE = "/api/settings/storage"


def _archive(client: TestClient, task: dict[str, Any], days_ago: float) -> None:
    """The card is archived, and its time of archiving is set to ``days_ago`` days back."""
    assert client.post(f"/api/tasks/{task['id']}/archive").status_code == 200
    then = (datetime.now(UTC) - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M:%S")
    with sqlite3.connect(_db(client)) as conn:
        conn.execute("UPDATE tasks SET archived_at = ? WHERE id = ?", (then, task["id"]))


def _kept(client: TestClient) -> list[str]:
    return [f"{r.task_id[:4]}:{r.path}" for r in _rows(client)]


# ── the days after archiving ──────────────────────────────────────────


def test_the_workbench_of_a_card_archived_longer_ago_than_the_days_is_cleaned_and_nothing_else(
    client: TestClient,
) -> None:
    old, old_execution = _execution(client, "Old")
    recent, recent_execution = _execution(client, "Recent")
    live, live_execution = _execution(client, "Live")
    for task, execution in (
        (old, old_execution),
        (recent, recent_execution),
        (live, live_execution),
    ):
        _add(client, task, execution, "a.txt", "x" * 10)
        _add(client, task, execution, "b.txt", "y" * 5)
    _archive(client, old, 20)
    _archive(client, recent, 5)
    assert client.put(PERSONAL, json={"storage_workbench_days": 14}).status_code == 200
    preview = client.post(f"{STORAGE}/preview").json()
    category = next(c for c in preview["categories"] if c["key"] == "workbench_archived")
    assert (category["entries"], category["bytes"]) == (2, 15), "two files of the old card"
    assert len(_rows(client)) == 6, "a preview deletes nothing"
    assert client.post(f"{STORAGE}/clean").status_code == 200
    assert sorted(_kept(client)) == sorted(
        [
            f"{recent['id'][:4]}:a.txt",
            f"{recent['id'][:4]}:b.txt",
            f"{live['id'][:4]}:a.txt",
            f"{live['id'][:4]}:b.txt",
        ]
    )
    assert client.get(f"/api/tasks/{old['id']}").status_code == 200, (
        "the card itself is never touched"
    )


def test_with_no_days_set_the_workbench_of_an_archived_card_stays(client: TestClient) -> None:
    task, execution = _execution(client)
    _add(client, task, execution, "a.txt")
    _archive(client, task, 400)
    preview = client.post(f"{STORAGE}/preview").json()
    category = next(c for c in preview["categories"] if c["key"] == "workbench_archived")
    assert (category["entries"], category["bytes"]) == (0, 0)
    client.post(f"{STORAGE}/clean")
    assert len(_rows(client)) == 1


def test_the_files_of_a_running_execution_are_not_cleaned(client: TestClient) -> None:
    task, execution = _execution(client)
    _add(client, task, execution, "a.txt")
    _archive(client, task, 30)
    with sqlite3.connect(_db(client)) as conn:
        conn.execute("UPDATE executions SET status = 'running' WHERE id = ?", (execution,))
    client.put(PERSONAL, json={"storage_workbench_days": 1})
    preview = client.post(f"{STORAGE}/preview").json()
    assert (
        next(c for c in preview["categories"] if c["key"] == "workbench_archived")["entries"] == 0
    )


def test_the_days_setting_is_empty_by_default_has_its_bounds_and_a_switched_on_value(
    client: TestClient,
) -> None:
    assert client.get(PERSONAL).json()["storage_workbench_days"] is None
    for bad in (0, 36501):
        refused = client.put(PERSONAL, json={"storage_workbench_days": bad})
        assert refused.status_code == 422, bad
        assert (
            "Delete the Workbench of an archived card after (days): use a number from 1 to 36500"
            in refused.text
        )
    assert (
        client.put(PERSONAL, json={"storage_workbench_days": 14}).json()["storage_workbench_days"]
        == 14
    )
    assert (
        client.put(PERSONAL, json={"storage_workbench_days": None}).json()["storage_workbench_days"]
        is None
    )
    assert client.get(STORAGE).json()["on_values"]["storage_workbench_days"] == 14


# ── the API of the view ───────────────────────────────────────────────


def test_the_view_has_the_files_by_execution_and_one_file_as_text(client: TestClient) -> None:
    task, execution = _execution(client)
    _add(client, task, execution, "notes/a.md", "# A")
    shown = client.get(f"/api/tasks/{task['id']}/workbench").json()
    assert (shown["files"], shown["bytes"]) == (1, 3)
    [file] = shown["executions"][0]["files"]
    assert (file["path"], file["format"], file["size"], file["node"]) == (
        "notes/a.md",
        "md",
        3,
        "Keep",
    )
    assert file["written"].endswith("Z") and file["modified"].endswith("Z")
    assert "content" not in file and "text" not in file, "the list has no content"
    opened = client.get(f"/api/tasks/{task['id']}/workbench/{file['id']}").json()
    assert opened == {
        "id": file["id"],
        "path": "notes/a.md",
        "format": "md",
        "size": 3,
        "text": "# A",
        "untrusted": True,
    }


def test_an_empty_workbench_and_an_unknown_card_or_file(client: TestClient) -> None:
    task, execution = _execution(client)
    assert client.get(f"/api/tasks/{task['id']}/workbench").json() == {
        "executions": [],
        "uploads": [],
        "persisted": [],
        "files": 0,
        "bytes": 0,
    }
    assert client.get("/api/tasks/no-such-card/workbench").status_code == 404
    other, other_execution = _execution(client, "Other")
    _add(client, other, other_execution, "x.txt")
    foreign = client.get(f"/api/tasks/{other['id']}/workbench").json()["executions"][0]["files"][0][
        "id"
    ]
    assert client.get(f"/api/tasks/{task['id']}/workbench/{foreign}").status_code == 404, (
        "a file of another card is not found"
    )
    assert client.get(f"/api/tasks/{task['id']}/workbench/{foreign}/download").status_code == 404
    assert client.get(f"/api/tasks/{task['id']}/workbench/nope").status_code == 404
    assert execution


def test_the_download_is_plain_text_under_its_own_name_and_never_a_page(client: TestClient) -> None:
    task, execution = _execution(client)
    _add(client, task, execution, "web/Bericht ü.html", "<script>alert(1)</script>")
    file_id = client.get(f"/api/tasks/{task['id']}/workbench").json()["executions"][0]["files"][0][
        "id"
    ]
    answer = client.get(f"/api/tasks/{task['id']}/workbench/{file_id}/download")
    assert answer.status_code == 200 and answer.text == "<script>alert(1)</script>"
    assert answer.headers["content-type"] == "text/plain; charset=utf-8"
    assert (
        answer.headers["content-disposition"]
        == "attachment; filename*=UTF-8''Bericht%20%C3%BC.html"
    )
    assert "nosniff" in answer.headers["x-content-type-options"]


def test_a_damaged_file_is_refused_not_shown(client: TestClient) -> None:
    task, execution = _execution(client)
    _add(client, task, execution, "a.txt", "hello")
    file_id = client.get(f"/api/tasks/{task['id']}/workbench").json()["executions"][0]["files"][0][
        "id"
    ]
    with sqlite3.connect(_db(client)) as conn:
        conn.execute("UPDATE workbench_files SET content = ?", (zlib.compress(b"hellp"),))
    answer = client.get(f"/api/tasks/{task['id']}/workbench/{file_id}")
    assert answer.status_code == 409
    assert "does not match its checksum" in answer.json()["detail"]


def test_the_view_does_not_write(client: TestClient) -> None:
    task, execution = _execution(client)
    _add(client, task, execution, "a.txt")
    file_id = client.get(f"/api/tasks/{task['id']}/workbench").json()["executions"][0]["files"][0][
        "id"
    ]
    for method in ("post", "put", "patch", "delete"):
        for url in (
            f"/api/tasks/{task['id']}/workbench",
            f"/api/tasks/{task['id']}/workbench/{file_id}",
        ):
            if (method, url.rsplit("/", 1)[-1]) == ("delete", file_id):
                continue  # the one removal there is, for the files a user uploaded (card #368), refuses this file below
            assert getattr(client, method)(url).status_code == 405, (method, url)
    refused = client.delete(f"/api/tasks/{task['id']}/workbench/{file_id}")
    assert (refused.status_code, refused.json()["code"]) == (409, "not_an_upload")
    assert len(_rows(client)) == 1


# ── the check before publishing ───────────────────────────────────────


def _built(client: TestClient, **config: Any) -> list[dict[str, Any]]:
    action, trigger, output = _empty(client, "Bench")
    bench = node(client, action, "workbench", name="Bench", config=config)
    connect(client, action, trigger, "out", bench, "in")
    connect(client, action, bench, "pass", output, "pass")
    return _check(client, action)


def test_the_check_names_a_missing_file_name_a_missing_content_and_a_path_that_is_not_allowed(
    client: TestClient,
) -> None:
    assert [(f["level"], f["code"]) for f in _built(client, operation="Add")] == [
        ("error", "workbench_name_empty"),
        ("error", "workbench_source_empty"),
    ]
    found = _built(client, operation="Add", file_name="../x.txt", source="text")
    assert [(f["level"], f["code"]) for f in found] == [("error", "workbench_name_invalid")]
    assert "empty, '.' or '..' part" in found[0]["message"]
    for operation in ("Remove", "Read"):
        assert [f["code"] for f in _built(client, operation=operation)] == ["workbench_name_empty"]


def test_the_check_is_quiet_for_list_for_a_good_name_and_for_a_name_that_comes_from_a_reference(
    client: TestClient,
) -> None:
    assert _built(client, operation="List") == []
    assert _built(client, operation="Add", file_name="notes/a.md", source="text") == []
    assert _built(client, operation="Read", file_name="${card.title}") == []


def test_the_content_may_not_hold_a_secret_when_the_node_is_saved(client: TestClient) -> None:
    action, _, _ = _empty(client, "Secrets")
    response = client.post(
        f"{graph_url(action)}/nodes",
        json={
            "kind": "workbench",
            "config": {"operation": "Add", "file_name": "a.txt", "source": "${secret:TOKEN}"},
        },
    )
    assert response.status_code == 422 and "secret" in response.text.lower()


def test_the_kind_is_offered_with_its_operations_and_has_no_agent_tool(client: TestClient) -> None:
    by_kind = {t["kind"]: t for t in client.get("/api/node-types").json()}
    bench = by_kind["workbench"]
    assert (bench["label"], bench["addable"], bench["scopes"]) == ("Workbench", True, ["action"])
    settings = {s["key"]: s for s in bench["settings"]}
    assert settings["operation"]["options"] == ["Add", "Remove", "List", "Read"]
    assert (settings["operation"]["default"], settings["overwrite"]["default"]) == ("List", False)
    assert bench["result_lists"] == ["files"]
    assert "workbench_tool" not in by_kind, "no tool node of an agent for the Workbench (card #241)"


# ── the migration ─────────────────────────────────────────────────────


def test_migration_0092_allows_workbench_and_makes_the_table_with_the_guard_views_installed(
    at_revision: Callable[[str], Path],
) -> None:
    from openartifact.engine.guard_views import install as install_guard_views

    db = at_revision("0091")
    install_guard_views(db)
    insert = "INSERT INTO graph_nodes (id, graph_id, kind, name) VALUES (?, 'g', ?, ?)"
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO graphs (id, name, slug, kind) VALUES ('g', 'G', 'g', 'action')")
        with pytest.raises(
            sqlite3.IntegrityError, match=r"CHECK constraint failed: ck_graph_nodes_kind"
        ):
            conn.execute(insert, ("w", "workbench", "Bench"))
        conn.execute(insert, ("r", "repeat", "Again"))
        views = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")}
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert views and "workbench_files" not in tables, "the test has guard views installed"
    command.upgrade(alembic_config(), "0092")
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(insert, ("w", "workbench", "Bench"))
        assert {r[0] for r in conn.execute("SELECT id FROM graph_nodes")} == {"r", "w"}
        with pytest.raises(
            sqlite3.IntegrityError, match=r"CHECK constraint failed: ck_graph_nodes_kind"
        ):
            conn.execute(insert, ("x", "no_such_kind", "Nope"))
        columns = {r[1]: r for r in conn.execute("PRAGMA table_info(workbench_files)")}
        assert set(columns) == {
            "id", "task_id", "execution_id", "node_id", "node_name", "path", "path_key", "format",
            "size", "sha256", "content", "created_at", "modified_at",
        }  # fmt: skip
        assert all(columns[name][3] == 1 for name in columns), "every column is required"
        keys = {r[2]: r[3] for r in conn.execute("PRAGMA foreign_key_list(workbench_files)")}
        assert keys == {"tasks": "task_id", "executions": "execution_id"}
        indexes = {r[1]: r[2] for r in conn.execute("PRAGMA index_list(workbench_files)")}
        assert indexes["ux_workbench_files_task_path"] == 1, "one file per card and path"
    command.downgrade(alembic_config(), "0091")
    with sqlite3.connect(db) as conn:
        assert {r[0] for r in conn.execute("SELECT id FROM graph_nodes")} == {"r"}
        assert "workbench_files" not in {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        with pytest.raises(
            sqlite3.IntegrityError, match=r"CHECK constraint failed: ck_graph_nodes_kind"
        ):
            conn.execute(insert, ("w", "workbench", "Bench"))
    command.upgrade(alembic_config(), "head")


def test_the_downgrade_takes_the_workbench_nodes_with_their_edges(
    at_revision: Callable[[str], Path],
) -> None:
    db = at_revision("0092")
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO graphs (id, name, slug, kind) VALUES ('g', 'G', 'g', 'action')")
        for ident, kind in (("w", "workbench"), ("c", "code")):
            conn.execute(
                "INSERT INTO graph_nodes (id, graph_id, kind, name) VALUES (?, 'g', ?, ?)",
                (ident, kind, ident),
            )
        conn.execute(
            "INSERT INTO graph_edges (id, graph_id, source_id, source_port, target_id, target_port) VALUES ('e', 'g', 'c', 'pass', 'w', 'in')"
        )
    command.downgrade(alembic_config(), "0091")
    with sqlite3.connect(db) as conn:
        assert [r[0] for r in conn.execute("SELECT id FROM graph_nodes")] == ["c"]
        assert conn.execute("SELECT COUNT(*) FROM graph_edges").fetchone() == (0,)
    command.upgrade(alembic_config(), "head")
