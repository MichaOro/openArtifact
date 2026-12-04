"""The Repeat node (card #239, stage A, ADR-122): the visits of the node itself (rounds, the progress rule, the limits, ``limit`` with and
without a connection), whole runs (acceptance scenario C and its variants, a stop in the middle, an error in a round, the replay and the
steps with their ``round``, loops inside loops), the check before publishing and the migration.

For Each, the arrival and the frames it shares with Repeat are tested in ``tests/test_loops.py`` and ``tests/test_for_each.py``."""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from alembic import command
from openartifact.engine import loops
from openartifact.engine.context import (
    ContextError,
    RunContext,
    RunView,
    parse,
    resolve,
)
from openartifact.engine.executors import EXECUTORS, Limits
from openartifact.engine.loops import Arrival
from openartifact.engine.results import NodeResult
from openartifact.models import NodeKind
from tests.agent_support import FakeLlm, completion, make_agent, make_provider
from tests.helpers import (
    alembic_config,
    build_pipeline,
    connect,
    graph_url,
    if_config,
    link,
    make_task,
    node,
    post,
    wait_for_run,
)
from tests.test_agent_tools_run import tool_answer
from tests.test_for_each import Built, _empty, _flow, _run, api, llm

__all__ = ["api", "llm"]  # the fixtures of the For Each tests, used by name

NODE_ID = "99999999-2222-3333-4444-555555555555"
ANALYZER_FORMAT = [
    {"name": "gap_count", "type": "number", "required": True, "description": "Gaps found"},
    {"name": "gaps", "type": "list", "required": True, "description": "The gaps"},
]


# ── the visits of the node, without a whole run ──────────────────────


def _node(**config: Any) -> dict[str, Any]:
    return {"id": NODE_ID, "name": "Refine", "kind": "repeat", "config": config}


async def _visit(
    node: dict[str, Any],
    context: RunContext,
    target: str = "next",
    *,
    source: str = "pass",
    connected: frozenset[str] | None = frozenset({"round", "limit"}),
    **view: Any,
) -> NodeResult:
    """One visit of the node, through the registered executor, like the engine makes it."""
    registered = EXECUTORS[NodeKind.REPEAT]
    assert registered.by_outcome is False  # it chooses its port itself, so it is never retried
    arrival = Arrival(target, source, "", connected, "")
    return await registered.run(node, Limits(), RunView(context, arrival=arrival, **view))


async def _start(node: dict[str, Any], context: RunContext, **view: Any) -> NodeResult:
    return await _visit(node, context, "in", source="out", **view)


async def _rounds(
    node: dict[str, Any], measures: list[Any], **view: Any
) -> tuple[list[NodeResult], RunContext]:
    """Start the node and end one round after the other with the given measures (``var.m``) until it leaves by ``limit`` or fails."""
    context = RunContext()
    seen = [await _start(node, context, **view)]
    for measure in measures:
        if seen[-1].port != "round":
            break
        context.set_vars({"m": measure})
        seen.append(await _visit(node, context, **view))
    return seen, context


def _data(result: NodeResult) -> dict[str, Any]:
    assert result.data is not None
    return result.data


METRIC = {"metric": "${var.m}"}


async def test_the_start_runs_round_one_and_keeps_its_frame_and_state() -> None:
    context = RunContext()
    result = await _start(_node(max_rounds=4), context)
    assert (result.outcome, result.port, result.output) == ("pass", "round", "")
    assert result.data == {"round": 1, "max_rounds": 4, "metrics": [], "stalled": 0}
    assert context.loop == [{"node_id": NODE_ID, "kind": "repeat", "round": 1, "max_rounds": 4}]
    assert NODE_ID in context.loop_state


async def test_the_default_is_five_rounds_and_every_round_end_starts_the_next() -> None:
    node, context = _node(), RunContext()
    seen = [await _start(node, context)]
    for _ in range(4):
        seen.append(await _visit(node, context))
    assert [(r.port, _data(r)["round"], _data(r)["max_rounds"]) for r in seen] == [
        ("round", n, 5) for n in range(1, 6)
    ]
    last = await _visit(node, context)  # the end of round 5
    assert (last.outcome, last.port) == ("pass", "limit")
    assert _data(last)["stop_reason"] == "max_rounds" and _data(last)["round"] == 5
    assert last.reason == (
        "Repeat 'Refine' stopped after 5 rounds (stop reason: max_rounds): the limit of 5 rounds is reached"
    )
    assert context.loop == [] and context.loop_state == {}  # a loop that is left leaves nothing


async def test_one_round_is_the_smallest_loop_and_100_the_largest_a_setting_beyond_is_cut_to_them() -> (
    None
):
    seen, _ = await _rounds(_node(max_rounds=1), [0])
    assert [r.port for r in seen] == ["round", "limit"]
    for given, effective in ((100, 100), (101, 100), (500, 100), (0, 1), (-3, 1)):
        started = await _start(_node(max_rounds=given), RunContext())
        assert _data(started)["max_rounds"] == effective, given


async def test_the_limit_of_the_operator_counts_when_it_is_lower_than_the_setting() -> None:
    seen, context = await _rounds(_node(max_rounds=5), [0, 0, 0], loop_max_rounds=2)
    assert [r.port for r in seen] == ["round", "round", "limit"]
    assert _data(seen[-1])["max_rounds"] == 2
    assert seen[-1].reason is not None
    assert "the limit of 2 rounds is reached (the operator's limit; the node allows 5)" in (
        seen[-1].reason
    )
    # a higher limit of the operator changes nothing: the lower one counts
    started = await _start(_node(max_rounds=3), RunContext(), loop_max_rounds=100)
    assert _data(started)["max_rounds"] == 3
    assert context.loop == []


async def test_the_measure_after_round_one_is_the_baseline_and_two_rounds_without_gain_end_it() -> (
    None
):
    """patience 2: round 1 is the baseline, rounds 2 and 3 without a gain end the loop (a lower measure is better)."""
    seen, _ = await _rounds(_node(**METRIC, max_rounds=9), [2, 2, 2, 2])
    assert [r.port for r in seen] == ["round", "round", "round", "limit"]
    assert [_data(r)["stalled"] for r in seen] == [0, 0, 1, 2]
    assert _data(seen[-1])["stop_reason"] == "no_progress"
    assert _data(seen[-1])["metrics"] == [2, 2, 2] and _data(seen[-1])["round"] == 3
    assert seen[-1].reason is not None
    assert "stopped after 3 rounds (stop reason: no_progress)" in seen[-1].reason
    assert "did not go down by 1 in 2 rounds in a row (last values: 2, 2, 2)" in seen[-1].reason


