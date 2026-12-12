"""The upload of a text file to the Workbench of a card (card #368, ADR-123 addendum): the check of the content, the names, the limits, the browser-only
route and its security events, the lives of an upload (the node, the execution, the card, the days after archiving) and its removal by the user."""

from __future__ import annotations

import base64
import sqlite3
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import workbench
from openartifact.engine.limits import WorkbenchLimits
from openartifact.engine.workbench import WorkbenchError
from tests.agent_support import HEADERS, SECURE, TOKEN
from tests.helpers import make_task
from tests.test_history_global import _db
from tests.test_workbench import _add, _bench, _call, _execution, _newer_execution, _rows

LIMITS = WorkbenchLimits()
REFUSED = "The assistant is only available from the application window."
BINARY_HINT = "binary file; only text files are accepted"


def b64(data: bytes | str) -> str:
    return base64.b64encode(data.encode() if isinstance(data, str) else data).decode()


def upload(
    client: TestClient,
    task: dict[str, Any],
    name: str,
    data: bytes | str = "Hello World",
    **extra: Any,
) -> Any:
    return client.post(
        f"/api/tasks/{task['id']}/workbench/upload",
        json={"name": name, "content_base64": b64(data), **extra},
    )


@pytest.fixture
def browser(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    """A signed-in browser (the session cookie, no Authorization header) on an instance with a token."""
    settings = migrated_settings.model_copy(update=SECURE)
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        del client.headers["Authorization"]
        signed = client.post("/login", data={"token": TOKEN, "next": "/"}, follow_redirects=False)
        assert signed.status_code == 303 and "oa_session" in client.cookies
        yield client


def audit(client: TestClient, action: str) -> list[dict[str, Any]]:
    response = client.get("/api/security-events", params={"limit": 200})
    assert response.status_code == 200, response.text
    body = response.json()
    rows = body["items"] if isinstance(body, dict) else body
    return [row for row in rows if row["action"] == action]


# ── the check of the content, without a database ─────────────────────


@pytest.mark.parametrize(
    "name",
    [
        "a.md",
        "a.markdown",
        "a.txt",
        "a.csv",
        "a.tsv",
        "a.json",
        "a.yaml",
        "a.yml",
        "a.xml",
        "a.log",
        "a.svg",
        "notes",
        "x.unknown",
    ],
)
def test_any_ending_is_taken_when_the_content_is_text(name: str) -> None:
    path, raw = workbench.check_upload(name, "Grüße, 世界\n".encode(), LIMITS)
    assert (path, raw) == (name, "Grüße, 世界\n".encode())


def test_the_content_decides_not_the_ending_a_text_called_png_is_taken_and_a_pdf_called_txt_is_not() -> (
    None
):
    assert workbench.check_upload("fake.png", b"just text", LIMITS)[0] == "fake.png"
    with pytest.raises(WorkbenchError, match=BINARY_HINT) as error:
        workbench.check_upload("report.txt", b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n", LIMITS)
    assert error.value.code == "binary_file"


@pytest.mark.parametrize(
    ("data", "word"),
    [
        (b"%PDF-1.4\n1 0 obj", "is a PDF"),
        (b"\x89PNG\r\n\x1a\n\x00\x00", "is an image"),
        (b"\xff\xd8\xff\xe0\x00\x10JFIF", "is an image"),
        (b"GIF89a\x01\x00", "is an image"),
        (b"RIFF\x24\x00\x00\x00WEBPVP8 ", "is an image"),
        (b"\xff\xfeh\x00i\x00", "is not a text file"),  # UTF-16 with a NUL
        (b"abc\x00def", "is not a text file"),
        (b"caf\xe9", "is not a text file"),  # Latin-1, not UTF-8
    ],
)
def test_a_pdf_an_image_and_any_other_binary_is_refused_with_the_one_hint(
    data: bytes, word: str
) -> None:
    with pytest.raises(WorkbenchError, match=word) as error:
        workbench.check_upload("file.bin", data, LIMITS)
    assert BINARY_HINT in str(error.value)
    assert (error.value.kind, error.value.code) == ("invalid_input", "binary_file")


COMPRESSED = '<mxfile host="app.diagrams.net"><diagram id="1" name="Page-1">7VpLc9owEP41PuIxNnA8hpC0aSYTpp0mV9kWtjqy5MoiNvz6rmQJ/ADhfZT</diagram></mxfile>'
PLAIN = '<mxfile><diagram id="1" name="Page-1"><mxGraphModel><root><mxCell id="0"/></root></mxGraphModel></diagram></mxfile>'


def test_a_compressed_drawio_diagram_is_refused_and_says_how_to_save_it_and_a_plain_one_is_taken() -> (
    None
):
    with pytest.raises(WorkbenchError, match=r"File > Properties > Compressed off") as error:
        workbench.check_upload("flow.drawio", COMPRESSED.encode(), LIMITS)
    assert error.value.code == "drawio_compressed"
    assert workbench.check_upload("flow.drawio", PLAIN.encode(), LIMITS)[0] == "flow.drawio"
    # decided by the content: the same text under another ending is refused too
    with pytest.raises(WorkbenchError, match=r"Compressed off"):
        workbench.check_upload("flow.xml", COMPRESSED.encode(), LIMITS)
    empty = '<mxfile><diagram id="1" name="P"/><diagram id="2" name="Q"><mxGraphModel/></diagram></mxfile>'
    assert workbench.check_upload("two.drawio", empty.encode(), LIMITS)[1] == empty.encode()


def test_a_file_over_the_limit_of_one_file_is_refused_with_both_sizes() -> None:
    limits = WorkbenchLimits(50, 10, 1000)
    assert workbench.check_upload("a.txt", b"x" * 10, limits)[1] == b"x" * 10
    with pytest.raises(
        WorkbenchError, match=r"'a.txt' is 11 bytes; one file may be at most 10 bytes"
    ) as error:
        workbench.check_upload("a.txt", b"x" * 11, limits)
    assert (error.value.kind, error.value.code) == ("limit_reached", "too_large")


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("/etc/passwd", "is absolute"),
        ("a/../b.txt", "empty, '.' or '..' part"),
        ("a\\b.txt", "holds a backslash"),
        ("", "needs a path that is text"),
        ("bad|name.txt", "holds a character that is not allowed"),
    ],
)
def test_a_name_that_breaks_the_rules_of_file_paths_is_refused_before_the_content_is_looked_at(
    name: str, message: str
) -> None:
    with pytest.raises(
        WorkbenchError, match=r"The file name is not allowed: .*" + message
    ) as error:
        workbench.check_upload(name, b"\x00binary", LIMITS)
    assert error.value.code == "bad_name"


