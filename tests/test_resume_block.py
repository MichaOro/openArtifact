"""The block a run keeps when it stops to be continued later (ADR-094, ADR-110, ADR-111): which earlier results and variables it carries, how it is
bounded, and when it no longer fits the pipeline that would run it."""

from __future__ import annotations

from typing import Any

import pytest

from openartifact.engine import resume
from openartifact.engine.context import RunContext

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


def test_a_result_that_is_too_large_loses_its_data_and_says_so() -> None:
    big = {"id": "early", "name": "Early", "output": "o" * 30_000, "data": {"k": "v"}}
    kept = resume._trim(big)
    assert kept["data"] is None and kept["truncated"] is True
    assert kept["output"] == "o" * (resume.ENTRY_MAX_CHARS // 4) + "\n[output truncated]", (
        "the cut says so in the text, a later reference to it is not a silent cut"
    )


def test_a_block_beyond_its_bound_is_refused_when_the_question_is_asked_never_cut() -> None:
    context = _context()
    context.nodes["early"]["output"] = "x" * 20_000
    for i in range(10):  # more carried results than fit
        context.nodes[f"n{i}"] = {"id": f"n{i}", "name": f"N{i}", "output": "y" * 15_000}
    snapshot = _snapshot()
    snapshot["definitions"]["d1"]["nodes"][2]["config"]["more"] = " ".join(
        f"${{node.N{i}.output}}" for i in range(10)
    )
    snapshot["definitions"]["d1"]["nodes"].extend(
        {"id": f"n{i}", "name": f"N{i}", "kind": "code", "config": {}} for i in range(10)
    )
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


def test_a_handover_beyond_its_bound_is_refused_in_plain_words() -> None:
    context = _context()
    context.nodes["ask"]["output"] = "z" * 19_000
    for i in range(10):
        context.nodes[f"n{i}"] = {"id": f"n{i}", "name": f"N{i}", "output": "y" * 15_000}
    snapshot = _snapshot()
    snapshot["nodes"][0]["config"]["more"] = " ".join(f"${{node.N{i}.output}}" for i in range(10))
    snapshot["definitions"]["d1"]["nodes"].extend(
        {"id": f"n{i}", "name": f"N{i}", "kind": "code", "config": {}} for i in range(10)
    )
    with pytest.raises(resume.ResumeError, match=r"^The run would have to keep \d+ KiB"):
        resume.build_after(
            context,
            snapshot,
            pipeline_id="p1",
            stage_id="s1",
            action_id="a1",
            definition_id="d1",
            node=ASK,
        )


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