async def test_a_gain_resets_the_count_of_rounds_without_progress() -> None:
    seen, _ = await _rounds(_node(**METRIC, max_rounds=9), [5, 5, 3, 3, 3])
    assert [r.port for r in seen] == ["round", "round", "round", "round", "round", "limit"]
    assert [_data(r)["stalled"] for r in seen] == [
        0,
        0,
        1,
        0,
        1,
        2,
    ]  # 5, 5 (none), 3 (gain 2), 3, 3
    assert _data(seen[-1])["metrics"] == [5, 5, 3, 3, 3]


async def test_patience_one_ends_at_the_first_round_without_a_gain_and_ten_is_the_most() -> None:
    seen, _ = await _rounds(_node(**METRIC, patience=1, max_rounds=9), [4, 4, 4])
    assert [r.port for r in seen] == ["round", "round", "limit"]
    assert _data(seen[-1])["stop_reason"] == "no_progress"
    # a patience beyond 10 is cut to 10: round 1 is the baseline, rounds 2 to 11 bring no gain, so it ends in round 11
    long, _ = await _rounds(_node(**METRIC, patience=99, max_rounds=100), [1] * 100)
    assert _data(long[-1])["stop_reason"] == "no_progress"
    assert (_data(long[-1])["round"], _data(long[-1])["stalled"]) == (11, 10)


async def test_a_higher_measure_is_better_with_direction_higher() -> None:
    node = _node(**METRIC, direction="higher", max_rounds=9)
    seen, _ = await _rounds(node, [1, 2, 3, 3, 3])
    assert [r.port for r in seen] == ["round", "round", "round", "round", "round", "limit"]
    assert [_data(r)["stalled"] for r in seen] == [0, 0, 0, 0, 1, 2]
    worse, _ = await _rounds(node, [3, 2, 1])  # it gets worse: no progress, from round 2 on
    assert [r.port for r in worse] == ["round", "round", "round", "limit"]
    assert _data(worse[-1])["stop_reason"] == "no_progress"
    # with lower, going up is no progress either
    up, _ = await _rounds(_node(**METRIC, max_rounds=9), [1, 2, 3])
    assert up[-1].port == "limit" and _data(up[-1])["stop_reason"] == "no_progress"


async def test_the_least_gain_can_be_a_decimal_and_is_compared_exactly() -> None:
    """0.3 down to 0.2 is a gain of exactly 0.1 (not 0.0999...): with ``min_improvement`` 0.1 it counts."""
    node = _node(**METRIC, min_improvement=0.1, patience=1, max_rounds=9)
    seen, _ = await _rounds(node, ["0.3", "0.2", "0.1"])
    assert [r.port for r in seen] == ["round", "round", "round", "round"]
    assert _data(seen[-1])["metrics"] == [0.3, 0.2, 0.1]
    small, _ = await _rounds(
        _node(**METRIC, min_improvement="0.5", patience=1, max_rounds=9), ["2", "1.6"]
    )
    assert small[-1].port == "limit" and _data(small[-1])["stalled"] == 1
    zero, _ = await _rounds(_node(**METRIC, min_improvement=0, max_rounds=3), [2, 2, 2])
    assert (
        _data(zero[-1])["stop_reason"] == "max_rounds"
    )  # a gain of 0 is enough: only the limit ends it


async def test_without_a_metric_only_the_limits_count_and_the_measures_stay_empty() -> None:
    seen, _ = await _rounds(_node(max_rounds=3), [7, 7, 7, 7])
    assert [r.port for r in seen] == ["round", "round", "round", "limit"]
    assert all(_data(r)["metrics"] == [] for r in seen)
    assert _data(seen[-1])["stop_reason"] == "max_rounds"


async def test_the_progress_rule_wins_over_the_limit_of_rounds_when_both_apply_at_once() -> None:
    seen, _ = await _rounds(_node(**METRIC, patience=1, max_rounds=2), [4, 4])
    assert seen[-1].port == "limit" and _data(seen[-1])["stop_reason"] == "no_progress"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "many",
        "1,5",
        "1_000",
        "nan",
        "inf",
        "0x10",
        "1e999",
        "1e4000",
        "9" * 41,
        "3 gaps",
        "--1",
    ],
)
async def test_a_measure_that_is_not_a_plain_number_fails_the_node_and_says_what_it_got(
    text: str,
) -> None:
    seen, context = await _rounds(_node(**METRIC), [text])
    result = seen[-1]
    assert (result.outcome, result.port, result.error_kind) == ("fail", "fail", "invalid_input")
    assert result.reason is not None
    shown = text if len(text) <= 80 else text[:80] + "…"
    if text == "1e999":  # a number, but far beyond what a measure may be
        assert result.reason == "Field 'metric' is not a usable number: '1e999'"
    else:
        assert result.reason == (
            f"Field 'metric' is not a number: '{shown}' (it must give a plain number)"
        )
    assert NODE_ID not in context.loop_state  # a failed loop is forgotten


async def test_a_measure_that_cannot_be_read_fails_with_the_reason_of_the_reference() -> None:
    context = RunContext()
    await _start(_node(metric="${var.missing}"), context)
    result = await _visit(_node(metric="${var.missing}"), context)
    assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
    assert result.reason is not None and result.reason.startswith("Field 'metric': ")
    assert "var.missing" in result.reason


async def test_a_measure_may_have_spaces_a_sign_and_an_exponent() -> None:
    seen, _ = await _rounds(_node(**METRIC, max_rounds=9), [" 3\n", "+2", "-1.5e0", "1E1"])
    assert _data(seen[-1])["metrics"] == [3, 2, -1.5, 10]


async def test_time_is_checked_at_the_end_of_a_round_with_a_clock_that_can_be_moved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = iter([1000.0])  # the start; every later reading is two hours on
    monkeypatch.setattr(loops, "monotonic", lambda: next(clock, 1000.0 + 7200))
    seen, _ = await _rounds(_node(max_minutes=60, max_rounds=9), [0, 0])
    assert [r.port for r in seen] == ["round", "limit"]
    assert _data(seen[-1])["stop_reason"] == "time"
    assert seen[-1].reason is not None and "the time of 60 minutes is used up" in seen[-1].reason


async def test_time_that_is_not_used_up_lets_the_next_round_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(loops, "monotonic", lambda: 1000.0)
    seen, _ = await _rounds(_node(max_minutes=1, max_rounds=3), [0, 0, 0])
    assert [r.port for r in seen] == ["round", "round", "round", "limit"]
    assert _data(seen[-1])["stop_reason"] == "max_rounds"