# ── the route ─────────────────────────────────────────────────────────


def test_an_upload_is_kept_under_its_name_listed_in_its_own_group_and_read_back(
    browser: TestClient,
) -> None:
    task = make_task(browser, "Card")
    response = upload(browser, task, "notes/Plan.md", "# Plan\nÜber alles")
    assert response.status_code == 201, response.text
    made = response.json()
    assert (made["path"], made["format"], made["size"]) == (
        "notes/Plan.md",
        "md",
        len("# Plan\nÜber alles".encode()),
    )
    listed = browser.get(f"/api/tasks/{task['id']}/workbench").json()
    assert listed["executions"] == [], "no execution is made for an upload"
    assert [f["path"] for f in listed["uploads"]] == ["notes/Plan.md"]
    assert (listed["files"], listed["bytes"]) == (1, made["size"])
    assert browser.get(f"/api/tasks/{task['id']}/executions").json()["items"] == []
    text = browser.get(f"/api/tasks/{task['id']}/workbench/{made['id']}").json()
    assert (text["text"], text["untrusted"]) == ("# Plan\nÜber alles", True)
    download = browser.get(f"/api/tasks/{task['id']}/workbench/{made['id']}/download")
    assert download.content == "# Plan\nÜber alles".encode()
    assert download.headers["content-type"].startswith("text/plain")


