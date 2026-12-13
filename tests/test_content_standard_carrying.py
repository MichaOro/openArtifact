"""A result carried over by a question or a guard's handover is never cut by the carrying (ADR-142, ADR-105, ADR-110; owner's rule of 2026-12-12).

The failure that started it: after a loop guard's handover the new run began at a Code node that read ``context["nodes"][...]["data"]`` of an agent node whose
data was over 20,000 characters; the block of the handover held only 20,000 characters of a result, so the data was ``None`` and the node failed. The rule: every
string that holds content may be ``BODY_MAX_LENGTH`` (100,000) characters; what does not fit a bounded budget is kept whole elsewhere and put back, never cut.

The block is whole up to ``ENTRY_MAX_CHARS`` and carries a larger result by reference (the execution that keeps it whole, ``held_in``); the new run puts
the whole output and data back from the steps of that execution. These tests drive that through the engine: the handover of a guard (ADR-110) and the question of
the *Ask the user* node (ADR-105, ADR-150), with the carried result whole in the block and by reference, and with the source execution deleted.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.config import Settings
from openartifact.engine import resume
from openartifact.engine.context import (
    DATA_LEFT_OUT,
    LEFT_OUT,
    ContextError,
    NodeIndex,
    RunContext,
    RunView,
)
from openartifact.engine.limits import CONTENT_MAX_CHARS_MAX
from openartifact.engine.runner import _restore_whole_outputs
from openartifact.schemas_common import BODY_MAX_LENGTH
from tests.helpers import build_pipeline, db_session_context, link, make_task, wait_for_run
from tests.test_guard_handover import (
    _answer,
    _bodies,
    _executions,
    _handover_guard,
    _questions,
    _start,
    _step_names,
    api,
)
from tests.test_guards import _attach_to
from tests.test_run_context import _chain, _code

__all__ = ["api"]

#: What the Producer prints: an output over the old limit of a carried result (20,000 characters) and, as its result, a data of 6,000 characters (the result
#: line of a Code node is read from the last 8 KiB of what it prints).
OUTPUT_CHARS = 25_000
DATA_CHARS = 6_000
PRODUCER = _code(
    "import json\n"
    f"print('x' * {OUTPUT_CHARS})\n"
    f"print(json.dumps({{'ok': True, 'data': {{'text': 'd' * {DATA_CHARS}, 'items': ['a', 'b']}}}}))\n",
    "python",
)
#: The first node after the carried one reads the data of the Producer from the context file, as the Gap Report node of the owner did.
READER = _code(
    "import json\n"
    "node = json.load(open('context.json'))['nodes']['Producer']\n"
    "print(len(node['data']['text']), node['data']['items'])\n",
    "python",
)
NOTE = {"operation": "Add comment", "text": "Note: ${node.Producer.output}"}


def _story(
    api: TestClient, free_text: bool
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """A card and a pipeline whose action is Producer -> Reader -> Note; with ``free_text`` an *Ask the user* node sits after the Producer. Returns
    (card, pipeline, action)."""
    nodes: list[tuple[str, str, dict[str, Any]]] = [("code", "Producer", PRODUCER)]
    if free_text:
        nodes.append(("artifact", "Ask", {"operation": "Ask the user", "text": "Go on?"}))
    nodes += [("code", "Reader", READER), ("artifact", "Note", NOTE)]
    pipeline = build_pipeline(api, stages=1)
    action = _chain(api, *nodes)
    link(api, pipeline, pipeline["stages"][0][1], action)
    return make_task(api, "Release"), pipeline, action


def _asked(api: TestClient, free_text: bool) -> tuple[dict[str, Any], dict[str, Any], str]:
    """The first run of the story, up to the question (a guard's handover after the Producer, or the Ask node): (card, question, the first execution)."""
    task, pipeline, action = _story(api, free_text)
    if not free_text:
        producer = action["nodes_made"][0]
        guard = _handover_guard(api)
        assert _attach_to(api, guard, action, "node", producer["id"]).status_code == 201
    assert _start(api, task, pipeline).status_code == 201
    first = wait_for_run(api, task, "done" if free_text else "stopped")
    (question,) = _questions(api, task)
    return task, question, str(first["execution_id"])


def _step(api: TestClient, task: dict[str, Any], execution_id: str, name: str) -> dict[str, Any]:
    """The whole step of the node of this name (its output and data as the execution keeps them)."""
    detail = api.get(f"/api/tasks/{task['id']}/executions/{execution_id}").json()
    step = next(s for s in detail["steps"] if s["node_name"] == name)
    whole: dict[str, Any] = api.get(
        f"/api/tasks/{task['id']}/executions/{execution_id}/steps/{step['id']}"
    ).json()
    return whole


def _block_of(settings: Settings, question: dict[str, Any]) -> dict[str, Any]:
    """The block of a question, read from the database (the API never reads it out)."""
    with sqlite3.connect(settings.data_dir / settings.database_filename) as conn:
        (text,) = conn.execute(
            "SELECT resume FROM task_comments WHERE id = ?", (question["id"],)
        ).fetchone()
    block: dict[str, Any] = json.loads(text)
    return block


def _reply(api: TestClient, task: dict[str, Any], question: dict[str, Any], free_text: bool) -> Any:
    body = {"text": "left"} if free_text else {"decision": "approve"}
    return _answer(api, task, question, **body)


FREE_TEXT = pytest.mark.parametrize(
    "free_text", [False, True], ids=["handover of a guard", "question of Ask the user"]
)


@FREE_TEXT
@pytest.mark.parametrize("by_reference", [False, True], ids=["whole in the block", "by reference"])
def test_a_result_over_the_old_limit_is_whole_in_the_new_run_with_its_data_and_its_output(
    api: TestClient, monkeypatch: pytest.MonkeyPatch, free_text: bool, by_reference: bool
) -> None:
    """A Code node after the carried one reads its data from ``context.json`` and a comment node reads its whole output: both see what the Producer made.
    By reference (the bound of an entry made small) the new run gets both back from the steps of the first execution."""
    if by_reference:
        monkeypatch.setattr(resume, "ENTRY_MAX_CHARS", 1_000)
    task, question, first_id = _asked(api, free_text)
    whole_output = _step(api, task, first_id, "Producer")["output"]
    assert len(whole_output) > OUTPUT_CHARS, (
        "the first execution keeps the whole output in its step"
    )

    assert _reply(api, task, question, free_text).status_code == 201
    second = wait_for_run(api, task, "done", lambda r: r["execution_id"] != first_id)

    reader = _step(api, task, str(second["execution_id"]), "Reader")
    assert reader["outcome"] == "pass", reader["reason"]
    assert reader["output"].strip() == f"{DATA_CHARS} ['a', 'b']", (
        "the Code node read the whole data of the carried result"
    )
    note = next(b for b in _bodies(api, task) if b.startswith("Note: "))
    assert note == f"Note: {whole_output}".strip(), (
        "a reference to the output reads the whole output, not the 4 KiB the context holds"
    )
    assert "Producer" not in _step_names(api, task, _executions(api, task)[0]), (
        "what was carried was not run again"
    )


def test_the_block_holds_a_big_result_whole_below_the_bound_and_a_pointer_above_it(
    api: TestClient, migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What the block holds, read from the question in the database: the result whole with the execution it was made in, and by reference with the pointer."""
    task, question, first_id = _asked(api, free_text=False)
    block = _block_of(migrated_settings, question)
    assert block["execution_id"] == first_id
    (entry,) = [e for e in block["references"].values() if e["name"] == "Producer"]
    assert entry["output"] == _step(api, task, first_id, "Producer")["output"], "the whole output"
    assert len(entry["output"]) > OUTPUT_CHARS and len(entry["data"]["text"]) == DATA_CHARS
    assert not {"truncated", resume.HELD_IN, LEFT_OUT} & entry.keys()

    monkeypatch.setattr(resume, "ENTRY_MAX_CHARS", 1_000)
    _, second, second_id = _asked(api, free_text=False)
    block = _block_of(migrated_settings, second)
    (pointer,) = [e for e in block["references"].values() if e["name"] == "Producer"]
    assert pointer["data"] is None and pointer[LEFT_OUT] is True and pointer["truncated"] is True
    assert pointer[resume.HELD_IN] == second_id
    assert pointer["output"].endswith("[output truncated]") and len(pointer["output"]) < 5_000


@FREE_TEXT
def test_a_result_by_reference_whose_execution_was_deleted_says_plainly_why_its_data_is_missing(
    api: TestClient, monkeypatch: pytest.MonkeyPatch, free_text: bool
) -> None:
    """The execution that kept the whole result is deleted before the answer: the new run has what the block holds (the head of the output, no data). The Code node
    that reads the data fails, and its reason names the cause instead of leaving the failure to its own traceback."""
    monkeypatch.setattr(resume, "ENTRY_MAX_CHARS", 1_000)
    task, question, first_id = _asked(api, free_text)
    assert api.delete(f"/api/tasks/{task['id']}/executions/{first_id}").status_code == 204

    assert _reply(api, task, question, free_text).status_code == 201
    failed = wait_for_run(api, task, "failed", lambda r: r["execution_id"] != first_id)
    reader = _step(api, task, str(failed["execution_id"]), "Reader")
    assert reader["outcome"] == "fail"
    assert 'Note: the data of "Producer" is missing in the context' in reader["reason"]
    assert DATA_LEFT_OUT[:60] in reader["reason"]


def test_a_reference_to_the_data_of_a_result_whose_execution_was_deleted_fails_with_the_reason() -> (
    None
):
    """The reference form (``${node:ID.data.text}``): the same reason, from the resolver."""
    node_id = "11111111-1111-1111-1111-111111111111"
    context = RunContext()
    resume._put(
        context,
        {
            "id": node_id,
            "name": "Producer",
            "kind": "code",
            "output": "head\n[output truncated]",
            "truncated": True,
            "data": None,
            LEFT_OUT: True,
            resume.HELD_IN: "gone",
            "restored": True,
        },
    )
    graph = {
        "name": "A",
        "nodes": [{"id": node_id, "kind": "code", "name": "Producer", "config": {}}],
    }
    view = RunView(context, NodeIndex.of_graphs([graph]))
    with pytest.raises(
        ContextError,
        match=r'node "Producer" has no data: its result was carried over from an earlier execution.*no longer holds it',
    ):
        view.render(f"${{node:{node_id}.data.text}}")
    assert context.left_out_data() == ["Producer"]


def test_the_restore_reads_a_carried_result_from_its_own_execution_and_a_chain_keeps_the_first(
    api: TestClient, migrated_settings: Settings
) -> None:
    """``_restore_whole_outputs`` reads the steps of ``held_in`` for a carried result: the pointer of the first execution survives a second question (A -> B -> C)."""
    task, _, first_id = _asked(api, free_text=False)
    producer = _step(api, task, first_id, "Producer")
    entry = {
        "id": producer["node_id"],
        "name": "Producer",
        "kind": "code",
        "output": producer["output"][:100] + "\n[output truncated]",
        "truncated": True,
        "data": None,
        LEFT_OUT: True,
        resume.HELD_IN: first_id,
    }
    seeded = RunContext()
    resume.seed_after(seeded, {"execution_id": "exec-B", "references": {"p": entry}})
    stored = RunContext.loads(
        seeded.dumps()
    )  # what the new execution reads back from its stored context
    assert stored.nodes["Producer"]["held_in"] == first_id, (
        "its own pointer wins over the block's execution"
    )

    async def restore() -> None:
        async with db_session_context(migrated_settings) as session:
            await _restore_whole_outputs(session, "exec-C", stored)

    asyncio.run(restore())
    carried = stored.nodes["Producer"]
    assert stored.whole_output(carried) == producer["output"]
    assert stored.whole_data(carried)["text"] == "d" * DATA_CHARS
    assert stored.left_out_data() == [], "it came back: nothing is left out"


@pytest.mark.parametrize(
    "length", [BODY_MAX_LENGTH, CONTENT_MAX_CHARS_MAX], ids=["standard", "the most a user may set"]
)
def test_the_standard_length_fits_a_carried_entry_and_the_block(length: int) -> None:
    """The bound of an entry holds a result with an output and a data of the standard length, and the block holds several of them; so they do at the
    longest content length a user may set (ADR-178, rule R6)."""
    assert 2 * length <= resume.ENTRY_MAX_CHARS
    assert 10 * length <= resume.TOTAL_MAX_BYTES