async def test_without_a_connection_at_limit_the_node_fails_with_the_reason_and_what_to_do() -> (
    None
):
    seen, context = await _rounds(_node(max_rounds=2), [0, 0], connected=frozenset({"round"}))
    last = seen[-1]
    assert (last.outcome, last.port, last.error_kind) == ("fail", "fail", "limit_reached")
    assert last.reason == (
        "Repeat 'Refine' stopped after 2 rounds without leaving through its condition (stop reason: max_rounds): "
        "the limit of 2 rounds is reached. Connect its output 'Limit reached' to go on from here"
    )
    assert _data(last)["stop_reason"] == "max_rounds"
    assert context.loop_state == {}
    # the frame stays readable for what handles the failure (as with For Each)
    assert [f["round"] for f in context.loop] == [2]


async def test_no_progress_without_a_connection_at_limit_fails_the_same_way() -> None:
    seen, _ = await _rounds(
        _node(**METRIC, patience=1, max_rounds=9), [3, 3], connected=frozenset({"round"})
    )
    last = seen[-1]
    assert (last.outcome, last.error_kind) == ("fail", "limit_reached")
    assert last.reason is not None and "(stop reason: no_progress)" in last.reason


async def test_a_visit_to_next_before_the_start_fails_with_a_message_that_says_so() -> None:
    result = await _visit(_node(), RunContext())
    assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
    assert (
        result.reason
        == "Repeat 'Refine' was not started: its Next round input is reached before its Start input"
    )


async def test_a_repeat_with_nothing_at_its_round_output_fails_at_the_start() -> None:
    result = await _start(_node(), RunContext(), connected=frozenset({"limit"}))
    assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
    assert result.reason == "The Repeat 'Refine' has nothing connected to its output 'Run round'"


async def test_a_repeat_run_without_an_arrival_fails() -> None:
    result = await EXECUTORS[NodeKind.REPEAT].run(_node(), Limits(), RunView(RunContext()))
    assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
    assert result.reason == "Repeat was run without a connection that leads to it"


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({"direction": "sideways"}, "'sideways' is not a direction (use: lower, higher)"),
        ({"min_improvement": "lots"}, "the setting 'min_improvement' is not a number"),
        ({"min_improvement": -1}, "the setting 'min_improvement' is not a number of 0 or more"),
        ({"min_improvement": "NaN"}, "the setting 'min_improvement' is not a number of 0 or more"),
        ({"patience": "twice"}, "the setting 'patience' is not a whole number"),
        ({"max_rounds": "five"}, "the setting 'max_rounds' is not a whole number"),
    ],
)
async def test_a_setting_that_makes_no_sense_is_said_in_the_first_round_not_at_the_last(
    config: dict[str, Any], message: str
) -> None:
    context = RunContext()
    result = await _start(_node(**config), context)
    assert (result.outcome, result.error_kind, result.reason) == (
        "fail",
        "invalid_input",
        message,
    )
    assert context.loop == [] and context.loop_state == {}


async def test_a_new_start_forgets_what_an_earlier_one_kept() -> None:
    node, context = _node(**METRIC, max_rounds=5), RunContext()
    await _start(node, context)
    context.set_vars({"m": 4})
    await _visit(node, context)
    again = await _start(node, context)
    assert _data(again) == {"round": 1, "max_rounds": 5, "metrics": [], "stalled": 0}
    assert len(context.loop) == 1 and context.loop[0]["round"] == 1


async def test_the_round_and_its_limit_are_read_through_loop_round_and_loop_max_rounds() -> None:
    node, context = _node(max_rounds=3), RunContext()
    await _start(node, context)
    view = RunView(context)

    def read(name: str) -> Any:
        return resolve(parse(name), context, view.index)

    assert (read("loop.round"), read("loop.max_rounds")) == (1, 3)
    await _visit(node, context)
    assert (read("loop.round"), read("loop.max_rounds")) == (2, 3)
    assert view.render("round ${loop.round} of ${loop.max_rounds}") == "round 2 of 3"
    with pytest.raises(ContextError, match=r"there is no For Each here"):
        read("loop.item")  # a Repeat makes no item


def test_outside_a_repeat_the_round_cannot_be_read_and_the_message_says_where_it_works() -> None:
    view = RunView(RunContext())
    with pytest.raises(
        ContextError,
        match=r"there is no Repeat here: \$\{loop\.round\} works only in the branch of a Repeat node",
    ):
        view.render("${loop.round}")
    with pytest.raises(ContextError, match=r"works only in the branch of a Repeat node"):
        view.render("${loop.max_rounds}")


def test_a_field_of_the_round_is_not_a_reference() -> None:
    with pytest.raises(ContextError, match=r"malformed reference"):
        parse("loop.round.extra")


async def test_the_innermost_frame_of_each_kind_answers_when_the_loops_are_nested() -> None:
    from openartifact.engine.loops import run_for_each

    context = RunContext()
    each = {"id": "ee", "name": "Each", "kind": "for_each", "config": {"list": "x\ny"}}
    arrival = Arrival("in", "out", "", frozenset({"each", "done"}), "")
    run_for_each(each, RunView(context, arrival=arrival))
    await _start(_node(max_rounds=2), context)
    view = RunView(context)
    assert view.render("${loop.item}/${loop.index}/${loop.round}/${loop.max_rounds}") == "x/1/1/2"
    assert [f["kind"] for f in context.loop] == ["each", "repeat"]


def test_a_decimal_measure_is_written_as_a_whole_number_when_it_is_one() -> None:
    assert loops._plain(Decimal("3.0")) == 3 and isinstance(loops._plain(Decimal("3.0")), int)
    assert loops._plain(Decimal("0.25")) == 0.25
    assert json.dumps([loops._plain(Decimal("-2"))]) == "[-2]"


# ── acceptance scenario C ────────────────────────────────────────────


def _answers(counts: list[int], *, leave: bool = True) -> list[tuple[Any, ...]]:
    """The script of the test model for Gap Analyzer and Gap Resolver taking turns: the analyzer reports a count of gaps; unless it reports 0
    (and ``leave``: the If leaves the loop) the resolver answers a text."""
    script: list[tuple[Any, ...]] = []
    for count in counts:
        gaps = [f"gap {n}" for n in range(1, count + 1)]
        script.append(
            (200, tool_answer(("c", "report_result", {"gap_count": count, "gaps": gaps})))
        )
        if not (leave and count == 0):
            script.append((200, completion("resolved")))
    return script