def test_a_taken_name_is_a_409_with_code_and_a_free_suggestion_and_nothing_is_overwritten(
    browser: TestClient,
) -> None:
    task = make_task(browser, "Card")
    assert upload(browser, task, "Plan.md", "first").status_code == 201
    for name in ("Plan.md", "PLAN.MD"):
        clash = upload(browser, task, name, "second")
        assert clash.status_code == 409, clash.text
        body = clash.json()
        assert body["code"] == "name_taken"
        assert f"A file named '{name}' is in the Workbench already" in body["detail"]
        assert body["suggestion"] == workbench.numbered(name, 1)  # the name asked for, numbered
    assert upload(browser, task, "Plan-1.md", "renamed").status_code == 201
    assert upload(browser, task, "Plan.md", "third").json()["suggestion"] == "Plan-2.md"
    assert upload(browser, task, "PLAN.MD", "x").json()["suggestion"] == "PLAN-2.MD"
    texts = {r.path: workbench_text(browser, task, r.id) for r in _rows(browser)}
    assert texts == {"Plan.md": "first", "Plan-1.md": "renamed"}


def workbench_text(client: TestClient, task: dict[str, Any], file_id: str) -> str:
    return str(client.get(f"/api/tasks/{task['id']}/workbench/{file_id}").json()["text"])


def test_a_name_that_is_a_folder_of_another_file_or_inside_a_file_is_a_conflict_too(
    browser: TestClient,
) -> None:
    task = make_task(browser, "Card")
    assert upload(browser, task, "docs/a.md").status_code == 201
    assert upload(browser, task, "docs").status_code == 409
    assert upload(browser, task, "a.md").status_code == 201
    assert upload(browser, task, "a.md/x.md").status_code == 409


@pytest.mark.parametrize(
    ("name", "data", "code", "message"),
    [
        ("report.pdf", b"%PDF-1.7 data", "binary_file", BINARY_HINT),
        ("pic.png", b"\x89PNG\r\n\x1a\n\x00", "binary_file", BINARY_HINT),
        ("latin.txt", b"caf\xe9", "binary_file", BINARY_HINT),
        ("flow.drawio", COMPRESSED, "drawio_compressed", "Compressed off"),
        ("../x.txt", "text", "bad_name", "is not allowed"),
        ("a\\b.txt", "text", "bad_name", "holds a backslash"),
    ],
)
def test_what_is_not_readable_text_or_has_a_bad_name_is_a_422_with_the_reason(
    browser: TestClient, name: str, data: bytes | str, code: str, message: str
) -> None:
    task = make_task(browser, "Card")
    response = upload(browser, task, name, data)
    assert response.status_code == 422, response.text
    assert response.json()["code"] == code
    assert message in response.json()["detail"]
    assert _rows(browser) == []


def test_the_content_must_be_base64_and_the_name_a_text(browser: TestClient) -> None:
    task = make_task(browser, "Card")
    url = f"/api/tasks/{task['id']}/workbench/upload"
    broken = browser.post(url, json={"name": "a.txt", "content_base64": "not base64!!"})
    assert broken.status_code == 422 and broken.json()["code"] == "invalid_content"
    assert browser.post(url, json={"name": 5, "content_base64": ""}).status_code == 422
    assert browser.post(url, json={"content_base64": ""}).status_code == 422


