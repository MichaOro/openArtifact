"""The block a run keeps when it stops to be continued later (ADR-094, ADR-110, ADR-111): which earlier results and variables it carries, how it is
bounded, and when it no longer fits the pipeline that would run it."""

from __future__ import annotations

import json
from typing import Any

import pytest

from openartifact.engine import resume
from openartifact.engine.context import RunContext
from openartifact.engine.results import NodeResult
from openartifact.schemas_common import BODY_MAX_LENGTH

ASK = {"id": "ask", "name": "Ask", "kind": "artifact", "config": {"text": "${node.Early.output}"}}


def _snapshot() -> dict[str, Any]:
    """One pipeline with one action ``a1`` of the definition ``d1`` (Early -> Ask -> Late -> Never), another definition ``d2`` and a pipeline mapping."""
    early = {"id": "early", "name": "Early", "kind": "code", "config": {}}
    late = {
        "id": "late",
        "name": "Late",
        "kind": "code",
        "config": {"code": ["${node.Early.output}", {"x": "${var.keep} ${node.Other.output}"}]},
    }
    never = {"id": "never", "name": "Never", "kind": "code", "config": {"code": "${var.dropped}"}}
    edges = [
        {"source_id": "early", "target_id": "ask"},
        {"source_id": "ask", "target_id": "late"},
        {"source_id": "late", "target_id": "ask"},  # a loop back: followed once
    ]
    return {
        "id": "p1",
        "nodes": [
            {"id": "a1", "kind": "action", "definition_id": "d1", "config": {"x": "${var.mapped}"}}
        ],
        "definitions": {
            "d1": {"name": "First", "nodes": [early, ASK, late, never], "edges": edges},
            "d2": {
                "name": "Second",
                "nodes": [{"id": "other", "name": "Other", "kind": "code", "config": {}}],
                "edges": [],
            },
        },
    }


def _context() -> RunContext:
    return RunContext(
        {
            "vars": {"keep": 1, "mapped": 2, "dropped": 3},
            "nodes": {
                "early": {"id": "early", "name": "Early", "output": "e", "x": "not carried"},
                "other": {"id": "other", "name": "Other", "output": "o"},
                "ask": {"id": "ask", "name": "Ask", "output": "asked"},
            },
        }
    )


def _build(**extra: Any) -> dict[str, Any]:
    return resume.build(
        _context(),
        _snapshot(),
        pipeline_id="p1",
        stage_id="s1",
        action_id="a1",
        definition_id="d1",
        node=ASK,
        **extra,
    )


# ── what is carried ──────────────────────────────────────────────────


def test_the_nodes_after_the_asking_one_and_the_pipeline_decide_what_is_carried() -> None:
    ids, names = resume.references_needed(_snapshot(), "d1", "ask")
    # Late (after the question) reads Early, Other and `keep`, the pipeline reads `mapped`; Never cannot run after the question, so `dropped`
    # is not read; the asking node's own result is the answer, never carried
    assert ids == {"early", "other"} and names == {"keep", "mapped"}


def test_a_node_that_cannot_run_after_the_asking_node_is_not_read() -> None:
    snapshot = _snapshot()
    snapshot["definitions"]["d1"]["edges"] = [{"source_id": "ask", "target_id": "late"}]
    _, names = resume.references_needed(snapshot, "d1", "ask")
    assert "dropped" not in names and {"keep", "mapped"} <= names


def test_a_question_carries_the_results_and_variables_later_nodes_read_and_trims_each_result() -> (
    None
):
    block = _build()
    assert block["references"].keys() == {"early", "other"}
    assert "x" not in block["references"]["early"]  # only the keys of a result are carried
    assert block["vars"] == {"keep": 1, "mapped": 2}
    assert (block["node_id"], block["node_name"], block["pipeline_id"]) == ("ask", "Ask", "p1")
    assert "rerun" not in block


def test_an_agent_that_asks_through_its_board_tools_is_run_again_so_it_carries_what_it_reads_itself() -> (
    None
):
    snapshot = _snapshot()
    snapshot["definitions"]["d1"]["edges"] = [{"source_id": "ask", "target_id": "late"}]
    ask = {**ASK, "config": {"text": "${node.Early.output} ${var.dropped}"}}
    block = resume.build(
        _context(),
        snapshot,
        pipeline_id="p1",
        stage_id="s1",
        action_id="a1",
        definition_id="d1",
        node=ask,
        rerun=True,
    )
    assert block["rerun"] is True
    assert "early" in block["references"] and block["vars"]["dropped"] == 3