def _scenario_c(
    client: TestClient,
    llm: FakeLlm,
    counts: list[int],
    *,
    repeat: dict[str, Any] | None = None,
    limit: str | None = "fail",
    metric: bool = True,
) -> Built:
    """Trigger -> Repeat -(round)-> Agent "Gap Analyzer" -> If "no gaps" -(yes)-> Output On Pass; -(no)-> Agent "Gap Resolver" -> Repeat (next);
    Repeat -(limit)-> Output On Fail (``limit``: ``"pass"`` for On Pass, ``None`` for no connection)."""
    make_provider(client, llm)
    analyzer_agent, resolver_agent = make_agent(client, "Analyze"), make_agent(client, "Resolve")
    action, trigger, output = _empty(client, "Refine epic")
    analyzer = node(
        client,
        action,
        "agent",
        name="Gap Analyzer",
        config={
            "agent_id": analyzer_agent["id"],
            "inputs": "ticket = the epic",
            "answer_format": ANALYZER_FORMAT,
        },
    )
    metric_text = f"${{node:{analyzer['id']}.data.gap_count}}"
    repeat_node = node(
        client,
        action,
        "repeat",
        name="Refine",
        config={
            "max_rounds": 5,
            **(
                {"metric": metric_text, "direction": "lower", "min_improvement": 1}
                if metric
                else {}
            ),
            "patience": 2,
            **(repeat or {}),
        },
    )
    branch = node(
        client,
        action,
        "if",
        name="No gaps",
        config=if_config(metric_text, "=", "0", "number"),
    )
    resolver = node(
        client,
        action,
        "agent",
        name="Gap Resolver",
        config={
            "agent_id": resolver_agent["id"],
            "inputs": f"ticket = ${{node:{analyzer['id']}.data.gaps}}\n"
            "context = round ${loop.round} of ${loop.max_rounds}",
        },
    )
    connect(client, action, trigger, "out", repeat_node, "in")
    connect(client, action, repeat_node, "round", analyzer, "in")
    connect(client, action, analyzer, "pass", branch, "in")
    connect(client, action, branch, "pass", output, "pass")
    connect(client, action, branch, "not_pass", resolver, "in")
    connect(client, action, resolver, "pass", repeat_node, "next")
    if limit == "fail":
        connect(client, action, repeat_node, "limit", output, "fail")
    elif limit == "pass":
        connect(client, action, repeat_node, "limit", output, "pass")
    pipeline = build_pipeline(client, stages=1)
    link(client, pipeline, pipeline["stages"][0][1], action)
    llm.script = _answers(counts)
    built = Built(client, action, pipeline)
    built.nodes = {
        "repeat": repeat_node,
        "analyzer": analyzer,
        "if": branch,
        "resolver": resolver,
        "output": output,
        "trigger": trigger,
    }
    return built


def _of(found: dict[str, Any], kind: str, name: str | None = None) -> list[dict[str, Any]]:
    return [
        s for s in found["steps"] if s["kind"] == kind and (name is None or s["node_name"] == name)
    ]


def test_scenario_c_the_analyzer_reports_3_1_0_gaps_and_the_pipeline_goes_on_after_round_3(
    api: TestClient, llm: FakeLlm
) -> None:
    built = _scenario_c(api, llm, [3, 1, 0])
    found = _run(built)
    assert found["run"]["status"] == "done"
    # the rounds, step by step, each with its round
    visits = _of(found, "repeat")
    assert [(s["port"], s["round"]) for s in visits] == [("round", 1), ("round", 2), ("round", 3)]
    assert visits[-1]["data"] == {
        "round": 3,
        "max_rounds": 5,
        "metrics": [3, 1],
        "stalled": 0,
    }  # the measures of the two rounds that ended; the third one left through the If
    assert [s["round"] for s in _of(found, "agent", "Gap Analyzer")] == [1, 2, 3]
    assert [s["round"] for s in _of(found, "agent", "Gap Resolver")] == [1, 2]
    assert [s["round"] for s in _of(found, "if")] == [1, 2, 3]
    assert _of(found, "output")[-1]["outcome"] == "pass"  # left through On Pass
    assert _of(found, "output")[-1]["round"] == 3  # the round it stopped in stays readable
    # the trigger comes before the loop: no round
    assert _of(found, "trigger")[0]["round"] is None
    # ${loop.round} and ${loop.max_rounds} were read in the prompt of the resolver
    prompts = [h["json"]["messages"][-1]["content"] for h in llm.completions()]
    assert prompts[1] == 'Analyse: ["gap 1","gap 2","gap 3"]\nContext: round 1 of 5'
    assert prompts[3] == 'Analyse: ["gap 1"]\nContext: round 2 of 5'
    # nothing of the loop is left in the stored context once the action has ended
    assert "loop" not in found["context"]


def test_scenario_c_the_replay_shows_the_rounds_and_counts_the_edge_back(
    api: TestClient, llm: FakeLlm
) -> None:
    built = _scenario_c(api, llm, [3, 1, 0])
    found = _run(built)
    flow = _flow(found, api)
    definition = next(v for v in flow["visits"] if v["graph_id"] == built.action["id"])
    nodes = built.nodes
    by = {
        (e["source_id"], e["source_port"], e["target_id"], e["target_port"]): e
        for e in definition["edges"]
    }
    back = by[(nodes["resolver"]["id"], "pass", nodes["repeat"]["id"], "next")]
    into = by[(nodes["repeat"]["id"], "round", nodes["analyzer"]["id"], "in")]
    assert back["count"] == 2 and into["count"] == 3
    assert definition["nodes"].count(nodes["analyzer"]["id"]) == 3
    assert definition["outcome"] == "pass"
    # the steps of the run carry the round (the field is part of the API of a step)
    assert [s["round"] for s in found["steps"] if s["node_name"] == "Gap Analyzer"] == [1, 2, 3]


def test_scenario_c_a_pipeline_that_always_finds_two_gaps_ends_through_limit_after_round_3_with_no_progress(
    api: TestClient, llm: FakeLlm
) -> None:
    built = _scenario_c(api, llm, [2, 2, 2, 2, 2])
    found = _run(built, "failed")
    repeat = _of(found, "repeat")
    leave = repeat[-1]
    assert (leave["port"], leave["outcome"]) == ("limit", "pass")
    assert leave["data"]["stop_reason"] == "no_progress" and leave["data"]["round"] == 3
    assert leave["data"]["metrics"] == [2, 2, 2] and leave["data"]["stalled"] == 2
    assert [s["round"] for s in _of(found, "agent", "Gap Analyzer")] == [1, 2, 3]
    # three analyzers and three resolvers: the resolver of round 3 still ran, its round then ended without a gain; no fourth round
    assert len(llm.completions()) == 6
    # the action fails through its On Fail output, with the message of the Repeat
    assert _of(found, "output")[-1]["outcome"] == "fail"
    assert (
        "Repeat 'Refine' stopped after 3 rounds (stop reason: no_progress)" in found["run"]["note"]
    )


