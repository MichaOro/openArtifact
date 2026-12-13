"""A file of a run the user persisted in the Workbench (card #631, ADR-179): detached from its execution, it lives through the deletion of the
execution by hand and by the cleaning run, goes with the card and the days after archiving, is the user's (a node reads it, never replaces or removes
it, a later run numbers its name), shares the limits with the uploads, is read by every reader, and only the browser persists or deletes it."""

from __future__ import annotations

import sqlite3
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.engine.workbench import WorkbenchError
from tests.agent_support import HEADERS
from tests.test_history_global import _db
from tests.test_integration import _content, _tool
from tests.test_workbench import _add, _bench, _call, _execution, _newer_execution, _rows
from tests.test_workbench_mcp import api
from tests.test_workbench_upload import LIMITS, _archive, audit, browser, upload

__all__ = ["api", "browser"]  # the fixtures of the MCP and upload tests, used by name

REFUSED = "The assistant is only available from the application window."


def _workbench(client: TestClient, task: dict[str, Any]) -> dict[str, Any]:
    response = client.get(f"/api/tasks/{task['id']}/workbench")
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def _id(client: TestClient, path: str) -> str:
    return next(r.id for r in _rows(client) if r.path == path)


def _persist(client: TestClient, task: dict[str, Any], file_id: str) -> Any:
    return client.post(f"/api/tasks/{task['id']}/workbench/{file_id}/persist")


def _persist_all(client: TestClient, task: dict[str, Any], execution_id: str) -> Any:
    return client.post(f"/api/tasks/{task['id']}/workbench/executions/{execution_id}/persist")


def _number(client: TestClient, task: dict[str, Any], execution_id: str) -> int:
    items = client.get(f"/api/tasks/{task['id']}/executions").json()["items"]
    return int(next(i["number"] for i in items if str(i["id"]) == execution_id))


# ── persisting ───────────────────────────────────────────────────────


def test_a_persisted_file_leaves_its_execution_for_the_group_persisted_with_its_origin(
    client: TestClient,
) -> None:
    task, execution = _execution(client)
    _add(client, task, execution, "report.md", "# Report")
    _add(client, task, execution, "other.md", "stays")
    response = _persist(client, task, _id(client, "report.md"))
    assert response.status_code == 200, response.text
    made = response.json()
    number = _number(client, task, execution)
    assert (made["path"], made["size"], made["node"], made["execution_number"]) == (
        "report.md",
        len("# Report"),
        "Keep",
        number,
    )
    assert made["persisted"].endswith("Z")
    listed = _workbench(client, task)
    assert [f["path"] for f in listed["persisted"]] == ["report.md"]
    assert listed["persisted"][0] == made
    assert [f["path"] for g in listed["executions"] for f in g["files"]] == ["other.md"]
    assert listed["uploads"] == []
    assert (listed["files"], listed["bytes"]) == (2, len("# Report") + len("stays"))
    row = next(r for r in _rows(client) if r.path == "report.md")
    assert (row.source, row.execution_id, row.origin_number, row.node_name) == (
        "persisted",
        None,
        number,
        "Keep",
    )


def test_persist_all_detaches_every_file_of_the_execution_and_none_of_another(
    client: TestClient,
) -> None:
    task, first = _execution(client)
    _add(client, task, first, "a.md", "a")
    _add(client, task, first, "notes/b.md", "bb")
    second = _newer_execution(client, task)
    _add(client, task, second, "c.md", "ccc")
    response = _persist_all(client, task, first)
    assert response.status_code == 200, response.text
    assert [f["path"] for f in response.json()] == ["a.md", "notes/b.md"]
    listed = _workbench(client, task)
    assert [f["path"] for f in listed["persisted"]] == ["a.md", "notes/b.md"]
    assert [(g["execution_id"], [f["path"] for f in g["files"]]) for g in listed["executions"]] == [
        (second, ["c.md"])
    ]
    again = _persist_all(client, task, first)
    assert again.status_code == 409 and again.json()["code"] == "no_files"
    assert "has no files in the Workbench to persist" in again.json()["detail"]