def test_the_limits_of_the_workbench_hold_for_the_uploads_of_a_card(browser: TestClient) -> None:
    task = make_task(browser, "Card")
    limits = {"workbench_max_files": 2, "workbench_max_file_kib": 1, "workbench_max_total_kib": 1}
    assert browser.put("/api/settings/run-limits", json=limits).status_code == 200
    big = upload(browser, task, "big.txt", "x" * 1025)
    assert big.status_code == 422 and big.json()["code"] == "too_large"
    assert upload(browser, task, "a.txt", "x" * 600).status_code == 201
    total = upload(browser, task, "b.txt", "x" * 600)
    assert total.status_code == 422 and total.json()["code"] == "limit_reached"
    assert "would be 1200 bytes, 176 bytes more than the 1024 bytes" in total.json()["detail"]
    assert upload(browser, task, "b.txt", "x" * 100).status_code == 201
    files = upload(browser, task, "c.txt", "x")
    assert files.status_code == 422 and files.json()["code"] == "limit_reached"
    assert (
        "would keep 3 files you uploaded or persisted" in files.json()["detail"]
        and "limit is 2, 1 too many" in files.json()["detail"]
    )
    other = make_task(browser, "Other")
    assert upload(browser, other, "a.txt", "x" * 600).status_code == 201, (
        "the limits count per card"
    )


def test_the_uploads_do_not_count_against_the_limits_of_an_execution_and_the_other_way_round(
    client: TestClient,
) -> None:
    task, execution = _execution(client)
    tight = WorkbenchLimits(1, 1024, 1024)
    _add(client, task, execution, "node.txt", "x" * 500, limits=tight)
    assert upload(client, task, "up.txt", "x" * 500).status_code == 201
    listed = client.get(f"/api/tasks/{task['id']}/workbench").json()
    assert [f["path"] for e in listed["executions"] for f in e["files"]] == ["node.txt"]
    assert [f["path"] for f in listed["uploads"]] == ["up.txt"]
    assert (listed["files"], listed["bytes"]) == (2, 1000)


def test_an_unknown_card_is_a_404(browser: TestClient) -> None:
    response = browser.post(
        "/api/tasks/no-such-card/workbench/upload", json={"name": "a.txt", "content_base64": ""}
    )
    assert response.status_code == 404


def test_a_large_file_up_to_the_limit_gets_through_the_limit_of_a_request_body(
    browser: TestClient,
) -> None:
    """The body is base64 of a file of 1 MiB: more than the usual limit of a request (1 MiB), which the upload path lifts."""
    task = make_task(browser, "Card")
    data = ("0123456789abcdef" * 64 + "\n") * 1000  # 1,040,000 bytes of text, under 1 MiB
    assert len(data) <= 1024 * 1024
    response = upload(browser, task, "big.txt", data)
    assert response.status_code == 201, response.text
    assert upload(browser, task, "huge.txt", "x" * (1024 * 1024 + 1)).status_code == 422


# ── browser only, and the security log ───────────────────────────────


def test_the_routes_refuse_a_bearer_header_and_are_not_on_the_token_api(
    browser: TestClient,
) -> None:
    task = make_task(browser, "Card")
    made = upload(browser, task, "a.txt").json()
    for method, path, body in (
        (
            "POST",
            f"/api/tasks/{task['id']}/workbench/upload",
            {"name": "b.txt", "content_base64": b64("x")},
        ),
        ("DELETE", f"/api/tasks/{task['id']}/workbench/{made['id']}", None),
    ):
        response = browser.request(method, path, json=body, headers=HEADERS)
        assert response.status_code == 403, (method, response.text)
        assert response.json()["detail"] == REFUSED
    assert [r.path for r in _rows(browser)] == ["a.txt"], "nothing was added or removed"
    paths = browser.get("/openapi.json").json()["paths"]
    assert [p for p in paths if "workbench" in p and p.startswith("/api/v1")] == []
    assert browser.post(f"/api/v1/tasks/{task['id']}/workbench/upload").status_code in (404, 405)