def test_scenario_c_without_a_measure_the_loop_ends_after_five_rounds_through_limit(
    api: TestClient, llm: FakeLlm
) -> None:
    built = _scenario_c(api, llm, [2] * 7, metric=False)
    found = _run(built, "failed")
    leave = _of(found, "repeat")[-1]
    assert (leave["port"], leave["data"]["stop_reason"], leave["data"]["round"]) == (
        "limit",
        "max_rounds",
        5,
    )
    assert leave["data"]["metrics"] == []
    assert [s["round"] for s in _of(found, "agent", "Gap Analyzer")] == [1, 2, 3, 4, 5]
    assert "stopped after 5 rounds (stop reason: max_rounds)" in found["run"]["note"]


def test_scenario_c_limit_can_lead_to_on_pass_to_accept_what_was_reached(
    api: TestClient, llm: FakeLlm
) -> None:
    built = _scenario_c(api, llm, [2] * 4, repeat={"max_rounds": 2}, limit="pass", metric=False)
    found = _run(built)
    assert found["run"]["status"] == "done"
    assert _of(found, "repeat")[-1]["data"]["stop_reason"] == "max_rounds"


def test_scenario_c_limit_without_a_connection_fails_the_node_with_limit_reached_and_a_clear_message(
    api: TestClient, llm: FakeLlm
) -> None:
    built = _scenario_c(api, llm, [2] * 7, limit=None, metric=False)
    found = _run(built, "failed")
    leave = _of(found, "repeat")[-1]
    assert (leave["outcome"], leave["port"], leave["error_kind"]) == (
        "fail",
        "fail",
        "limit_reached",
    )
    assert leave["reason"].startswith(
        "Repeat 'Refine' stopped after 5 rounds without leaving through its condition (stop reason: max_rounds)"
    )
    assert leave["reason"] in found["run"]["note"]  # no silent dead end: the run says why it ended
    assert len(llm.completions()) == 10
    assert "loop" not in found["context"]


def test_the_limit_of_the_operator_ends_a_loop_before_the_setting_of_the_node(
    api: TestClient, llm: FakeLlm
) -> None:
    assert api.put("/api/settings/run-limits", json={"loop_max_rounds": 2}).status_code == 200
    built = _scenario_c(api, llm, [2] * 7, metric=False)
    found = _run(built, "failed")
    leave = _of(found, "repeat")[-1]
    assert leave["data"]["round"] == 2 and leave["data"]["max_rounds"] == 2
    assert "the operator's limit; the node allows 5" in leave["reason"]
    prompts = [h["json"]["messages"][-1]["content"] for h in llm.completions()]
    assert "Context: round 1 of 2" in prompts[1]  # ${loop.max_rounds} is the limit that counts
    # an execution keeps the limit it started with: a later change does not reach it (it is frozen in the snapshot)
    assert api.put("/api/settings/run-limits", json={"loop_max_rounds": 100}).status_code == 200
    assert api.get("/api/settings/run-limits").json()["loop_max_rounds"] == 100


def test_the_steps_of_a_loop_count_against_the_step_limit_and_a_loop_without_end_is_stopped_by_it(
    api: TestClient, llm: FakeLlm
) -> None:
    """The back edge leads to Start, not to Next round: every round starts the loop again, for ever; only the step limit ends it."""
    assert api.put("/api/settings/run-limits", json={"max_steps": 30}).status_code == 200
    action, trigger, output = _empty(api, "Wrong way back")
    repeat = node(api, action, "repeat", name="Again", config={"max_rounds": 3})
    step = node(api, action, "set", name="Step", config={"fields": "x = ${loop.round}"})
    connect(api, action, trigger, "out", repeat, "in")
    connect(api, action, repeat, "round", step, "in")
    connect(api, action, step, "pass", repeat, "in")
    connect(api, action, repeat, "limit", output, "pass")
    pipeline = build_pipeline(api, stages=1)
    link(api, pipeline, pipeline["stages"][0][1], action)
    assert ("warning", "loop_no_next", "Again") in _check(api, action)
    found = _run(Built(api, action, pipeline), "failed")
    assert found["run"]["note"] == (
        "The pipeline does not come to an end: more than 30 steps (Settings > Personal > Execution)"
    )
    assert len(found["steps"]) <= 30
    assert "loop" not in found["context"]


def test_a_back_edge_to_a_node_without_a_counter_ends_at_the_step_limit_never_in_an_endless_run(
    api: TestClient,
) -> None:
    """A plain cycle (no Repeat): nothing counts rounds, so the step limit is the bound that holds."""
    assert api.put("/api/settings/run-limits", json={"max_steps": 25}).status_code == 200
    action, trigger, _output = _empty(api, "Plain cycle")
    first = node(api, action, "set", name="First", config={"fields": "x = 1"})
    second = node(api, action, "set", name="Second", config={"fields": "y = 2"})
    connect(api, action, trigger, "out", first, "in")
    connect(api, action, first, "pass", second, "in")
    connect(api, action, second, "pass", first, "in")
    pipeline = build_pipeline(api, stages=1)
    link(api, pipeline, pipeline["stages"][0][1], action)
    found = _run(Built(api, action, pipeline), "failed")
    assert "more than 25 steps" in found["run"]["note"]
    assert all(s["round"] is None for s in found["steps"])  # no Repeat, no round


# ── a guard sees the rounds ──────────────────────────────────────────


def test_a_guard_on_the_repeat_node_counts_every_round_as_a_run_of_the_node_and_can_stop_in_round_3(
    api: TestClient, llm: FakeLlm
) -> None:
    from tests.test_guards import _at_least, _attach_to, _definition, _group, _published

    built = _scenario_c(api, llm, [2] * 7, metric=False, repeat={"max_rounds": 50})
    guard = _published(
        api,
        **_definition(name="Enough rounds", when=_group(_at_least("runs", 3)), consequence="abort"),
    )
    assert (
        _attach_to(api, guard, built.action, "node", built.nodes["repeat"]["id"]).status_code == 201
    )
    found = _run(built, "failed")
    assert found["run"]["note"].startswith("Aborted by guard Enough rounds")
    visits = _of(found, "repeat")
    assert [s["round"] for s in visits] == [
        1,
        2,
    ]  # the third visit of the node is the guard's: it never ran
    scopes = _flow(found, api)["guards"]["scopes"]
    scope = next(s for s in scopes.values() if s["type"] == "node" and s["name"] == "Refine")
    assert scope["runs"] == 3  # the Repeat node was entered once for every round and for the start


