"""The output of an agent with an answer format is the whole answer, also a field the document left in a file (ADR-175, card #627).

A field above the document limit is a file of the node and the document holds a marker (ADR-142). ``.output`` and ``output.md`` used to render that
marker; a reader of the output (the judge agent of card 591) got an object where it expected the text. Now they carry the text; the document,
``.data.FIELD`` and the files stay as they were. A consumer whose input arrives cut or as such a marker says so in its step.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.agents.answer_format import rendering
from openartifact.agents.render import cut_input_warnings, resolve_inputs
from openartifact.agents.schemas import InputState
from openartifact.config import Settings
from openartifact.engine.context import (
    TRUNCATED_MARK,
    NodeIndex,
    RunContext,
    RunView,
)
from openartifact.engine.dry_run import mocked
from openartifact.engine.limits import RunLimits
from openartifact.engine.long_values import marker, spill, whole, whole_text
from openartifact.engine.results import FileLimits, NodeResult, ResultFile
from openartifact.engine.runner import _restore_whole_outputs
from tests.agent_support import FakeLlm, completion, make_agent, make_provider
from tests.helpers import (
    build_pipeline,
    connect,
    db_session_context,
    graph_url,
    kind_of,
    link,
    make_task,
    node,
    post,
    wait_for_run,
)
from tests.test_agent_tools_run import api, llm, tool_answer

__all__ = ["api", "llm"]

FIELDS = [
    {"name": "report", "type": "text", "required": True},
    {"name": "autonomous", "type": "list", "required": False},
    {"name": "verdict", "type": "text", "required": False},
]
#: Together above the document limit (16 KiB): the text, the longest field, is left in a file, the list stays in the document.
REPORT = ("A line of the report with an umlaut ä and a euro €.\n" * 400)[:13_000]
ITEMS = [f"item {n}: " + "x" * 60 for n in range(50)]
NODE_ID = "22222222-2222-2222-2222-222222222222"


def _answer() -> dict[str, Any]:
    return {"report": REPORT, "autonomous": ITEMS, "verdict": "ok"}


# ── the rendering, alone ─────────────────────────────────────────────


def test_a_field_left_in_a_file_is_rendered_with_its_text_and_the_document_is_not_changed() -> None:
    document, files = spill(FIELDS, _answer(), 16384)
    assert document["report"] == marker("answer_report.md", len(REPORT)), (
        "the document holds a marker"
    )
    written = json.loads(rendering(document, files))
    assert written["report"] == REPORT
    assert written["autonomous"] == ITEMS, "a list is a list again, not text and not an object"
    assert written["verdict"] == "ok"
    assert document["report"] == marker("answer_report.md", len(REPORT)), (
        "the document stays as it is"
    )
    assert "spilled_to_file" not in rendering(document, files)


def test_a_marker_whose_file_is_not_there_stays_a_marker_and_nothing_is_made_up() -> None:
    document = {"report": marker("answer_report.md", 5), "verdict": "ok"}
    assert whole(document, []) == document
    assert whole(document, [ResultFile("answer_other.md", "x")]) == document


def test_a_stored_mock_output_that_holds_a_marker_gets_the_text_of_the_file_it_holds() -> None:
    old = json.dumps({"report": marker("answer_report.md", 5), "verdict": "ok"}, indent=2)
    files = [ResultFile("answer_report.md", "hello")]
    assert json.loads(whole_text(old, files)) == {"report": "hello", "verdict": "ok"}
    assert whole_text(old, []) == old, "no file, no change"
    assert whole_text("free text {not json", files) == "free text {not json"
    assert whole_text('{"a": 1}', files) == '{"a": 1}', "no marker, no change"


# ── a real run ───────────────────────────────────────────────────────


def _run(
    api: TestClient, llm: FakeLlm, *, second_input: str, got: str = "${(Ask).output}"
) -> tuple[dict[str, Any], dict[str, Any]]:
    """trigger -> Ask (answer format) -> Use (Edit Fields: ``got`` is ``got``, ``{id}`` is the id of Ask) -> Second (an agent that gets ``ticket`` from ``second_input``)."""
    make_provider(api, llm)
    action = post(api, "/api/actions", name="Review")
    trigger, output = kind_of(api, action, "trigger"), kind_of(api, action, "output")
    for edge in api.get(graph_url(action)).json()["edges"]:
        api.delete(f"{graph_url(action)}/edges/{edge['id']}")
    agent_id = make_agent(api)["id"]
    ask = node(
        api,
        action,
        "agent",
        name="Ask",
        config={"agent_id": agent_id, "inputs": "ticket = T-1", "answer_format": FIELDS},
    )
    use = node(
        api,
        action,
        "set",
        name="Use",
        config={"fields": "got = " + got.replace("{id}", ask["id"])},
    )
    second = node(
        api,
        action,
        "agent",
        name="Second",
        config={"agent_id": agent_id, "inputs": f"ticket = {second_input}"},
    )
    connect(api, action, trigger, "out", ask, "in")
    connect(api, action, ask, "pass", use, "in")
    connect(api, action, use, "pass", second, "in")
    connect(api, action, second, "pass", output, "pass")
    pipeline = build_pipeline(api, stages=1)
    link(api, pipeline, pipeline["stages"][0][1], action)
    llm.script = [
        (200, tool_answer(("c1", "report_result", _answer()))),
        (200, completion("done")),
    ]
    task = make_task(api)
    post(api, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    done = wait_for_run(api, task, "done", timeout=30)
    detail = api.get(f"/api/tasks/{task['id']}/executions/{done['execution_id']}").json()
    steps = {s["node_id"]: s for s in done["node_results"]}
    return detail["context"], {
        "steps": steps,
        "ask": ask,
        "second": second,
        "task": task,
        "done": done,
    }


@pytest.mark.parametrize(
    "reference", ["${(Ask).output}", "${node:{id}.output}", "${node:{id}.file:output.md}"]
)
def test_every_reference_to_the_output_of_a_spilled_answer_gives_the_text(
    api: TestClient, llm: FakeLlm, reference: str
) -> None:
    context, _run_data = _run(api, llm, second_input="${(Ask).output}", got=reference)
    got = context["vars"]["got"]
    written = json.loads(got)
    assert written["report"] == REPORT and written["autonomous"] == ITEMS
    assert "spilled_to_file" not in got
    prompt = json.dumps(llm.completions()[-1]["json"]["messages"], ensure_ascii=False)
    assert json.dumps(ITEMS[7], ensure_ascii=False)[1:-1] in prompt, "the next agent got the answer"
    assert "spilled_to_file" not in prompt


def test_the_data_of_the_answer_and_its_reference_are_unchanged(
    api: TestClient, llm: FakeLlm
) -> None:
    context, _run_data = _run(
        api, llm, second_input="${(Ask).data.report}", got="${(Ask).data.verdict}"
    )
    ask = context["nodes"]["Ask"]
    assert ask["data"]["report"] == marker("answer_report.md", len(REPORT)), "(ADR-146)"
    assert ask["data"]["autonomous"] == ITEMS
    assert context["vars"]["got"] == "ok"
    prompt = json.dumps(llm.completions()[-1]["json"]["messages"], ensure_ascii=False)
    assert json.dumps(REPORT, ensure_ascii=False)[1:-1] in prompt, (
        "the data reference follows the spill"
    )


def test_the_step_shows_the_whole_answer_and_the_files_stay_as_they_were(
    api: TestClient, llm: FakeLlm
) -> None:
    _context, run = _run(api, llm, second_input="${(Ask).output}")
    step = run["steps"][run["ask"]["id"]]
    url = f"/api/tasks/{run['task']['id']}/executions/{run['done']['execution_id']}/steps/{step['id']}"
    stored = api.get(url).json()
    assert json.loads(stored["output"])["report"] == REPORT
    listed = {f["path"] for f in stored["data"]["files"]}
    assert listed == {"answer_report.md", "output.md"}


def test_a_consumer_of_a_whole_answer_gets_no_hint(api: TestClient, llm: FakeLlm) -> None:
    _context, run = _run(api, llm, second_input="${(Ask).output}")
    step = run["steps"][run["second"]["id"]]
    assert "arrived" not in (step["reason"] or "")


def test_a_consumer_of_an_answer_the_run_bound_let_go_of_gets_the_whole_answer_from_the_step(
    api: TestClient, llm: FakeLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR-175 gave this consumer the capped output with a hint (`arrived cut`): the run bound of ADR-174 had let the whole answer go. The step
    keeps it whole, so since card #645 the engine puts it back before the agent runs and keeps it for that node however small the bound: the
    input is the whole answer and there is no hint."""
    monkeypatch.setattr(
        RunLimits, "full_output_chars", property(lambda self: 1000)
    )  # no whole output fits the run's bound (ADR-178): the answer is let go of as soon as it is recorded
    _context, run = _run(api, llm, second_input="${(Ask).output}")
    step = run["steps"][run["second"]["id"]]
    assert step["outcome"] == "pass", step["reason"]
    assert "arrived" not in (step["reason"] or "") and TRUNCATED_MARK not in (step["reason"] or "")
    ask = run["steps"][run["ask"]["id"]]
    url = (
        f"/api/tasks/{run['task']['id']}/executions/{run['done']['execution_id']}/steps/{ask['id']}"
    )
    whole = api.get(url).json()["output"]
    assert json.loads(whole)["report"] == REPORT, "the step keeps the whole answer"
    messages = llm.completions()[-1]["json"]["messages"]
    assert any(whole in str(m.get("content")) for m in messages), (
        "the whole answer reached the agent"
    )