def test_no_tool_of_mcp_or_the_assistant_uploads_or_removes_a_file() -> None:
    from openartifact.agents.board_tool_names import BOARD_TOOLS
    from openartifact.assistant import registry

    names = set(BOARD_TOOLS) | {
        tool
        for group in vars(registry).values()
        if isinstance(group, (set, frozenset, tuple, list))
        for tool in group
        if isinstance(tool, str)
    }
    writing = {
        n for n in names if "workbench" in n and n not in ("list_workbench", "get_workbench_file")
    }
    assert writing == set(), f"only the browser writes the Workbench: {writing}"


def test_every_upload_is_a_security_event_with_card_name_and_size_and_never_the_content(
    browser: TestClient,
) -> None:
    task = make_task(browser, "Card")
    secret = "the-secret-content-of-the-file"
    assert upload(browser, task, "plan.md", secret).status_code == 201
    assert upload(browser, task, "plan.md", secret).status_code == 409
    assert upload(browser, task, "scan.pdf", b"%PDF-1.4 xx").status_code == 422
    events = audit(browser, "workbench.upload")
    assert sorted((e["outcome"], e["detail"].get("reason")) for e in events) == [
        ("ok", None),
        ("refused", "binary_file"),
        ("refused", "name_taken"),
    ]
    ok = next(e for e in events if e["outcome"] == "ok")
    assert ok["target"] == f"#{task['number']}"
    assert ok["detail"] == {"artifact": task["number"], "name": "plan.md", "size": len(secret)}
    assert secret not in str(events)


# ── removing an upload ───────────────────────────────────────────────


def test_the_user_removes_an_upload_only_and_the_removal_is_a_security_event(
    browser: TestClient,
) -> None:
    task = make_task(browser, "Card")
    made = upload(browser, task, "a.txt").json()
    url = f"/api/tasks/{task['id']}/workbench/{made['id']}"
    other = make_task(browser, "Other")
    assert browser.delete(f"/api/tasks/{other['id']}/workbench/{made['id']}").status_code == 404
    assert browser.delete(url).status_code == 204
    assert _rows(browser) == []
    assert browser.get(url).status_code == 404
    assert browser.delete(url).status_code == 404
    events = audit(browser, "workbench.upload_remove")
    assert [(e["outcome"], e["target"], e["detail"]) for e in events] == [
        ("ok", f"#{task['number']}", {"artifact": task["number"], "name": "a.txt"})
    ]
    assert upload(browser, task, "a.txt").status_code == 201, "the name is free again"


def test_a_file_a_node_wrote_cannot_be_removed_by_the_route(client: TestClient) -> None:
    task, execution = _execution(client)
    _add(client, task, execution, "node.txt")
    row = _rows(client)[0]
    response = client.delete(f"/api/tasks/{task['id']}/workbench/{row.id}")
    assert response.status_code == 409 and response.json()["code"] == "not_an_upload"
    assert [r.path for r in _rows(client)] == ["node.txt"]


# ── the node, the execution, the card ────────────────────────────────


def test_the_workbench_node_reads_lists_and_numbers_beside_an_upload(client: TestClient) -> None:
    task, execution = _execution(client)
    assert upload(client, task, "input.csv", "a,b\n1,2\n").status_code == 201
    bench = _bench(client)
    assert _call(client, lambda: bench.read(task["id"], "INPUT.csv")) == ("input.csv", "a,b\n1,2\n")
    assert [item.path for item in _call(client, lambda: bench.listing(task["id"]))] == ["input.csv"]
    saved = _add(client, task, execution, "input.csv", "from the node")
    assert (saved.path, saved.renamed) == ("input-1.csv", True), (
        "a node numbers, it never takes the user's file"
    )


