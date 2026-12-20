"""``GET /api/runs?view=board``: the runs as the board reads them, a summary row each, without the steps and the stages."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select, update

from openartifact.engine.schemas import RunBoardRead, RunRead
from openartifact.models import Execution, PipelineRun, RunStatus
from tests.helpers import make_task, slow_pipeline, wait_for_run

JS = Path(__file__).resolve().parents[1] / "openartifact" / "static" / "js" / "tasks"
#: The scripts of the board that hold a run of ``/api/runs``: the panel that keeps them (``processing.js``), the board's cards and rows,
#: the key a card is drawn with and the page that wires them.
BOARD_SCRIPTS = ("processing.js", "board.js", "card-render-key.js", "main.js")
#: ``run.status``, ``run?.status``; not the event ``"run.updated"`` (a quote before ``run``).
RUN_FIELD = re.compile(r"""(?<![\w"'.])run\??\.([a-z_]+)\b""")
EVENT_NAMES = {"updated"}


def _running(client: TestClient, pipeline_id: str | None = None) -> dict[str, Any]:
    task = make_task(client)
    pipeline_id = pipeline_id or slow_pipeline(client)["id"]
    client.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline_id})
    wait_for_run(client, task, "running")
    return task


def test_the_board_view_holds_the_summary_fields_and_no_steps(client: TestClient) -> None:
    pipeline_id = slow_pipeline(client)["id"]
    task = _running(client, pipeline_id)
    stopped = make_task(client, "Stopped")
    client.post(f"/api/tasks/{stopped['id']}/run", json={"pipeline_id": pipeline_id})
    wait_for_run(client, stopped, "running")
    client.post(f"/api/tasks/{stopped['id']}/run/stop")
    wait_for_run(client, stopped, "stopped")
    rows = client.get("/api/runs", params={"view": "board"})
    assert rows.status_code == 200
    full = {r["task_id"]: r for r in client.get("/api/runs").json()}
    assert {r["task_id"] for r in rows.json()} == set(full) == {task["id"], stopped["id"]}
    for row in rows.json():
        assert set(row) == set(RunBoardRead.model_fields)
        assert "node_results" not in row and "stages" not in row
        assert row == {
            key: full[row["task_id"]][key] for key in row
        }  # the same values as the full run
    assert {r["status"] for r in rows.json()} == {"running", "stopped"}
    client.post(f"/api/tasks/{task['id']}/run/stop")


def test_a_run_whose_execution_waits_is_a_waiting_row_as_in_the_full_run(
    client: TestClient,
) -> None:
    """The run row stays ``running`` while its execution waits in the queue; the board row says ``waiting`` like the full run (ADR-128)."""
    task = _running(client)
    other = _running(client)

    async def _wait() -> None:
        async with client.app.state.engine._session() as session:  # type: ignore[attr-defined]
            execution_id = await session.scalar(
                select(PipelineRun.execution_id).where(PipelineRun.task_id == task["id"])
            )
            await session.execute(
                update(Execution)
                .where(Execution.id == execution_id)
                .values(status=RunStatus.WAITING)
            )
            await session.commit()

    client.portal.call(_wait)  # type: ignore[union-attr]
    board = {r["task_id"]: r for r in client.get("/api/runs", params={"view": "board"}).json()}
    full = {r["task_id"]: r for r in client.get("/api/runs").json()}
    assert full[task["id"]]["status"] == "waiting"
    assert board[task["id"]]["status"] == "waiting"
    assert board[other["id"]]["status"] == full[other["id"]]["status"] == "running"
    client.post(f"/api/tasks/{other['id']}/run/stop")


def test_the_default_answer_keeps_every_field(client: TestClient) -> None:
    _running(client)
    row = client.get("/api/runs").json()[0]
    assert set(row) == set(RunRead.model_fields)
    assert "node_results" in row and "stages" in row
    assert client.get("/api/runs", params={"view": "full"}).json() == client.get("/api/runs").json()


def test_an_unknown_view_is_refused(client: TestClient) -> None:
    assert client.get("/api/runs", params={"view": "tiny"}).status_code == 422


def test_the_board_view_has_every_field_the_board_reads() -> None:
    """Pinned to the code: a script of the board that reads ``run.<field>`` of a run needs the field in the view."""
    read: set[str] = set()
    for name in BOARD_SCRIPTS:
        read |= {m for m in RUN_FIELD.findall((JS / name).read_text()) if m not in EVENT_NAMES}
    assert {
        "status",
        "task_id",
        "stage_name",
        "pipeline_name",
    } <= read  # the scan finds what the board uses
    assert read <= set(RunBoardRead.model_fields), read - set(RunBoardRead.model_fields)


def test_the_board_asks_for_the_board_view() -> None:
    assert 'request("/api/runs?view=board")' in (JS / "api.js").read_text()