def test_what_cannot_be_persisted_is_refused_with_a_code_and_changes_nothing(
    client: TestClient,
) -> None:
    task, execution = _execution(client)
    _add(client, task, execution, "node.md")
    assert upload(client, task, "up.md").status_code == 201
    up = _persist(client, task, _id(client, "up.md"))
    assert up.status_code == 409 and up.json()["code"] == "not_a_run_file"
    assert "was uploaded by you" in up.json()["detail"]
    assert _persist(client, task, _id(client, "node.md")).status_code == 200
    twice = _persist(client, task, _id(client, "node.md"))
    assert twice.status_code == 409 and twice.json()["code"] == "already_persisted"
    other, _ = _execution(client, "Other")
    foreign = _persist(client, other, _id(client, "node.md"))
    assert foreign.status_code == 404, "a file of another card is not found"
    assert _persist(client, task, "no-such-file").status_code == 404
    assert _persist_all(client, task, "no-such-execution").status_code == 404
    other_execution = client.get(f"/api/tasks/{other['id']}/executions").json()["items"][0]["id"]
    assert _persist_all(client, task, str(other_execution)).status_code == 404
    assert _persist(client, {"id": "no-such-card"}, "x").status_code == 404
    assert sorted((r.path, r.source) for r in _rows(client)) == [
        ("node.md", "persisted"),
        ("up.md", "upload"),
    ]


def test_a_file_of_an_execution_that_has_not_ended_is_not_persisted(client: TestClient) -> None:
    task, execution = _execution(client)
    _add(client, task, execution, "live.md")
    with sqlite3.connect(
        _db(client)
    ) as conn:  # the run is still going (a real one ends before the test can click)
        conn.execute("UPDATE executions SET status = 'running' WHERE id = ?", (execution,))
    for response in (
        _persist(client, task, _id(client, "live.md")),
        _persist_all(client, task, execution),
    ):
        assert response.status_code == 409 and response.json()["code"] == "execution_running"
        assert "has not ended" in response.json()["detail"]
    assert [(r.path, r.source) for r in _rows(client)] == [("live.md", "node")]
    with sqlite3.connect(_db(client)) as conn:
        conn.execute("UPDATE executions SET status = 'done' WHERE id = ?", (execution,))


# ── the limits: uploads and persisted files together ─────────────────


def test_persisting_is_refused_when_the_users_files_would_pass_a_limit_and_says_by_how_much(
    client: TestClient,
) -> None:
    task, execution = _execution(client)
    _add(client, task, execution, "big.txt", "x" * 1500)
    _add(client, task, execution, "a.txt", "x" * 600)
    _add(client, task, execution, "b.txt", "x" * 600)
    _add(client, task, execution, "c.txt", "x" * 10)
    limits = {"workbench_max_files": 2, "workbench_max_file_kib": 1, "workbench_max_total_kib": 1}
    assert client.put("/api/settings/run-limits", json=limits).status_code == 200
    big = _persist(client, task, _id(client, "big.txt"))
    assert big.status_code == 422 and big.json()["code"] == "limit_reached"
    assert (
        "'big.txt' is 1500 bytes, 476 bytes more than the 1024 bytes one file may be"
        in big.json()["detail"]
    )
    assert _persist(client, task, _id(client, "a.txt")).status_code == 200
    total = _persist(client, task, _id(client, "b.txt"))
    assert total.status_code == 422 and total.json()["code"] == "limit_reached"
    assert "would be 1200 bytes, 176 bytes more than the 1024 bytes" in total.json()["detail"]
    assert upload(client, task, "up.txt", "x" * 10).status_code == 201
    files = _persist(client, task, _id(client, "c.txt"))
    assert files.status_code == 422 and files.json()["code"] == "limit_reached"
    assert "would keep 3 files you uploaded or persisted" in files.json()["detail"]
    assert "the limit is 2, 1 too many" in files.json()["detail"]
    upload_now = upload(client, task, "up2.txt", "x")
    assert upload_now.status_code == 422, "a persisted file counts against the uploads too"
    assert "would keep 3 files you uploaded or persisted" in upload_now.json()["detail"]
    sources = {r.path: r.source for r in _rows(client)}
    assert sources == {
        "a.txt": "persisted",
        "b.txt": "node",
        "big.txt": "node",
        "c.txt": "node",
        "up.txt": "upload",
    }


def test_persist_all_is_all_or_none_under_the_limits(client: TestClient) -> None:
    task, execution = _execution(client)
    for name in ("a.txt", "b.txt", "c.txt"):
        _add(client, task, execution, name, "x")
    assert (
        client.put("/api/settings/run-limits", json={"workbench_max_files": 2}).status_code == 200
    )
    response = _persist_all(client, task, execution)
    assert response.status_code == 422 and response.json()["code"] == "limit_reached"
    assert (
        "would keep 3 files" in response.json()["detail"]
        and "1 too many" in response.json()["detail"]
    )
    assert {r.source for r in _rows(client)} == {"node"}, "nothing was persisted"


# ── the lifetime: execution, cleaning, card, archive ─────────────────