def test_a_context_read_again_gets_the_whole_answer_back_from_the_step(
    api: TestClient, llm: FakeLlm, migrated_settings: Settings
) -> None:
    context, run = _run(api, llm, second_input="${(Ask).output}")
    restored = RunContext.loads(json.dumps(context))
    ask = restored.nodes["Ask"]
    assert ask["truncated"] is True and "spilled_to_file" not in json.dumps(ask["output"])
    assert restored.whole_output(ask) == ask["output"], "read back: only the capped output"

    async def restore() -> None:
        async with db_session_context(migrated_settings) as session:
            await _restore_whole_outputs(session, run["done"]["execution_id"], restored)

    asyncio.run(restore())
    written = json.loads(restored.whole_output(ask))
    assert written["report"] == REPORT and written["autonomous"] == ITEMS


# ── the dry run with a mock ──────────────────────────────────────────


def test_a_mocked_agent_with_a_spilled_answer_behaves_like_a_run() -> None:
    document, files = spill(FIELDS, _answer(), 16384)
    node = {
        "kind": "agent",
        "name": "Ask",
        "mock": {
            "enabled": True,
            "outcome": "pass",
            "output": json.dumps(
                document, indent=2
            ),  # a mock stored before the output held the text
            "data": document,
            "files": [{"path": f.path, "content": f.content} for f in files],
        },
    }
    result = asyncio.run(mocked(node, SimpleNamespace(files=FileLimits())))
    assert json.loads(result.output)["report"] == REPORT
    assert "spilled_to_file" not in result.output
    assert result.data is not None and result.data["report"] == document["report"], "data unchanged"
    by_path = {f.path: f.content for f in result.files}
    assert by_path["output.md"] == result.output, "output.md is the whole answer, as in a run"
    assert by_path["answer_report.md"] == REPORT


