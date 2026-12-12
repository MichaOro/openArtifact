"""A link to one file of a card's Workbench (card #578, ADR-123 addendum): the address of the application leads into the board's deep link with
both values encoded, and the read routes say with a code why a linked file is not there (``card_gone``, ``file_gone``), never with a ``500``.
A link means one file by its id: a later file with the same name is another file, and a persisted file keeps its id when its execution goes."""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from tests.test_workbench import _add, _execution, _newer_execution, _rows

FILE = "0c1f8a52-6a3b-4f0e-9d2a-3b4c5d6e7f80"


def _location(client: TestClient, path: str) -> tuple[str, dict[str, list[str]]]:
    response = client.get(path, follow_redirects=False)
    assert response.status_code == 303, response.text
    target = urlsplit(response.headers["location"])
    assert (target.scheme, target.netloc, target.path) == ("", "", "/"), (
        "always the board of this instance"
    )
    return response.headers["location"], parse_qs(target.query)


def _kept(
    client: TestClient, task: dict[str, Any], execution: str, path: str, text: str = "Hello"
) -> str:
    """Keep a file as a Workbench node does and answer its id."""
    _add(client, task, execution, path, text)
    return next(r.id for r in _rows(client) if r.task_id == task["id"] and r.path == path)


def _reads(client: TestClient, task_id: str, file_id: str) -> list[tuple[int, Any]]:
    """What the text and the download of a file answer: the status and the JSON body (the download's text when it is one)."""
    base = f"/api/tasks/{task_id}/workbench/{file_id}"
    return [
        (
            r.status_code,
            r.json() if r.headers["content-type"].startswith("application/json") else r.text,
        )
        for r in (client.get(base), client.get(f"{base}/download"))
    ]


# ── the address of the application ────────────────────────────────────


def test_the_address_of_a_file_opens_the_board_with_the_card_and_the_file(
    client: TestClient,
) -> None:
    location, query = _location(client, f"/artifacts/630/workbench/{FILE}")
    assert location == f"/?artifact=630&workbench={FILE}"
    assert query == {"artifact": ["630"], "workbench": [FILE]}


def test_the_values_of_the_address_are_encoded_into_the_query_and_never_lead_elsewhere(
    client: TestClient,
) -> None:
    location, query = _location(client, "/artifacts/1%26next%3Devil/workbench/a%23b%3Fc")
    assert query == {"artifact": ["1&next=evil"], "workbench": ["a#b?c"]}, location
    assert location == "/?artifact=1%26next%3Devil&workbench=a%23b%3Fc", (
        "an encoded value stays encoded"
    )
    # the board checks the shapes itself and says that such a file is not there; the server only hands the values on
    _, query = _location(client, "/artifacts/x/workbench/y")
    assert query == {"artifact": ["x"], "workbench": ["y"]}
    # an encoded slash is a slash for the router: no address of a file, and no redirect anywhere
    response = client.get("/artifacts/1%2F%2Fevil/workbench/x", follow_redirects=False)
    assert (response.status_code, "location" in response.headers) == (404, False)


def test_the_address_is_no_route_of_the_api_document(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    assert not [path for path in paths if "/workbench/" in path and path.startswith("/artifacts")]


# ── why a linked file is not there ────────────────────────────────────


def test_a_card_that_does_not_exist_is_card_gone_on_every_read_route(client: TestClient) -> None:
    for path in (
        "/api/tasks/no-such-card/workbench",
        f"/api/tasks/no-such-card/workbench/{FILE}",
        f"/api/tasks/no-such-card/workbench/{FILE}/download",
    ):
        response = client.get(path)
        assert (response.status_code, response.json()) == (
            404,
            {"detail": "Artifact not found", "code": "card_gone"},
        ), path


def test_a_deleted_card_takes_its_files_and_its_links_say_card_gone(client: TestClient) -> None:
    task, execution = _execution(client, "Gone")
    file_id = _kept(client, task, execution, "report.md")
    assert _reads(client, task["id"], file_id)[0][0] == 200
    assert client.delete(f"/api/tasks/{task['id']}").status_code in (200, 204)
    assert (
        _reads(client, task["id"], file_id)
        == [(404, {"detail": "Artifact not found", "code": "card_gone"})] * 2
    )


def test_a_file_of_a_deleted_execution_and_an_unknown_file_are_file_gone(
    client: TestClient,
) -> None:
    task, first = _execution(client)
    second = _newer_execution(client, task)
    gone = _kept(client, task, first, "report.md")
    stays = _kept(client, task, second, "stays.md")
    assert client.delete(f"/api/tasks/{task['id']}/executions/{first}").status_code in (200, 204)
    gone_body = {"detail": "File not found", "code": "file_gone"}
    assert _reads(client, task["id"], gone) == [(404, gone_body)] * 2
    assert _reads(client, task["id"], FILE) == [(404, gone_body)] * 2, "an id that never was"
    assert _reads(client, task["id"], "not-an-id") == [(404, gone_body)] * 2
    assert _reads(client, task["id"], stays)[0][0] == 200


def test_a_file_of_another_card_is_file_gone_for_this_card(client: TestClient) -> None:
    task, _ = _execution(client, "Mine")
    other, other_execution = _execution(client, "Other")
    foreign = _kept(client, other, other_execution, "x.txt")
    assert (
        _reads(client, task["id"], foreign)
        == [(404, {"detail": "File not found", "code": "file_gone"})] * 2
    )
    assert _reads(client, other["id"], foreign)[0][0] == 200


def test_a_link_names_one_file_a_later_file_with_the_name_is_another(client: TestClient) -> None:
    task, first = _execution(client)
    second = _newer_execution(client, task)
    old = _kept(client, task, first, "report.md", "first")
    assert client.delete(f"/api/tasks/{task['id']}/executions/{first}").status_code in (200, 204)
    new = _kept(client, task, second, "report.md", "second")
    assert new != old
    assert _reads(client, task["id"], old)[0] == (
        404,
        {"detail": "File not found", "code": "file_gone"},
    ), "the old link never reaches the new file of the same name"
    assert _reads(client, task["id"], new)[0][1]["text"] == "second"


def test_a_persisted_file_keeps_its_id_so_its_link_lives_through_the_deletion_of_its_execution(
    client: TestClient,
) -> None:
    task, execution = _execution(client)
    file_id = _kept(client, task, execution, "report.md", "kept")
    persisted = client.post(f"/api/tasks/{task['id']}/workbench/{file_id}/persist")
    assert persisted.status_code == 200, persisted.text
    assert persisted.json()["id"] == file_id
    assert client.delete(f"/api/tasks/{task['id']}/executions/{execution}").status_code in (
        200,
        204,
    )
    assert _reads(client, task["id"], file_id) == [
        (
            200,
            {
                "id": file_id,
                "path": "report.md",
                "format": "md",
                "size": 4,
                "text": "kept",
                "untrusted": True,
            },
        ),
        (200, "kept"),
    ]