# ── an error in a round, a stop in the middle ────────────────────────


def test_an_error_in_a_round_ends_the_action_and_the_step_of_that_round_says_which(
    api: TestClient, llm: FakeLlm
) -> None:
    built = _scenario_c(api, llm, [3, 1, 0])
    # the analyzer finds 3 gaps; the provider refuses the resolver (a refusal is not tried again, a 500 would be)
    llm.script = [*_answers([3])[:1], (401, {"error": {"message": "Invalid API key", "code": 401}})]
    found = _run(built, "failed")
    resolver = _of(found, "agent", "Gap Resolver")[-1]
    assert resolver["outcome"] == "fail" and resolver["round"] == 1
    assert [s["node_name"] for s in found["steps"] if s["round"] == 2] == []  # no second round
    assert "loop" not in found["context"]  # nothing of the loop outlives the action


def test_a_failed_node_that_leads_back_to_next_round_ends_the_round_and_the_loop_goes_on(
    api: TestClient,
) -> None:
    """On Fail of a node of the branch can lead to Next round: the round is over, the measure is read, the loop goes on."""
    action, trigger, output = _empty(api, "Failing rounds")
    repeat = node(
        api,
        action,
        "repeat",
        name="Again",
        config={"max_rounds": 3, "metric": "${var.n}", "patience": 9},
    )
    work = node(
        api,
        action,
        "set",
        name="Work",
        config={
            "fields": "n = ${loop.round}\nbad = ${var.never_set}",
            "on_failure": "error_output",
        },
    )
    connect(api, action, trigger, "out", repeat, "in")
    connect(api, action, repeat, "round", work, "in")
    connect(api, action, work, "fail", repeat, "next")
    connect(api, action, repeat, "limit", output, "pass")
    pipeline = build_pipeline(api, stages=1)
    link(api, pipeline, pipeline["stages"][0][1], action)
    found = _run(Built(api, action, pipeline), "failed")
    # ``n`` is never set (the node failed before the assignment took effect), so the measure cannot be read: the loop says so
    leave = _of(found, "repeat")[-1]
    assert leave["outcome"] == "fail" and leave["error_kind"] == "invalid_input"
    assert leave["reason"].startswith("Field 'metric': ")


def test_the_variables_of_the_run_are_kept_across_the_rounds_and_after_the_loop(
    api: TestClient,
) -> None:
    action, trigger, output = _empty(api, "Keep variables")
    before = node(api, action, "set", name="Before", config={"fields": "before = kept"})
    repeat = node(api, action, "repeat", name="Again", config={"max_rounds": 3})
    work = node(
        api,
        action,
        "set",
        name="Work",
        config={"fields": "seen = ${loop.round} of ${loop.max_rounds}\nprevious = ${var.seen}"},
    )
    connect(api, action, trigger, "out", before, "in")
    connect(api, action, before, "pass", repeat, "in")
    connect(api, action, repeat, "round", work, "in")
    connect(api, action, work, "pass", repeat, "next")
    connect(api, action, repeat, "limit", output, "pass")
    pipeline = build_pipeline(api, stages=1)
    link(api, pipeline, pipeline["stages"][0][1], action)
    # ``${var.seen}`` does not exist in round 1: the node fails there, so give it a first value
    api.patch(
        f"{graph_url(action)}/nodes/{before['id']}",
        json={"config": {"fields": "before = kept\nseen = none"}},
    )
    found = _run(Built(api, action, pipeline))
    assert found["context"]["vars"] == {
        "before": "kept",
        "seen": "3 of 3",
        "previous": "2 of 3",  # what round 2 left is read in round 3
    }
    works = [s for s in found["steps"] if s["node_name"] == "Work"]
    assert [s["round"] for s in works] == [1, 2, 3]


def test_stopping_a_run_in_the_middle_of_the_loop_ends_it_and_no_later_round_starts(
    api: TestClient, llm: FakeLlm
) -> None:
    built = _scenario_c(api, llm, [4, 3, 2, 1, 0])
    slow = [(status, body, None, 0.5) for status, body, *_ in llm.script]
    llm.script = slow
    task = make_task(api)
    post(api, f"/api/tasks/{task['id']}/run", pipeline_id=built.pipeline["id"])
    deadline = time.monotonic() + 20
    while len(llm.completions()) < 2 and time.monotonic() < deadline:
        time.sleep(0.02)
    assert len(llm.completions()) >= 2, "the loop is running"
    post(api, f"/api/tasks/{task['id']}/run/stop")
    stopped = wait_for_run(api, task, "stopped", timeout=20)
    asked = len(llm.completions())
    time.sleep(1.0)  # a stopped loop does not start another round
    assert len(llm.completions()) == asked < 9
    assert not [
        s for s in stopped["node_results"] if s["node_name"] == "No gaps" and s["round"] == 5
    ]
    execution = api.get(f"/api/tasks/{task['id']}/executions/{stopped['execution_id']}").json()
    assert execution["status"] == "stopped"


# ── an action without a Repeat is as it was ──────────────────────────


def test_an_action_without_a_repeat_has_no_round_and_no_loop_in_its_steps_or_its_context(
    api: TestClient,
) -> None:
    action, trigger, output = _empty(api, "Plain")
    step = node(api, action, "set", name="Step", config={"fields": "x = 1"})
    connect(api, action, trigger, "out", step, "in")
    connect(api, action, step, "pass", output, "pass")
    pipeline = build_pipeline(api, stages=1)
    link(api, pipeline, pipeline["stages"][0][1], action)
    found = _run(Built(api, action, pipeline))
    assert found["steps"] and all(
        s["round"] is None and s["item_index"] is None for s in found["steps"]
    )
    assert "loop" not in found["context"]
    assert found["context"]["vars"] == {"x": "1"}


# ── loops inside loops ───────────────────────────────────────────────


