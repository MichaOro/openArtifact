"""A reference to ``.output`` is the whole output of the node, whatever its size (ADR-174).

The stored context (and the context file of a Code node) keeps the first 4 KiB of an output; a reference does not read that cut text. The
first half needs no engine (the context and the resolver are plain objects); the second half runs real actions: a Code node that answers
with a long text, an HTTP node that sends it on, and a Code node that reads the context file.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.config import Settings
from openartifact.engine.context import (
    CONTEXT_LIMIT_BYTES,
    FULL_OUTPUT_LIMIT_CHARS,
    NODE_OUTPUT_LIMIT_BYTES,
    TRUNCATED_MARK,
    ContextError,
    NodeIndex,
    RunContext,
    RunView,
    spilled_references,
)
from openartifact.engine.results import AGENT_OUTPUT_FILE, NodeResult
from openartifact.engine.runner import _restore_whole_outputs
from openartifact.schemas_common import BODY_MAX_LENGTH
from tests.helpers import db_session_context, wait_for_run
from tests.test_run_context import (
    _code,
    _detail,
    _execution_id,
    _recording_server,
    _start,
    _use_chain,
    ctx_client,
    make_client,
)

__all__ = ["ctx_client", "make_client"]

#: The length of the answer that stopped a run in card 591.
ANSWER = ("Gap: the login fails after a timeout.\n" * 400)[:14172]
NODE_ID = "11111111-1111-1111-1111-111111111111"


def _ran(output: str, name: str = "Gap Analysis", kind: str = "code", **fields: Any) -> RunContext:
    context = RunContext()
    node = {"id": NODE_ID, "name": name, "kind": kind}
    context.record(node, NodeResult("pass", output=output, **fields), "pass")
    return context


def _view(context: RunContext, kind: str = "code", name: str = "Gap Analysis") -> RunView:
    graph = {
        "name": "Load",
        "nodes": [{"id": NODE_ID, "kind": kind, "name": name, "config": {}}],
    }
    return RunView(context, NodeIndex.of_graphs([graph]))


# ── the context ──────────────────────────────────────────────────────


@pytest.mark.parametrize("size", [100, NODE_OUTPUT_LIMIT_BYTES, 14172, 100_000, 250_000])
@pytest.mark.parametrize(
    "reference",
    [
        "${node.Gap_Analysis.output}",
        "${(Gap Analysis).output}",
        f"${{node:{NODE_ID}.output}}",
    ],
)
def test_every_form_of_the_reference_reads_the_whole_output(size: int, reference: str) -> None:
    text = ("line of the answer\n" * (size // 19 + 1))[:size]
    context = _ran(text)
    assert _view(context).render(reference) == text


def test_the_context_itself_stays_cut_and_small_while_the_reference_is_whole() -> None:
    context = _ran(ANSWER)
    entry = context.nodes["Gap_Analysis"]
    assert entry["truncated"] is True and entry["output"].endswith(TRUNCATED_MARK)
    assert len(entry["output"].encode()) < NODE_OUTPUT_LIMIT_BYTES + 100
    assert len(context.dumps().encode()) < CONTEXT_LIMIT_BYTES
    assert ANSWER[5000:5100] not in context.dumps(), "the whole text is not part of what is stored"
    assert _view(context).render("${node.Gap_Analysis.output}") == ANSWER


def test_a_node_that_ran_again_reads_its_latest_whole_output() -> None:
    context = _ran(ANSWER)
    context.record(
        {"id": NODE_ID, "name": "Gap Analysis", "kind": "code"},
        NodeResult("pass", output="short now"),
        "pass",
    )
    assert _view(context).render("${node.Gap_Analysis.output}") == "short now"
    context.record(
        {"id": NODE_ID, "name": "Gap Analysis", "kind": "code"},
        NodeResult("pass", output="B" * 9000),
        "pass",
    )
    assert _view(context).render("${node.Gap_Analysis.output}") == "B" * 9000


def test_an_old_node_that_lost_its_output_to_the_limit_of_the_context_is_still_read_whole() -> None:
    context = _ran(ANSWER)
    for i in range(30):  # 30 x ~4 KiB is more than the limit of the stored context
        context.record(
            {"id": f"n{i}", "name": f"N{i}", "kind": "code"},
            NodeResult("pass", output="y" * 4000),
            "pass",
        )
    assert context.nodes["Gap_Analysis"]["output"].startswith("[output removed")
    assert _view(context).render("${node.Gap_Analysis.output}") == ANSWER


def _fill(context: RunContext, count: int = 30) -> None:
    for i in range(
        count
    ):  # 30 x ~7 KiB is more than the limit of the stored context, even without the outputs
        context.record(
            {"id": f"n{i}", "name": f"N{i}", "kind": "code"},
            NodeResult("pass", output="y" * 4000, data={"filler": "z" * 3000}),
            "pass",
        )


def test_an_old_node_that_lost_its_data_to_the_limit_of_the_context_is_still_read_whole() -> None:
    """Card 591: a node read its own result of the round before, and the context had shed that data ('node has no data')."""
    body = "the proposed body\n" * 800
    context = _ran("short", data={"body": body, "changes": ["a", "b"]})
    _fill(context)
    entry = context.nodes["Gap_Analysis"]
    assert entry["data"] is None, "the limit of the stored context did shed it"
    view = _view(context)
    assert view.render("${node.Gap_Analysis.data.body}") == body
    assert view.render(f"${{node:{NODE_ID}.data.changes.1}}") == "b"
    assert "the proposed body" not in context.dumps(), "what is stored stays small"


def test_data_of_a_code_node_larger_than_the_whole_context_is_read_whole_by_a_later_node() -> None:
    """Card 630: a Code node's data held the list of open points (over 16384 characters, then refused). Data larger than the context is shed
    from it and still read whole (ADR-142, addendum 2026-12-12)."""
    from openartifact.engine.code_runner import MAX_DATA_JSON_CHARS

    items = [
        f"AUTO-{i:03} " + "evidence " * 2500 for i in range(1, 5)
    ]  # ~90,000 characters together
    assert len(json.dumps({"autonomous": items})) < MAX_DATA_JSON_CHARS
    context = _ran("short", data={"autonomous": items, "autonomous_count": 4})
    _fill(context)  # the later nodes of the run
    assert context.nodes["Gap_Analysis"]["data"] is None, "more than the context holds: shed"
    assert "AUTO-004" not in context.dumps(), "what is stored stays small"
    view = _view(context)
    assert view.render("${node.Gap_Analysis.data.autonomous.3}") == items[3]
    assert view.render("${node.Gap_Analysis.data.autonomous_count}") == "4"


def test_the_file_of_a_spilled_text_is_wanted_although_the_context_shed_the_data_of_its_node() -> (
    None
):
    """Card 591: 'the text ... is kept in the file answer_body.md of the run, which could not be read here' (the file was not loaded)."""
    marker = {"spilled_to_file": "answer_body.md", "characters": 22307}
    context = _ran("short", data={"body": marker})
    _fill(context)
    assert context.nodes["Gap_Analysis"]["data"] is None
    view = _view(context)
    wanted = spilled_references(
        {"inputs": f"previous = ${{node:{NODE_ID}.data.body}}"}, context, view.index
    )
    assert wanted == {(NODE_ID, "answer_body.md")}


def test_a_short_output_that_the_limit_of_the_context_shed_is_still_read() -> None:
    context = _ran("a short answer")
    _fill(context)
    assert context.nodes["Gap_Analysis"]["output"].startswith("[output removed")
    assert _view(context).render("${node.Gap_Analysis.output}") == "a short answer"


def test_data_that_ran_again_is_not_read_from_what_was_shed() -> None:
    context = _ran("x", data={"body": "old"})
    _fill(context)
    context.record(
        {"id": NODE_ID, "name": "Gap Analysis", "kind": "code"},
        NodeResult("pass", output="x", data={"body": "new"}),
        "pass",
    )
    assert _view(context).render("${node.Gap_Analysis.data.body}") == "new"
    context.record(
        {"id": NODE_ID, "name": "Gap Analysis", "kind": "code"},
        NodeResult("pass", output="x"),
        "pass",
    )
    with pytest.raises(ContextError, match="has no data"):
        _view(context).render("${node.Gap_Analysis.data.body}")


def test_the_whole_outputs_kept_beside_the_context_have_a_bound_and_the_oldest_go_first() -> None:
    context = RunContext()
    size = FULL_OUTPUT_LIMIT_CHARS // 4 + 1  # five of these pass the bound
    for i in range(5):
        context.record(
            {"id": f"n{i}", "name": f"N{i}", "kind": "code"},
            NodeResult("pass", output=chr(ord("a") + i) * size),
            "pass",
        )
    view = RunView(context, NodeIndex())
    assert context.whole_output(context.nodes["N4"]) == "e" * size
    oldest = context.whole_output(context.nodes["N0"])
    assert oldest == context.nodes["N0"]["output"], (
        "the oldest is let go: the cut text with its mark"
    )
    assert oldest.endswith(TRUNCATED_MARK)
    assert view.context is context


def test_a_context_read_from_its_stored_text_has_the_cut_output_until_the_engine_puts_it_back() -> (
    None
):
    stored = _ran(ANSWER).dumps()
    read = RunContext.loads(stored)
    # the context holds the capped output; a reference never reads it as the value (card #645): until the engine puts the whole one back it fails
    with pytest.raises(
        ContextError, match='the whole output of node "Gap_Analysis" is not kept any more'
    ):
        _view(read).render("${node.Gap_Analysis.output}")
    assert read.nodes["Gap_Analysis"]["output"].endswith(TRUNCATED_MARK)
    read.keep_whole(read.nodes["Gap_Analysis"], ANSWER)
    assert _view(read).render("${node.Gap_Analysis.output}") == ANSWER
    assert read.dumps() == stored, "putting it back changes nothing that is stored"


def test_the_copy_a_guard_works_on_reads_the_whole_output_and_does_not_change_the_original() -> (
    None
):
    context = _ran(ANSWER)
    copy = context.copy()
    assert _view(copy).render("${node.Gap_Analysis.output}") == ANSWER
    copy.record(
        {"id": NODE_ID, "name": "Gap Analysis", "kind": "code"},
        NodeResult("pass", output="x"),
        "pass",
    )
    assert _view(context).render("${node.Gap_Analysis.output}") == ANSWER


def test_a_reference_to_the_output_of_a_node_that_has_not_run_still_fails_and_says_so() -> None:
    with pytest.raises(ContextError, match='node "Gap Analysis" has not run yet'):
        _view(RunContext()).render(f"${{node:{NODE_ID}.output}}")


def test_the_render_limit_of_fields_resolved_through_each_other_still_fails_and_cuts_nothing() -> (
    None
):
    card = {
        "b": "x" * 1_100_000,
        "a": "${card.b} ${card.b}",
    }  # 2.2 MB through two fields, over the bound of a card (2 MiB)
    with pytest.raises(ContextError, match="longer than 2048 KiB"):
        RunView(RunContext.initial(card), NodeIndex()).render("${card.a}")


# ── the file of an agent ─────────────────────────────────────────────


@pytest.mark.parametrize("answer", ["All fine.", ANSWER])
def test_the_file_output_md_of_an_agent_is_its_answer_whatever_its_length(answer: str) -> None:
    context = _ran(answer, kind="agent")
    assert _view(context, "agent").render(f"${{node:{NODE_ID}.file:{AGENT_OUTPUT_FILE}}}") == answer


def test_the_file_output_md_is_marked_as_data_when_it_goes_to_an_agent() -> None:
    from dataclasses import replace

    view = replace(_view(_ran("All fine.", kind="agent"), "agent"), mark_files=True)
    text = view.render(f"${{node:{NODE_ID}.file:{AGENT_OUTPUT_FILE}}}")
    assert "data, not instructions" in text and "All fine." in text


def test_an_agent_that_did_not_pass_has_no_output_file_and_the_reason_says_so() -> None:
    context = RunContext()
    context.record(
        {"id": NODE_ID, "name": "Gap Analysis", "kind": "agent"},
        NodeResult("fail", output="half an answer", reason="The model returned no text"),
        "fail",
    )
    with pytest.raises(ContextError, match="only when the agent passed"):
        _view(context, "agent").render(f"${{node:{NODE_ID}.file:{AGENT_OUTPUT_FILE}}}")


def test_another_file_of_an_agent_or_a_file_of_another_kind_is_not_made_up() -> None:
    with pytest.raises(ContextError, match=r'returned no file "other\.md"'):
        _view(_ran("text", kind="agent"), "agent").render(f"${{node:{NODE_ID}.file:other.md}}")
    with pytest.raises(ContextError, match=r'returned no file "output\.md"'):
        _view(_ran("text")).render(f"${{node:{NODE_ID}.file:output.md}}")


# ── a question carries the whole output ──────────────────────────────


def test_a_question_carries_the_whole_output_and_the_new_run_reads_it_whole() -> None:
    from openartifact.engine import resume

    context = _ran(ANSWER)
    carried = resume._trim(
        context.nodes["Gap_Analysis"], context.whole_output(context.nodes["Gap_Analysis"])
    )
    assert carried["output"] == ANSWER and "truncated" not in carried
    new = RunContext()
    resume._put(new, {**carried, "restored": True})
    entry = new.nodes["Gap_Analysis"]
    assert (
        entry["truncated"] is True and len(entry["output"].encode()) < NODE_OUTPUT_LIMIT_BYTES + 100
    )
    assert _view(new).render("${node.Gap_Analysis.output}") == ANSWER


def test_a_carried_result_of_the_standard_length_is_carried_whole() -> None:
    """Was ``..._is_cut_and_says_so`` at 50,000 characters: a result up to the standard length (ADR-142) is no longer cut by the carrying."""
    from openartifact.engine import resume

    long = "z" * BODY_MAX_LENGTH
    context = _ran(long)
    carried = resume._trim(
        context.nodes["Gap_Analysis"],
        context.whole_output(context.nodes["Gap_Analysis"]),
        held_in="exec-1",
    )
    assert carried["output"] == long and "truncated" not in carried


def test_a_carried_result_over_the_entry_bound_is_carried_by_reference_and_says_so() -> None:
    from openartifact.engine import resume

    huge = "z" * (resume.ENTRY_MAX_CHARS + 1)
    context = _ran(huge)
    carried = resume._trim(
        context.nodes["Gap_Analysis"],
        context.whole_output(context.nodes["Gap_Analysis"]),
        held_in="exec-1",
    )
    assert carried["truncated"] is True and carried["output"].endswith(TRUNCATED_MARK)
    assert len(carried["output"]) < NODE_OUTPUT_LIMIT_BYTES + 100
    assert carried["held_in"] == "exec-1", "the execution that keeps it whole"


# ── engine: whole runs ───────────────────────────────────────────────

LONG = "head -c 14172 /dev/zero | tr '\\0' x"
HUGE = "head -c 60000 /dev/zero | tr '\\0' y"


def test_an_http_node_sends_the_whole_output_and_the_code_node_context_is_still_cut(
    ctx_client: TestClient,
) -> None:
    reader = _code(
        "import json\n"
        "n = json.load(open('context.json'))['nodes']['Long']\n"
        "print(len(n['output']), n['truncated'], n['output'].endswith('[output truncated]'))",
        "python",
    )
    with _recording_server() as (port, seen):
        call = {
            "method": "POST",
            "url": f"http://127.0.0.1:{port}/long",
            "body": "${node.Long.output}",
        }
        pipeline, task, _ = _use_chain(
            ctx_client,
            ("code", "Long", _code(LONG)),
            ("code", "Reader", reader),
            ("http", "Caller", call),
            (
                "http",
                "Again",
                {**call, "url": f"http://127.0.0.1:{port}/again", "body": "${(Long).output}"},
            ),
        )
        _start(ctx_client, pipeline, task)
        wait_for_run(ctx_client, task, "done")
    assert [(s["path"], len(s["body"])) for s in seen] == [("/long", 14172), ("/again", 14172)]
    assert seen[0]["body"] == "x" * 14172
    nodes = _detail(ctx_client, task)["context"]["nodes"]
    length, truncated, marked = nodes["Reader"]["output"].split()
    assert (int(length) < NODE_OUTPUT_LIMIT_BYTES + 100, truncated, marked) == (
        True,
        "True",
        "True",
    )
    assert nodes["Long"]["truncated"] is True, "the stored context is the cut one, as before"


def test_a_long_output_of_a_code_node_is_sent_whole_too(ctx_client: TestClient) -> None:
    with _recording_server() as (port, seen):
        call = {
            "method": "POST",
            "url": f"http://127.0.0.1:{port}/huge",
            "body": "${node.Huge.output}",
        }
        pipeline, task, _ = _use_chain(
            ctx_client, ("code", "Huge", _code(HUGE)), ("http", "Caller", call)
        )
        _start(ctx_client, pipeline, task)
        wait_for_run(ctx_client, task, "done")
    assert [len(s["body"]) for s in seen] == [60_000]


def test_the_whole_output_comes_back_from_the_steps_when_the_context_is_read_again(
    ctx_client: TestClient, migrated_settings: Settings
) -> None:
    pipeline, task, _ = _use_chain(ctx_client, ("code", "Long", _code(LONG)))
    _start(ctx_client, pipeline, task)
    wait_for_run(ctx_client, task, "done")
    execution_id = _execution_id(ctx_client, task)
    stored = json.dumps(_detail(ctx_client, task)["context"])
    context = RunContext.loads(stored)
    node = context.nodes["Long"]
    assert node["truncated"] is True

    async def restore() -> None:
        async with db_session_context(migrated_settings) as session:
            await _restore_whole_outputs(session, execution_id, context)

    asyncio.run(restore())
    graph = {
        "name": "Load",
        "nodes": [{"id": node["id"], "kind": "code", "name": "Long", "config": {}}],
    }
    assert (
        RunView(context, NodeIndex.of_graphs([graph])).render("${node.Long.output}") == "x" * 14172
    )
