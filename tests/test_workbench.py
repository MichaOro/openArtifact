"""The Workbench (card #241, ADR-123): the rules of names and text, the operations on the files of a card, a whole run through the node (the acceptance
scenarios 1 to 4), the limits, and the lives of the files (the execution, the card)."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from openartifact.engine import workbench
from openartifact.engine.limits import RunLimits, WorkbenchLimits
from openartifact.engine.workbench import Workbench, WorkbenchError
from openartifact.models import WorkbenchFile
from tests.helpers import make_task, post, wait_for_run
from tests.script_support import ScriptedRuntime, chain, script_outcome, use_runtime

T = TypeVar("T")
LIMITS = WorkbenchLimits()


def _call(client: TestClient, work: Callable[[], Awaitable[T]]) -> T:
    return client.portal.call(work)  # type: ignore[union-attr, no-any-return]


def _bench(client: TestClient) -> Workbench:
    return Workbench(client.app.state.engine._session)  # type: ignore[attr-defined]


# ── the rules of names and text, without a database ──────────────────


@pytest.mark.parametrize(
    ("path", "number", "expected"),
    [
        ("hello.txt", 1, "hello-1.txt"),
        ("notes/hello.txt", 2, "notes/hello-2.txt"),
        ("archive.tar.gz", 1, "archive.tar-1.gz"),
        ("README", 3, "README-3"),
        (".env", 1, ".env-1"),  # a name that is all ending has none
    ],
)
def test_a_taken_name_is_numbered_before_its_ending(path: str, number: int, expected: str) -> None:
    assert workbench.numbered(path, number) == expected


def test_the_first_free_number_is_taken_and_case_does_not_tell_names_apart() -> None:
    taken = {"hello.txt", "hello-1.txt", "hello-3.txt"}
    assert workbench.free_path("other.txt", taken) == "other.txt"
    assert workbench.free_path("hello.txt", taken) == "hello-2.txt"
    assert workbench.free_path("HELLO.TXT", taken) == "HELLO-2.TXT"  # the key is the lower case


def test_a_name_of_which_every_numbered_form_is_taken_fails_as_a_limit() -> None:
    taken = {"a.txt"} | {f"a-{n}.txt" for n in range(1, workbench.SUFFIX_MAX + 1)}
    with pytest.raises(
        WorkbenchError, match=r"is taken and so are its 1000 numbered forms"
    ) as error:
        workbench.free_path("a.txt", taken)
    assert error.value.kind == "limit_reached"


@pytest.mark.parametrize(
    ("path", "ending"),
    [("a.MD", "md"), ("x/y/report.json", "json"), ("README", ""), (".env", ""), ("a.tar.gz", "gz")],
)
def test_the_type_of_a_file_is_the_lower_case_ending_of_its_name(path: str, ending: str) -> None:
    assert workbench.format_of(path) == ending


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
def test_a_path_that_breaks_the_rules_of_file_paths_is_refused_with_the_rule(
    name: str, message: str
) -> None:
    with pytest.raises(
        WorkbenchError, match=r"The file name is not allowed: .*" + message
    ) as error:
        workbench.check_name(name)
    assert error.value.kind == "invalid_input"


def test_the_text_must_be_text_and_within_the_limit_of_one_file() -> None:
    assert workbench.check_text("a.txt", "ä", LIMITS) == "ä".encode()
    with pytest.raises(WorkbenchError, match="is not text: the Workbench keeps text files only"):
        workbench.check_text("a.bin", b"\x00\x01", LIMITS)
    with pytest.raises(WorkbenchError, match="holds a NUL character"):
        workbench.check_text("a.txt", "a\x00b", LIMITS)
    with pytest.raises(WorkbenchError, match="is not valid Unicode text"):
        workbench.check_text("a.txt", "\ud800", LIMITS)
    small = WorkbenchLimits(max_file_bytes=10)
    with pytest.raises(
        WorkbenchError, match=r"'big.txt' is 11 bytes; one file may be at most 10 bytes"
    ) as error:
        workbench.check_text("big.txt", "x" * 11, small)
    assert error.value.kind == "limit_reached"
    assert workbench.check_text("big.txt", "x" * 10, small) == b"x" * 10


def test_the_defaults_are_the_owners_and_a_snapshot_without_them_gets_them() -> None:
    assert LIMITS == WorkbenchLimits(50, 1024 * 1024, 5 * 1024 * 1024)
    older = {"limits": {"max_steps": 20, "time_limit_minutes": 3, "list_max_items": 9}}
    assert RunLimits.of_snapshot(older).workbench() == LIMITS
    frozen = {
        "limits": {
            "workbench_max_files": 3,
            "workbench_max_file_kib": 2,
            "workbench_max_total_kib": 4,
        }
    }
    assert RunLimits.of_snapshot(frozen).workbench() == WorkbenchLimits(3, 2048, 4096)


# ── the operations, on a card with executions ────────────────────────


def _execution(client: TestClient, title: str = "Card") -> tuple[dict[str, Any], str]:
    """A card with one finished execution (a Code node that returns nothing): the card and the id of the execution."""
    task = make_task(client, title)
    runtime = ScriptedRuntime()
    use_runtime(client, runtime)
    pipeline, _, nodes = chain(client, [("script", {"code": "result = {}"})])
    runtime.answers[nodes[0]["id"]] = script_outcome({})
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, "done")
    items = client.get(f"/api/tasks/{task['id']}/executions").json()["items"]
    return task, str(items[0]["id"])


def _add(
    client: TestClient,
    task: dict[str, Any],
    execution_id: str,
    path: str,
    text: str = "Hello World",
    *,
    overwrite: bool = False,
    limits: WorkbenchLimits = LIMITS,
    node_id: str = "n" * 36,
) -> workbench.Saved:
    return _call(
        client,
        lambda: _bench(client).add(
            task_id=task["id"],
            execution_id=execution_id,
            node_id=node_id,
            node_name="Keep",
            path=path,
            text=text,
            overwrite=overwrite,
            limits=limits,
        ),
    )


def _rows(client: TestClient) -> list[WorkbenchFile]:
    async def read() -> list[WorkbenchFile]:
        async with client.app.state.engine._session() as session:  # type: ignore[attr-defined]
            return list(
                (
                    await session.execute(select(WorkbenchFile).order_by(WorkbenchFile.path))
                ).scalars()
            )

    return _call(client, read)


def test_a_file_is_kept_compressed_and_read_back_as_it_was(client: TestClient) -> None:
    task, execution = _execution(client)
    text = "Grüße " * 2000
    saved = _add(client, task, execution, "notes/Hello.MD", text)
    assert saved == workbench.Saved(
        "notes/Hello.MD", "notes/Hello.MD", len(text.encode()), False, False
    )
    [row] = _rows(client)
    assert (row.path, row.path_key, row.format, row.size) == (
        "notes/Hello.MD",
        "notes/hello.md",
        "md",
        len(text.encode()),
    )
    assert len(row.content) < 200, "the text is compressed"
    assert _call(client, lambda: _bench(client).read(task["id"], "NOTES/hello.md")) == (
        "notes/Hello.MD",
        text,
    ), "case does not tell names apart when reading"


def test_a_taken_name_gets_the_next_free_number_and_nothing_is_replaced(client: TestClient) -> None:
    task, execution = _execution(client)
    _add(client, task, execution, "hello.txt", "one")
    second = _add(client, task, execution, "hello.txt", "two")
    third = _add(client, task, execution, "HELLO.txt", "three")
    assert (second.path, second.requested, second.renamed) == ("hello-1.txt", "hello.txt", True)
    assert (third.path, third.renamed) == ("HELLO-2.txt", True)
    read = [
        _call(client, lambda p=p: _bench(client).read(task["id"], p))[1]
        for p in ("hello.txt", "hello-1.txt", "HELLO-2.txt")
    ]
    assert read == ["one", "two", "three"]


def test_overwrite_replaces_the_file_keeps_its_time_of_writing_and_takes_the_new_writer(
    client: TestClient,
) -> None:
    task, first = _execution(client)
    _add(client, task, first, "a.txt", "old", node_id="a" * 36)
    [before] = _rows(client)
    second = _newer_execution(client, task)
    saved = _add(client, task, second, "A.TXT", "new", overwrite=True, node_id="b" * 36)
    assert (saved.path, saved.renamed, saved.replaced) == ("A.TXT", False, True)
    [after] = _rows(client)
    assert after.id == before.id, "the same file"
    assert (after.execution_id, after.node_id, after.size) == (second, "b" * 36, 3)
    assert after.created_at == before.created_at and after.modified_at >= before.modified_at
    assert _call(client, lambda: _bench(client).read(task["id"], "a.txt"))[1] == "new"


def _newer_execution(client: TestClient, task: dict[str, Any]) -> str:
    """Another execution of the same card (the card is run again); returns its id."""
    runs = client.get(f"/api/tasks/{task['id']}/executions").json()["items"]
    before = {str(r["id"]) for r in runs}
    pipeline_id = runs[0]["pipeline_id"]
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline_id)
    wait_for_run(client, task, "done", where=lambda run: str(run["execution_id"]) not in before)
    after = client.get(f"/api/tasks/{task['id']}/executions").json()["items"]
    return next(str(r["id"]) for r in after if str(r["id"]) not in before)


def test_remove_deletes_one_file_and_says_what_exists_when_there_is_none(
    client: TestClient,
) -> None:
    task, execution = _execution(client)
    with pytest.raises(
        WorkbenchError, match=r"There is no file 'x.txt': the Workbench of this card is empty"
    ) as empty:
        _call(client, lambda: _bench(client).remove(task["id"], "x.txt"))
    assert empty.value.kind == "not_found"
    for name in ("a.txt", "b.txt", "c.txt", "d.txt", "e.txt", "f.txt", "g.txt"):
        _add(client, task, execution, name)
    gone = _call(client, lambda: _bench(client).remove(task["id"], "B.TXT"))
    assert gone == "b.txt"
    assert [r.path for r in _rows(client)] == ["a.txt", "c.txt", "d.txt", "e.txt", "f.txt", "g.txt"]
    with pytest.raises(
        WorkbenchError,
        match=r"There is no file 'b.txt' in the Workbench \(it has: a.txt, c.txt, d.txt, e.txt, f.txt, \.\.\.\)",
    ):
        _call(client, lambda: _bench(client).remove(task["id"], "b.txt"))


def test_the_listing_has_metadata_and_never_content(client: TestClient) -> None:
    task, execution = _execution(client)
    _add(client, task, execution, "b/two.json", '{"k": 1}')
    _add(client, task, execution, "a.md", "# T")
    listed = _call(client, lambda: _bench(client).listing(task["id"]))
    assert [item.path for item in listed] == ["a.md", "b/two.json"]
    first = listed[0].to_data()
    assert set(first) == {"path", "size", "format", "written", "modified"}
    assert (first["size"], first["format"]) == (3, "md")
    assert first["written"].endswith("Z") and first["modified"] == first["written"]
    assert "# T" not in json.dumps([item.to_data() for item in listed])


def test_a_file_cannot_also_be_a_folder_of_another(client: TestClient) -> None:
    task, execution = _execution(client)
    _add(client, task, execution, "docs/a.md")
    with pytest.raises(
        WorkbenchError,
        match=r"'docs' cannot be used: it is both a file and a folder of 'docs/a.md'",
    ):
        _add(client, task, execution, "docs")
    _add(client, task, execution, "plain.txt")
    with pytest.raises(
        WorkbenchError,
        match=r"'plain.txt/x.md' cannot be used: it is both a file and a folder of 'plain.txt'",
    ):
        _add(client, task, execution, "plain.txt/x.md")
    assert [r.path for r in _rows(client)] == ["docs/a.md", "plain.txt"]


def test_the_limits_of_an_execution_are_files_bytes_of_one_file_and_bytes_together(
    client: TestClient,
) -> None:
    task, execution = _execution(client)
    limits = WorkbenchLimits(max_files=2, max_file_bytes=10, max_total_bytes=15)
    _add(client, task, execution, "a.txt", "x" * 10, limits=limits)
    with pytest.raises(
        WorkbenchError,
        match=r"would be 20 bytes, more than the 15 bytes an execution may keep \(10 bytes are kept already",
    ) as total:
        _add(client, task, execution, "b.txt", "y" * 10, limits=limits)
    assert total.value.kind == "limit_reached"
    _add(client, task, execution, "b.txt", "y" * 5, limits=limits)
    with pytest.raises(
        WorkbenchError, match=r"would keep 3 files in the Workbench; the limit is 2"
    ) as count:
        _add(client, task, execution, "c.txt", "z", limits=limits)
    assert count.value.kind == "limit_reached"
    assert [r.path for r in _rows(client)] == ["a.txt", "b.txt"], (
        "nothing of a refused file was kept"
    )
    # replacing a file of the execution does not count it twice
    _add(client, task, execution, "a.txt", "w" * 10, overwrite=True, limits=limits)
    assert [r.size for r in _rows(client)] == [10, 5]


def test_the_limits_count_per_execution_so_the_next_execution_starts_with_its_own(
    client: TestClient,
) -> None:
    task, first = _execution(client)
    second = _newer_execution(client, task)
    limits = WorkbenchLimits(max_files=1, max_file_bytes=100, max_total_bytes=100)
    _add(client, task, first, "a.txt", limits=limits)
    _add(client, task, second, "b.txt", limits=limits)  # another execution: its own count
    with pytest.raises(WorkbenchError, match="the limit is 1"):
        _add(client, task, second, "c.txt", limits=limits)


# ── the lives of the files ───────────────────────────────────────────


def test_deleting_an_execution_deletes_its_files_and_the_history_of_the_card_says_so(
    client: TestClient,
) -> None:
    task, first = _execution(client)
    second = _newer_execution(client, task)
    _add(client, task, first, "from-first.txt")
    _add(client, task, second, "from-second.txt")
    deleted = client.delete(f"/api/tasks/{task['id']}/executions/{first}")
    assert deleted.status_code in (200, 204), deleted.text
    assert [r.path for r in _rows(client)] == ["from-second.txt"], (
        "only the file of the deleted execution went"
    )
    activity = client.get(f"/api/tasks/{task['id']}/activity").json()["items"]
    runs = [entry for entry in activity if entry["kind"] == "run"]
    assert [entry["data"]["number"] for entry in runs] == [1], (
        "the card's history names the deleted execution"
    )


def test_deleting_the_card_deletes_its_whole_workbench_and_leaves_other_cards_alone(
    client: TestClient,
) -> None:
    task, execution = _execution(client, "Gone")
    other, other_execution = _execution(client, "Stays")
    _add(client, task, execution, "a.txt")
    _add(client, task, execution, "b.txt")
    _add(client, other, other_execution, "a.txt")
    assert client.delete(f"/api/tasks/{task['id']}").status_code in (200, 204)
    assert [(r.task_id, r.path) for r in _rows(client)] == [(other["id"], "a.txt")]


def test_the_same_name_may_live_on_two_cards(client: TestClient) -> None:
    one, execution_one = _execution(client, "One")
    two, execution_two = _execution(client, "Two")
    assert _add(client, one, execution_one, "a.txt").renamed is False
    assert _add(client, two, execution_two, "a.txt").renamed is False