# ── the hint, alone ──────────────────────────────────────────────────


def _view(context: RunContext) -> RunView:
    graph = {"name": "A", "nodes": [{"id": NODE_ID, "kind": "agent", "name": "Gap", "config": {}}]}
    return RunView(context, NodeIndex.of_graphs([graph]))


def _ran(text: str) -> RunContext:
    context = RunContext()
    context.record(
        {"id": NODE_ID, "name": "Gap", "kind": "agent"}, NodeResult("pass", output=text), "pass"
    )
    return context


def _input_of(context: RunContext) -> list[InputState]:
    specs = [{"name": "resualt", "type": "string"}]
    states = resolve_inputs(specs, {"resualt": "${(Gap).output}"}, _view(context))
    assert [s.state for s in states] == ["mapped"], [s.error for s in states]
    return states


def test_an_input_that_arrives_cut_is_named_with_its_number_of_characters() -> None:
    states = [
        InputState(
            name="resualt",
            type="string",
            required=False,
            state="mapped",
            value="start of the text\n" + TRUNCATED_MARK,
        )
    ]
    assert cut_input_warnings(states) == [
        f"input `resualt` arrived cut at {len(states[0].value or ''):,} characters (it holds the mark {TRUNCATED_MARK})"
    ]


def test_an_input_that_arrives_as_a_spill_marker_is_named_with_the_file_and_the_characters() -> (
    None
):
    value = json.dumps(marker("answer_autonomous.json", 14822), indent=2)
    states = [
        InputState(name="resualt", type="string", required=False, state="mapped", value=value)
    ]
    [hint] = cut_input_warnings(states)
    assert (
        "input `resualt`" in hint
        and "answer_autonomous.json" in hint
        and "14,822 characters" in hint
    )


def test_a_whole_input_gets_no_hint_also_when_it_talks_about_markers() -> None:
    states = [
        InputState(name="a", type="string", required=False, state="mapped", value="a whole text"),
        InputState(
            name="b", type="string", required=False, state="mapped", value='{"spilled_to_file": 1}'
        ),
        InputState(name="c", type="string", required=False, state="default", value=TRUNCATED_MARK),
    ]
    assert cut_input_warnings(states) == [], (
        "an object that is no marker, and a default, are no hint"
    )


def test_an_input_resolved_from_a_context_that_holds_only_the_cut_output_fails_and_says_why() -> (
    None
):
    long = "word " * 3000
    assert cut_input_warnings(_input_of(_ran(long))) == [], (
        "the run holds the whole output: no hint"
    )
    reloaded = RunContext.loads(
        _ran(long).dumps()
    )  # read back from its stored text: only the capped output is there
    # card #645: the capped output is never the value; the input fails and says why (the engine puts it back from the step before a node runs)
    specs = [{"name": "resualt", "type": "string"}]
    [state] = resolve_inputs(specs, {"resualt": "${(Gap).output}"}, _view(reloaded))
    assert state.state == "error" and state.value is None
    assert 'the whole output of node "Gap" is not kept any more' in (state.error or "")