def test_a_result_of_the_standard_length_is_carried_whole_with_its_data() -> None:
    """The standard (ADR-142): an output and a data of ``BODY_MAX_LENGTH`` characters are carried whole, nothing is cut by the carrying."""
    body = "d" * BODY_MAX_LENGTH
    big = {"id": "early", "name": "Early", "output": "o" * BODY_MAX_LENGTH, "data": {"body": body}}
    kept = resume._trim(big, held_in="exec-1")
    assert kept["data"] == {"body": body} and kept["output"] == "o" * BODY_MAX_LENGTH
    assert "truncated" not in kept and resume.HELD_IN not in kept and resume.LEFT_OUT not in kept
    assert resume.ENTRY_MAX_CHARS >= BODY_MAX_LENGTH


def test_a_result_over_the_entry_bound_is_carried_by_reference_and_says_so() -> None:
    big = {
        "id": "early",
        "name": "Early",
        "output": "o" * 30,
        "data": {"k": "v" * resume.ENTRY_MAX_CHARS},
    }
    kept = resume._trim(big, held_in="exec-1")
    assert kept["data"] is None and kept[resume.LEFT_OUT] is True
    assert kept["truncated"] is True and kept[resume.HELD_IN] == "exec-1"
    assert kept["output"] == "o" * 30 + "\n[output truncated]", "the cut says so in the text"
    whole = resume._trim(big)  # nothing keeps it whole: it is carried whole, however large
    assert whole["data"] == big["data"] and resume.HELD_IN not in whole


def test_a_handover_after_a_node_with_a_large_data_carries_it_whole_and_records_the_execution() -> (
    None
):
    """The failure of the owner (a Code node read the data of an agent over 20,000 characters after a handover): the data of 90,000 characters is in the block."""
    context = _context()
    data = {"gaps": ["g" * 1000 for _ in range(90)]}
    context.nodes["early"]["data"] = data
    block = resume.build_after(
        context,
        _snapshot(),
        pipeline_id="p1",
        stage_id="s1",
        action_id="a1",
        definition_id="d1",
        node=ASK,
        port="pass",
        execution_id="exec-1",
    )
    assert block["execution_id"] == "exec-1"
    assert block["references"]["early"]["data"] == data
    assert resume.LEFT_OUT not in block["references"]["early"]


def test_a_block_beyond_its_bound_carries_the_largest_results_by_reference_when_an_execution_keeps_them() -> (
    None
):
    context, snapshot = _many(10, 500_000)
    block = resume.build(
        context,
        snapshot,
        pipeline_id="p1",
        stage_id="s1",
        action_id="a1",
        definition_id="d1",
        node=ASK,
        execution_id="exec-1",
    )
    assert len(json.dumps(block).encode()) <= resume.TOTAL_MAX_BYTES
    by_reference = [e for e in block["references"].values() if e.get(resume.HELD_IN) == "exec-1"]
    assert by_reference and all(e["truncated"] and e["data"] is None for e in by_reference)
    assert any("data" in e and e["data"] for e in block["references"].values()), (
        "only as many as needed go by reference, the others are whole"
    )


def test_a_block_beyond_its_bound_is_refused_when_no_execution_keeps_the_results_never_cut() -> (
    None
):
    context, snapshot = _many(10, 500_000)
    with pytest.raises(resume.ResumeError, match=r"^The question would have to keep \d+ KiB"):
        resume.build(
            context,
            snapshot,
            pipeline_id="p1",
            stage_id="s1",
            action_id="a1",
            definition_id="d1",
            node=ASK,
        )


def _many(count: int, size: int) -> tuple[RunContext, dict[str, Any]]:
    """A context with ``count`` results of ``size`` characters of output that a node after the question reads."""
    context = _context()
    for i in range(count):
        context.nodes[f"n{i}"] = {
            "id": f"n{i}",
            "name": f"N{i}",
            "output": "y" * size,
            "data": {"i": i},
        }
    snapshot = _snapshot()
    snapshot["definitions"]["d1"]["nodes"][2]["config"]["more"] = " ".join(
        f"${{node.N{i}.output}}" for i in range(count)
    )
    snapshot["definitions"]["d1"]["nodes"].extend(
        {"id": f"n{i}", "name": f"N{i}", "kind": "code", "config": {}} for i in range(count)
    )
    return context, snapshot