def test_deleting_the_execution_by_hand_keeps_the_persisted_file_and_it_downloads(
    client: TestClient,
) -> None:
    task, execution = _execution(client)
    _add(client, task, execution, "report.md", "# Kept")
    _add(client, task, execution, "scratch.md", "goes")
    file_id = _id(client, "report.md")
    assert _persist(client, task, file_id).status_code == 200
    deleted = client.delete(f"/api/tasks/{task['id']}/executions/{execution}")
    assert deleted.status_code in (200, 204), deleted.text
    assert client.get(f"/api/tasks/{task['id']}/executions").json()["items"] == []
    assert [(r.path, r.source) for r in _rows(client)] == [("report.md", "persisted")]
    listed = _workbench(client, task)
    assert listed["executions"] == [] and [f["id"] for f in listed["persisted"]] == [file_id]
    download = client.get(f"/api/tasks/{task['id']}/workbench/{file_id}/download")
    assert download.status_code == 200 and download.content == b"# Kept"


def test_the_deletion_of_finished_executions_and_the_cleaning_run_keep_the_persisted_files(
    client: TestClient,
) -> None:
    task, first = _execution(client)
    _add(client, task, first, "first.md")
    assert _persist_all(client, task, first).status_code == 200
    second = _newer_execution(client, task)
    _add(client, task, second, "second.md")
    assert _persist_all(client, task, second).status_code == 200
    newest = _newer_execution(client, task)
    assert client.post("/api/executions/delete", json={"ids": [first]}).json()["deleted"] == 1
    assert (
        client.put("/api/settings/personal", json={"storage_keep_executions": 1}).status_code == 200
    )
    assert client.post("/api/settings/storage/clean").status_code == 200
    items = client.get(f"/api/tasks/{task['id']}/executions").json()["items"]
    assert [i["id"] for i in items] == [newest], "the keep rule deleted the second execution"
    assert [(r.path, r.source) for r in _rows(client)] == [
        ("first.md", "persisted"),
        ("second.md", "persisted"),
    ]


def test_deleting_the_card_takes_its_persisted_files(client: TestClient) -> None:
    task, execution = _execution(client)
    _add(client, task, execution, "report.md")
    assert _persist_all(client, task, execution).status_code == 200
    other, other_execution = _execution(client, "Other")
    _add(client, other, other_execution, "report.md")
    assert _persist_all(client, other, other_execution).status_code == 200
    assert client.delete(f"/api/tasks/{task['id']}").status_code in (200, 204)
    assert [r.task_id for r in _rows(client)] == [other["id"]]


def test_the_persisted_files_of_a_card_archived_longer_ago_than_the_days_go_with_its_workbench(
    client: TestClient,
) -> None:
    old, old_execution = _execution(client, "Old")
    recent, recent_execution = _execution(client, "Recent")
    for task, execution in ((old, old_execution), (recent, recent_execution)):
        _add(client, task, execution, "kept.md", "x" * 10)
        assert _persist_all(client, task, execution).status_code == 200
    _archive(client, old, 20)
    _archive(client, recent, 5)
    assert (
        client.put("/api/settings/personal", json={"storage_workbench_days": 14}).status_code == 200
    )
    preview = client.post("/api/settings/storage/preview").json()
    category = next(c for c in preview["categories"] if c["key"] == "workbench_archived")
    assert (category["entries"], category["bytes"]) == (1, 10)
    assert client.post("/api/settings/storage/clean").status_code == 200
    assert [r.task_id for r in _rows(client)] == [recent["id"]]


# ── the names and the nodes ──────────────────────────────────────────


def test_a_later_run_numbers_a_persisted_name_and_a_node_cannot_overwrite_or_remove_it(
    client: TestClient,
) -> None:
    task, first = _execution(client)
    _add(client, task, first, "report.md", "run one")
    assert _persist(client, task, _id(client, "report.md")).status_code == 200
    second = _newer_execution(client, task)
    saved = _add(client, task, second, "Report.md", "run two")
    assert (saved.path, saved.renamed) == ("Report-1.md", True)
    with pytest.raises(
        WorkbenchError,
        match=r"'report.md' was persisted by the user and cannot be replaced by a node",
    ) as error:
        _add(client, task, second, "report.md", "x", overwrite=True)
    assert error.value.kind == "invalid_input"
    with pytest.raises(
        WorkbenchError,
        match=r"'report.md' was persisted by the user and cannot be removed by a node",
    ):
        _call(client, lambda: _bench(client).remove(task["id"], "REPORT.md"))
    bench = _bench(client)
    assert _call(client, lambda: bench.read(task["id"], "report.md")) == ("report.md", "run one")
    assert sorted(i.path for i in _call(client, lambda: bench.listing(task["id"]))) == [
        "Report-1.md",
        "report.md",
    ]
    upload_clash = upload(client, task, "REPORT.MD", "mine")
    assert upload_clash.status_code == 409 and upload_clash.json()["code"] == "name_taken"