def test_a_for_each_inside_a_repeat_runs_all_items_in_every_round_and_the_steps_carry_both(
    api: TestClient,
) -> None:
    action, trigger, output = _empty(api, "Items in rounds")
    repeat = node(api, action, "repeat", name="Again", config={"max_rounds": 2})
    each = node(api, action, "for_each", name="Each", config={"list": "a\nb"})
    work = node(
        api, action, "set", name="Work", config={"fields": "last = ${loop.item}-${loop.round}"}
    )
    connect(api, action, trigger, "out", repeat, "in")
    connect(api, action, repeat, "round", each, "in")
    connect(api, action, each, "each", work, "in")
    connect(api, action, work, "pass", each, "next")
    connect(api, action, each, "done", repeat, "next")
    connect(api, action, repeat, "limit", output, "pass")
    pipeline = build_pipeline(api, stages=1)
    link(api, pipeline, pipeline["stages"][0][1], action)
    assert _check(api, action) == []  # a For Each in a Repeat is allowed
    found = _run(Built(api, action, pipeline))
    works = [s for s in found["steps"] if s["node_name"] == "Work"]
    assert [(s["round"], s["item_index"]) for s in works] == [(1, 1), (1, 2), (2, 1), (2, 2)]
    assert found["context"]["vars"] == {"last": "b-2"}


def test_a_repeat_inside_a_for_each_starts_its_rounds_again_for_every_item(
    api: TestClient,
) -> None:
    action, trigger, output = _empty(api, "Rounds in items")
    each = node(api, action, "for_each", name="Each", config={"list": "x\ny"})
    repeat = node(api, action, "repeat", name="Again", config={"max_rounds": 2})
    work = node(
        api, action, "set", name="Work", config={"fields": "last = ${loop.item}-${loop.round}"}
    )
    connect(api, action, trigger, "out", each, "in")
    connect(api, action, each, "each", repeat, "in")
    connect(api, action, repeat, "round", work, "in")
    connect(api, action, work, "pass", repeat, "next")
    connect(api, action, repeat, "limit", each, "next")
    connect(api, action, each, "done", output, "pass")
    pipeline = build_pipeline(api, stages=1)
    link(api, pipeline, pipeline["stages"][0][1], action)
    assert _check(api, action) == []  # a Repeat in a For Each is allowed
    found = _run(Built(api, action, pipeline))
    works = [s for s in found["steps"] if s["node_name"] == "Work"]
    assert [(s["item_index"], s["round"]) for s in works] == [(1, 1), (1, 2), (2, 1), (2, 2)]
    assert found["context"]["vars"] == {"last": "y-2"}


# ── a test run, the settings of the node ─────────────────────────────


def test_a_dry_run_goes_through_the_rounds_and_skips_what_writes_in_each_of_them(
    api: TestClient,
) -> None:
    action, trigger, output = _empty(api, "Comment in rounds")
    repeat = node(api, action, "repeat", name="Again", config={"max_rounds": 3})
    comment = node(
        api,
        action,
        "artifact",
        name="Note",
        config={"operation": "Add comment", "text": "Round ${loop.round} of ${loop.max_rounds}"},
    )
    connect(api, action, trigger, "out", repeat, "in")
    connect(api, action, repeat, "round", comment, "in")
    connect(api, action, comment, "pass", repeat, "next")
    connect(api, action, repeat, "limit", output, "pass")
    pipeline = build_pipeline(api, stages=1)
    link(api, pipeline, pipeline["stages"][0][1], action)
    task = make_task(api)
    started = api.post(
        f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"], "dry_run": True}
    )
    assert started.status_code == 201, started.text
    run = wait_for_run(api, task, "done")
    notes = [s for s in run["node_results"] if s["node_name"] == "Note"]
    assert [s["data"]["would_have"] for s in notes] == [
        f"added this comment to the artifact: Round {n} of 3" for n in (1, 2, 3)
    ]
    assert api.get(f"/api/tasks/{task['id']}/comments").json() == []  # nothing was written
    assert [s["round"] for s in notes] == [1, 2, 3]


def test_the_settings_of_the_node_are_checked_when_they_are_saved(api: TestClient) -> None:
    action = post(api, "/api/actions", name="Settings")
    made = node(api, action, "repeat")
    assert made["config"]["max_rounds"] == 5 and made["config"]["patience"] == 2
    url = f"{graph_url(action)}/nodes/{made['id']}"

    def patch(config: dict[str, Any]) -> Any:
        return api.patch(url, json={"config": config})

    assert patch({"max_rounds": 100, "patience": 10, "min_improvement": 0.25}).status_code == 200
    for bad in (
        {"max_rounds": 0},
        {"max_rounds": 101},
        {"patience": 0},
        {"patience": 11},
        {"min_improvement": -1},
        {"direction": "up"},
        {"max_minutes": 0},
        {"max_minutes": 1441},
    ):
        assert patch(bad).status_code == 422, bad
    refused = patch({"metric": "${secret:API_KEY}"})
    assert (
        refused.status_code == 422 and "secret" in refused.text
    )  # a secret would become data in the history


# ── the check before publishing ──────────────────────────────────────


def _check(client: TestClient, action: dict[str, Any]) -> list[tuple[str, str, str]]:
    response = client.get(f"/api/actions/{action['id']}/check")
    assert response.status_code == 200, response.text
    return [(f["level"], f["code"], f["node_name"]) for f in response.json()["findings"]]


def _messages(client: TestClient, action: dict[str, Any], code: str) -> list[str]:
    found = client.get(f"/api/actions/{action['id']}/check").json()["findings"]
    return [f["message"] for f in found if f["code"] == code]


def test_a_repeat_with_no_branch_is_an_error_without_a_way_back_or_a_limit_a_warning(
    api: TestClient,
) -> None:
    action, trigger, output = _empty(api, "Bare")
    repeat = node(api, action, "repeat", name="Again")
    connect(api, action, trigger, "out", repeat, "in")
    connect(api, action, repeat, "limit", output, "pass")
    found = _check(api, action)
    assert ("error", "loop_no_branch", "Again") in found
    assert ("warning", "loop_no_next", "Again") in found
    assert not [f for f in found if f[1] == "loop_no_limit"]
    assert _messages(api, action, "loop_no_branch") == [
        "'Again' has nothing connected to its output 'round': there is no branch to run for each round"
    ]
    step = node(api, action, "set", name="Step", config={"fields": "x = 1"})
    connect(api, action, repeat, "round", step, "in")
    again = _check(api, action)
    assert ("error", "loop_no_branch", "Again") not in again
    assert _messages(api, action, "loop_no_next") == [
        "nothing leads back to the input 'next' of 'Again', so the branch runs only for the first round"
    ]