# ── a guard's handover ───────────────────────────────────────────────


def test_a_handover_after_a_node_carries_that_nodes_own_result_and_where_it_left() -> None:
    block = resume.build_after(
        _context(),
        _snapshot(),
        pipeline_id="p1",
        stage_id="s1",
        action_id="a1",
        definition_id="d1",
        node=ASK,
        port="pass",
    )
    assert block["kind"] == resume.AFTER and block["port"] == "pass"
    assert (block["node_id"], block["node_name"]) == ("ask", "Ask") and "ask" in block["references"]


def test_a_handover_that_starts_at_a_stage_has_no_node_and_no_port() -> None:
    block = resume.build_after(
        _context(), _snapshot(), pipeline_id="p1", stage_id="s1", action_id="a1"
    )
    assert (block["node_id"], block["node_name"], block["port"], block["definition_id"]) == (
        None,
        None,
        None,
        None,
    )


def test_a_handover_beyond_its_bound_is_refused_in_plain_words_only_without_an_execution() -> None:
    context, snapshot = _many(10, 500_000)
    snapshot["nodes"][0]["config"]["more"] = snapshot["definitions"]["d1"]["nodes"][2]["config"][
        "more"
    ]
    arguments: dict[str, Any] = {
        "pipeline_id": "p1",
        "stage_id": "s1",
        "action_id": "a1",
        "definition_id": "d1",
        "node": ASK,
    }
    with pytest.raises(resume.ResumeError, match=r"^The run would have to keep \d+ KiB"):
        resume.build_after(context, snapshot, **arguments)
    block = resume.build_after(context, snapshot, execution_id="exec-1", **arguments)
    assert len(json.dumps(block).encode()) <= resume.TOTAL_MAX_BYTES


def test_seeding_a_handover_marks_the_carried_results_restored_and_sets_the_variables() -> None:
    context = RunContext()
    resume.seed_after(
        context,
        {
            "references": {"early": {"id": "early", "name": "Early", "output": "e"}},
            "vars": {"keep": 1},
        },
    )
    assert context.nodes["Early"] == {
        "id": "early",
        "name": "Early",
        "output": "e",
        "restored": True,
    }
    assert context.vars == {"keep": 1}
    resume.seed_after(RunContext(), {})  # nothing carried: nothing happens


def test_seeding_says_which_execution_keeps_each_carried_result_whole_and_a_chain_keeps_the_first() -> (
    None
):
    """A result carried from execution A into B and on from B into C is still kept by A: its own ``held_in`` wins over the block's ``execution_id``."""
    context = RunContext()
    resume.seed_after(
        context,
        {
            "execution_id": "exec-B",
            "references": {
                "early": {"id": "early", "name": "Early", "output": "e"},
                "other": {"id": "other", "name": "Other", "output": "o", "held_in": "exec-A"},
            },
        },
    )
    assert context.nodes["Early"]["held_in"] == "exec-B"
    assert context.nodes["Other"]["held_in"] == "exec-A"
    # the same result carried on from this context: the entry keeps the pointer, the one that ran here (no pointer yet) gets the execution's
    context.record(
        {"id": "mine", "name": "Mine", "kind": "code"}, NodeResult("pass", output="m"), "pass"
    )
    carried, held = resume._references(context, ["early", "other", "mine"], "exec-C")
    assert held == {"early": "exec-B", "other": "exec-A", "mine": "exec-C"}
    assert carried["other"]["held_in"] == "exec-A"


def test_two_nodes_of_one_name_keep_both_results_the_second_under_its_id() -> None:
    context = RunContext({"nodes": {"Early": {"id": "first-id", "name": "Early", "output": "1"}}})
    resume._put(context, {"id": "second-id", "name": "Early", "output": "2"})
    assert context.nodes["Early"]["output"] == "1"
    assert context.nodes["Early~second-i"]["output"] == "2"
    resume._put(context, {"id": "first-id", "name": "Early", "output": "again"})  # the same node
    assert context.nodes["Early"]["output"] == "again"