def test_overwrite_between_files_only_runs_wrote_is_as_before(client: TestClient) -> None:
    task, first = _execution(client)
    _add(client, task, first, "report.md", "run one")
    second = _newer_execution(client, task)
    numbered = _add(client, task, second, "report.md", "run two")
    assert numbered.path == "report-1.md", "a taken name of an earlier run is numbered"
    same = _add(client, task, second, "report-1.md", "again")
    assert same.path == "report-1-1.md", "a taken name of the same run is numbered"
    replaced = _add(client, task, second, "report.md", "replaced", overwrite=True)
    assert (replaced.path, replaced.replaced) == ("report.md", True)
    row = next(r for r in _rows(client) if r.path == "report.md")
    assert (row.execution_id, row.source) == (second, "node"), "the replaced file passes to the run"


# ── removing, the browser, the security log, the readers ─────────────


def test_the_user_deletes_a_persisted_file_and_the_removal_is_its_own_security_event(
    client: TestClient,
) -> None:
    task, execution = _execution(client)
    _add(client, task, execution, "report.md")
    file_id = _id(client, "report.md")
    assert _persist(client, task, file_id).status_code == 200
    assert client.delete(f"/api/tasks/{task['id']}/workbench/{file_id}").status_code == 204
    assert _rows(client) == []
    events = audit(client, "workbench.persisted_remove")
    assert [(e["outcome"], e["detail"]) for e in events] == [
        ("ok", {"artifact": task["number"], "name": "report.md"})
    ]
    assert audit(client, "workbench.upload_remove") == []


def test_every_persisted_file_is_a_security_event_with_its_origin_and_never_the_content(
    client: TestClient,
) -> None:
    task, execution = _execution(client)
    secret = "the-secret-content-of-the-file"
    _add(client, task, execution, "a.md", secret)
    _add(client, task, execution, "b.md", secret)
    assert _persist(client, task, _id(client, "a.md")).status_code == 200
    assert _persist(client, task, _id(client, "a.md")).status_code == 409
    assert _persist_all(client, task, execution).status_code == 200
    events = audit(client, "workbench.persist")
    number = _number(client, task, execution)
    ok = sorted(
        (e["detail"]["name"], e["detail"]["execution"], e["detail"]["node"], e["detail"]["size"])
        for e in events
        if e["outcome"] == "ok"
    )
    assert ok == [("a.md", number, "Keep", len(secret)), ("b.md", number, "Keep", len(secret))]
    refused = [e["detail"]["reason"] for e in events if e["outcome"] == "refused"]
    assert refused == ["already_persisted"]
    assert all(e["target"] == f"#{task['number']}" for e in events)
    assert secret not in str(events)


def test_the_routes_refuse_a_bearer_header_and_are_not_on_the_token_api(
    browser: TestClient,
) -> None:
    task, execution = _execution(browser)
    _add(browser, task, execution, "a.md")
    file_id = _id(browser, "a.md")
    for path in (
        f"/api/tasks/{task['id']}/workbench/{file_id}/persist",
        f"/api/tasks/{task['id']}/workbench/executions/{execution}/persist",
    ):
        response = browser.post(path, headers=HEADERS)
        assert response.status_code == 403, response.text
        assert response.json()["detail"] == REFUSED
    assert [r.source for r in _rows(browser)] == ["node"]
    assert _persist(browser, task, file_id).status_code == 200, "the browser may"
    paths = browser.get("/openapi.json").json()["paths"]
    assert [p for p in paths if "persist" in p and p.startswith("/api/v1")] == []


def test_mcp_lists_and_reads_a_persisted_file_after_its_execution_is_gone(api: TestClient) -> None:
    """MCP (and the assistant, which reads through the same tools) sees the group ``persisted``; a token cannot persist, so the engine does it here."""
    task, execution = _execution(api)
    _add(api, task, execution, "report.md", "# Kept")
    file_id = _id(api, "report.md")
    _call(api, lambda: _bench(api).persist(task["id"], file_id, LIMITS))
    assert api.delete(f"/api/tasks/{task['id']}/executions/{execution}").status_code in (200, 204)
    listed = _content(_tool(api, "list_workbench", artifact=str(task["number"])))
    assert [(f["id"], f["path"], f["execution_number"]) for f in listed["persisted"]] == [
        (file_id, "report.md", 1)
    ]
    assert listed["executions"] == [] and listed["files"] == 1
    read = _content(_tool(api, "get_workbench_file", artifact=str(task["number"]), file_id=file_id))
    assert "# Kept" in read["text"] and read["untrusted"] is True