def test_a_repeat_whose_limit_leads_nowhere_is_a_warning_that_says_the_node_fails_there(
    api: TestClient,
) -> None:
    action, trigger, _output = _empty(api, "No limit")
    repeat = node(api, action, "repeat", name="Again")
    step = node(api, action, "set", name="Step", config={"fields": "x = ${loop.round}"})
    connect(api, action, trigger, "out", repeat, "in")
    connect(api, action, repeat, "round", step, "in")
    connect(api, action, step, "pass", repeat, "next")
    found = _check(api, action)
    assert found == [("warning", "loop_no_limit", "Again")]
    (message,) = _messages(api, action, "loop_no_limit")
    assert message.startswith(
        "nothing is connected to the output 'limit' of 'Again': when its limit of rounds is reached"
    )
    assert "the node fails" in message


def test_loop_round_outside_the_branch_of_a_repeat_is_an_error_and_names_where_it_works(
    api: TestClient,
) -> None:
    action, trigger, output = _empty(api, "Outside")
    before = node(api, action, "set", name="Before", config={"fields": "x = ${loop.round}"})
    repeat = node(api, action, "repeat", name="Again", config={"metric": "${loop.round}"})
    inside = node(api, action, "set", name="Inside", config={"fields": "y = ${loop.max_rounds}"})
    connect(api, action, trigger, "out", before, "in")
    connect(api, action, before, "pass", repeat, "in")
    connect(api, action, repeat, "round", inside, "in")
    connect(api, action, inside, "pass", repeat, "next")
    connect(api, action, repeat, "limit", output, "pass")
    found = _check(api, action)
    assert [f for f in found if f[1] == "loop_outside"] == [("error", "loop_outside", "Before")]
    (message,) = _messages(api, action, "loop_outside")
    assert message == (
        "${loop.round} works only in the branch of a Repeat node (what its output 'round' leads to)"
    )
    # ${loop.item} is a For Each's: in a Repeat it is an error too
    node_item = node(api, action, "set", name="Item", config={"fields": "z = ${loop.item}"})
    connect(api, action, repeat, "round", node_item, "in")
    assert ("error", "loop_outside", "Item") in _check(api, action)


def test_a_repeat_inside_another_repeat_is_an_error_and_two_loops_in_each_other_too(
    api: TestClient,
) -> None:
    action, trigger, output = _empty(api, "Nested")
    outer = node(api, action, "repeat", name="Outer")
    inner = node(api, action, "repeat", name="Inner")
    step = node(api, action, "set", name="Step", config={"fields": "x = 1"})
    connect(api, action, trigger, "out", outer, "in")
    connect(api, action, outer, "round", inner, "in")
    connect(api, action, inner, "round", step, "in")
    connect(api, action, step, "pass", inner, "next")
    connect(api, action, inner, "limit", outer, "next")
    connect(api, action, outer, "limit", output, "pass")
    assert [f for f in _check(api, action) if f[1] == "loop_nested"] == [
        ("error", "loop_nested", "Inner")
    ]
    assert _messages(api, action, "loop_nested") == [
        "'Inner' is in the branch of 'Outer': a Repeat cannot be inside another one"
    ]


def test_a_wired_repeat_and_the_references_of_its_branch_are_clean(api: TestClient) -> None:
    action, trigger, output = _empty(api, "Clean")
    repeat = node(api, action, "repeat", name="Again")
    step = node(
        api,
        action,
        "set",
        name="Step",
        config={"fields": "x = ${loop.round}/${loop.max_rounds}"},
    )
    node(api, action, "set", name="Unused", config={"fields": "y = 1"})
    connect(api, action, trigger, "out", repeat, "in")
    connect(api, action, repeat, "round", step, "in")
    connect(api, action, step, "pass", repeat, "next")
    connect(api, action, repeat, "limit", output, "pass")
    assert _check(api, action) == []
    api.patch(
        f"{graph_url(action)}/nodes/{repeat['id']}",
        json={"config": {"metric": f"${{node:{step['id']}.data.x}}"}},
    )
    assert [
        f for f in _check(api, action) if f[0] == "error"
    ] == []  # the measure may read a node of the branch


# ── the migration ────────────────────────────────────────────────────


def test_migration_0091_allows_repeat_and_the_round_of_a_step_with_the_guard_views_installed(
    at_revision: Callable[[str], Path],
) -> None:
    from openartifact.engine.guard_views import install as install_guard_views

    db = at_revision("0090")
    install_guard_views(db)
    insert = "INSERT INTO graph_nodes (id, graph_id, kind, name) VALUES (?, 'g', ?, ?)"
    edge = (
        "INSERT INTO graph_edges (id, graph_id, source_id, source_port, target_id, target_port) "
        "VALUES (?, 'g', ?, ?, ?, ?)"
    )
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO graphs (id, name, slug, kind) VALUES ('g', 'G', 'g', 'action')")
        with pytest.raises(
            sqlite3.IntegrityError, match=r"CHECK constraint failed: ck_graph_nodes_kind"
        ):
            conn.execute(insert, ("rp", "repeat", "Again"))
        conn.execute(insert, ("fe", "for_each", "Each"))
        conn.execute(insert, ("c", "code", "C"))
        conn.execute(edge, ("e1", "c", "pass", "fe", "in"))
        columns = {r[1] for r in conn.execute("PRAGMA table_info(run_node_results)")}
        views_before = {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")
        }
    assert "round" not in columns and views_before, "the test has guard views installed"
    command.upgrade(alembic_config(), "0091")
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(insert, ("rp", "repeat", "Again"))
        conn.execute(edge, ("e2", "rp", "round", "c", "in"))
        conn.execute(edge, ("e3", "c", "fail", "rp", "next"))
        info = {r[1]: r for r in conn.execute("PRAGMA table_info(run_node_results)")}
        assert "round" in info and info["round"][3] == 0  # a nullable column
        assert "item_index" in info  # what 0090 added is still there
        assert {r[0] for r in conn.execute("SELECT id FROM graph_nodes")} == {"fe", "c", "rp"}
        with pytest.raises(
            sqlite3.IntegrityError, match=r"CHECK constraint failed: ck_graph_nodes_kind"
        ):
            conn.execute(
                insert, ("x", "no_such_kind", "Nope")
            )  # the check is not open to every kind
    command.downgrade(alembic_config(), "0090")
    with sqlite3.connect(db) as conn:
        assert {r[0] for r in conn.execute("SELECT id FROM graph_nodes")} == {"fe", "c"}
        assert conn.execute("SELECT id FROM graph_edges").fetchall() == [("e1",)]
        columns_after = {r[1] for r in conn.execute("PRAGMA table_info(run_node_results)")}
        assert "round" not in columns_after and "item_index" in columns_after
        with pytest.raises(
            sqlite3.IntegrityError, match=r"CHECK constraint failed: ck_graph_nodes_kind"
        ):
            conn.execute(insert, ("rp", "repeat", "Again"))
    command.upgrade(alembic_config(), "head")