def test_a_node_cannot_overwrite_or_remove_a_file_the_user_uploaded(client: TestClient) -> None:
    task, execution = _execution(client)
    assert upload(client, task, "mine.txt", "keep me").status_code == 201
    with pytest.raises(WorkbenchError, match=r"uploaded by the user") as error:
        _add(client, task, execution, "mine.txt", "x", overwrite=True)
    assert error.value.kind == "invalid_input"
    with pytest.raises(WorkbenchError, match=r"uploaded by the user"):
        _call(client, lambda: _bench(client).remove(task["id"], "MINE.txt"))
    assert [(r.path, r.source) for r in _rows(client)] == [("mine.txt", "upload")]


def test_deleting_executions_leaves_the_uploads_and_deleting_the_card_takes_them(
    client: TestClient,
) -> None:
    task, execution = _execution(client)
    _add(client, task, execution, "node.txt")
    assert upload(client, task, "up.txt").status_code == 201
    assert client.delete(f"/api/tasks/{task['id']}/executions/{execution}").status_code in (
        200,
        204,
    )
    assert [(r.path, r.source) for r in _rows(client)] == [("up.txt", "upload")]
    assert client.get(f"/api/tasks/{task['id']}/workbench").json()["files"] == 1
    assert client.delete(f"/api/tasks/{task['id']}").status_code in (200, 204)
    assert _rows(client) == []


def test_the_deletion_of_finished_executions_leaves_the_uploads(client: TestClient) -> None:
    task, first = _execution(client)
    other, _ = _execution(client, "Other")
    assert upload(client, task, "up.txt").status_code == 201
    assert upload(client, other, "up.txt").status_code == 201
    assert client.post("/api/executions/delete", json={"ids": [first]}).json()["deleted"] == 1
    assert client.delete(f"/api/tasks/{other['id']}/executions").json()["deleted"] == 1
    assert client.get(f"/api/tasks/{task['id']}/executions").json()["items"] == []
    assert client.get(f"/api/tasks/{other['id']}/executions").json()["items"] == []
    assert sorted(r.task_id for r in _rows(client)) == sorted([task["id"], other["id"]])


def _archive(client: TestClient, task: dict[str, Any], days_ago: float) -> None:
    assert client.post(f"/api/tasks/{task['id']}/archive").status_code == 200
    then = (datetime.now(UTC) - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M:%S")
    with sqlite3.connect(_db(client)) as conn:
        conn.execute("UPDATE tasks SET archived_at = ? WHERE id = ?", (then, task["id"]))


def test_the_uploads_of_a_card_archived_longer_ago_than_the_days_are_cleaned_with_its_workbench(
    client: TestClient,
) -> None:
    old = make_task(client, "Old")
    recent = make_task(client, "Recent")
    live = make_task(client, "Live")
    for task in (old, recent, live):
        assert upload(client, task, "a.txt", "x" * 10).status_code == 201
    _archive(client, old, 20)
    _archive(client, recent, 5)
    assert (
        client.put("/api/settings/personal", json={"storage_workbench_days": 14}).status_code == 200
    )
    preview = client.post("/api/settings/storage/preview").json()
    category = next(c for c in preview["categories"] if c["key"] == "workbench_archived")
    assert (category["entries"], category["bytes"]) == (1, 10)
    assert len(_rows(client)) == 3, "a preview deletes nothing"
    assert client.post("/api/settings/storage/clean").status_code == 200
    assert sorted(r.task_id for r in _rows(client)) == sorted([recent["id"], live["id"]])


def test_the_cleaning_of_old_executions_leaves_the_uploads(client: TestClient) -> None:
    task, _ = _execution(client)
    newer = _newer_execution(client, task)
    assert upload(client, task, "up.txt").status_code == 201
    assert (
        client.put("/api/settings/personal", json={"storage_keep_executions": 1}).status_code == 200
    )
    assert client.post("/api/settings/storage/clean").status_code == 200
    items = client.get(f"/api/tasks/{task['id']}/executions").json()["items"]
    assert [i["id"] for i in items] == [newer], "the keep rule did its work on executions"
    assert [r.path for r in _rows(client)] == ["up.txt"]