def test_seeding_an_answer_puts_the_carried_results_in_and_the_answer_as_the_asking_nodes_result() -> (
    None
):
    context = RunContext()
    block = {
        "node_id": "ask",
        "node_name": "Ask",
        "references": {"early": {"id": "early", "name": "Early", "output": "e"}},
        "vars": {"keep": 1},
    }
    answer = resume.seed(context, block, approved=True, text="yes please", now="2026-12-02T10:00")
    assert answer["output"] == "true" and answer["data"] == {
        "approved": True,
        "text": "yes please",
    }
    assert context.nodes["Ask"] is answer and context.nodes["Early"]["restored"] is True
    assert resume.seed(RunContext(), block, approved=False, text="", now="n")["output"] == "false"


def test_a_wake_has_no_decision_and_gives_the_waiting_node_the_state_of_its_children() -> None:
    """ADR-182: the block of a *Wait for children* node says ``answer: "wake"``; the start has no decision, the node's result says how far the children were."""
    yes_no = {"block": {}, "approved": True, "text": ""}
    assert resume.decision_of(yes_no) is True
    assert resume.decision_of({**yes_no, "approved": False}) is False
    assert resume.decision_of({"block": {"answer": resume.TEXT}, "approved": None}) is None
    assert resume.decision_of({"block": {"answer": resume.WAKE}, "approved": None}) is None
    output, data = resume.answer_result(None, "", {"from": 7, "count": 2, "done": 2, "total": 3})
    assert output == "2 of 3 done"
    assert data == {"waited": True, "woken_by": 7, "wakes": 2, "done": 2, "total": 3}
    assert resume.answer_result(True, "x") == ("true", {"approved": True, "text": "x"})
    assert resume.summary(0, 0) == "no children yet" and resume.summary(0, 2) == "0 of 2 done"
    context = RunContext()
    block = {
        "node_id": "wait",
        "node_name": "Wait",
        "answer": resume.WAKE,
        "references": {"early": {"id": "early", "name": "Early", "output": "e"}},
    }
    woken = resume.seed(
        context, block, approved=None, text="", now="n", wake={"done": 1, "total": 1}
    )
    assert (woken["kind"], woken["output"], woken["port"]) == (
        "wait_children",
        "1 of 1 done",
        "pass",
    )
    assert woken["data"]["waited"] is True and woken["data"]["woken_by"] is None
    assert woken["data"]["wakes"] == 1, (
        "a wake that says nothing of how many were put together is one"
    )
    assert context.nodes["Wait"] is woken and context.nodes["Early"]["restored"] is True


# ── does the block still fit ─────────────────────────────────────────


def _block(**changes: Any) -> dict[str, Any]:
    return {
        "v": resume.VERSION,
        "pipeline_id": "p1",
        "action_id": "a1",
        "definition_id": "d1",
        "node_id": "ask",
        "node_name": "Ask",
        **changes,
    }


def test_a_block_that_fits_the_published_pipeline_passes() -> None:
    resume.check(_snapshot(), _block())
    resume.check(_snapshot(), _block(kind=resume.AFTER, node_id=None, action_id="a1"))
    resume.check(_snapshot(), _block(kind=resume.AFTER, node_id=None, action_id=None))


@pytest.mark.parametrize(
    ("block", "message"),
    [
        (
            {"v": 99},
            r"^The question was asked by a version of the application that this one cannot continue$",
        ),
        (
            {"pipeline_id": "other"},
            r"^The pipeline of the question is not the pipeline that runs now$",
        ),
        (
            {"kind": resume.AFTER, "node_id": None, "action_id": "gone"},
            r"^The pipeline no longer has the action the run was stopped at$",
        ),
        ({"action_id": "gone"}, r"^The pipeline no longer has the action that asked the question$"),
        (
            {"definition_id": "d2"},
            r"^The pipeline no longer has the action that asked the question$",
        ),
        (
            {"node_id": "removed", "node_name": "Gone node"},
            r'^The published version of the pipeline no longer has the node "Gone node" that asked the question$',
        ),
    ],
)
def test_a_block_that_no_longer_fits_says_what_changed(block: dict[str, Any], message: str) -> None:
    with pytest.raises(resume.ResumeError, match=message):
        resume.check(_snapshot(), _block(**block))
