"""A reference reads the same value whatever the size of the run (ADR-174, ADR-175, card #629).

On 2026-12-11 three failures of one run came from one cause: a size limit of the run context (4 KiB of an output, 64 KiB of the whole context, 16 KiB
of an answer document) changed what a mapping read. The rule that follows is in the module text of ``engine/context.py``: **what a reference reads
is the value the node produced, never what a limit left of it.** This file keeps the rule.

The matrix at the top is every form of reference x every size situation of a run. Every cell has the same expected value, the one the node
produced (a fresh small run reads exactly that), read the way the engine reads a node's settings: the files the settings name are loaded first
(``file_references`` and ``spilled_references``), then the text is rendered. A cell that fails names the form and the situation. The second half
drives the engine: a context read back from its stored text, with its restore from the steps of the execution, and the readers of the data of
a result that are not the resolver.

Nothing here calls a model or the network.
"""

from __future__ import annotations

import ast
import asyncio
import json
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import openartifact
from openartifact.agents.answer_format import rendering
from openartifact.config import Settings
from openartifact.engine import context_builder, resume
from openartifact.engine.context import (
    CONTEXT_LIMIT_BYTES,
    NODE_OUTPUT_LIMIT_BYTES,
    REMOVED_OUTPUT,
    TRUNCATED_MARK,
    ContextError,
    NodeIndex,
    RunContext,
    RunView,
    file_references,
    spilled_references,
)
from openartifact.engine.long_values import marker, spill
from openartifact.engine.results import NodeResult, ResultFile
from openartifact.engine.run_files import RunFiles
from openartifact.engine.runner import _restore_whole_outputs
from tests.agent_support import FakeLlm
from tests.helpers import db_session_context, wait_for_run
from tests.test_agent_tools_run import api, llm
from tests.test_run_context import (
    _code,
    _detail,
    _execution_id,
    _start,
    _use_chain,
    ctx_client,
    make_client,
)

__all__ = ["api", "ctx_client", "llm", "make_client"]

NODE_ID = "11111111-1111-1111-1111-111111111111"
NAME = "Gap Analysis"
FILE_PATH = "notes/summary.md"
FIELDS = [
    {"name": "body", "type": "text", "required": True},
    {"name": "items", "type": "list", "required": False},
]


def _text(size: int, line: str = "a line of the answer\n") -> str:
    return (line * (size // len(line) + 1))[:size]


# ── what a node produced, and the context that holds it ──────────────


@dataclass(frozen=True)
class Produced:
    """What one node returned: the text of its ``output``, the fields of its ``data``, and a file. ``spilled`` is an agent whose answer document
    is over the document limit: ``body`` is a file of the node and the document holds a marker (ADR-142, ADR-146, ADR-175)."""

    output: str = "All fine.\n"
    body: str = "the proposed body\n"
    items: tuple[str, ...] = ("alpha", "beta", "gamma")
    notes: str = "notes of the run\n"
    spilled: bool = False
    kind: str = "code"

    def result(self) -> tuple[NodeResult, dict[tuple[str, str], str]]:
        """The result as the engine records it, and the files the node returned (``(node id, path)`` -> text), as the file store holds them."""
        files = {(NODE_ID, FILE_PATH): self.notes}
        if not self.spilled:
            data = {"body": self.body, "items": list(self.items)}
            return NodeResult("pass", output=self.output, data=data), files
        document, left = spill(FIELDS, {"body": self.body, "items": list(self.items)}, 16384)
        assert document["body"] == marker("answer_body.md", len(self.body)), "the body does leave"
        files.update({(NODE_ID, f.path): f.content for f in left})
        text = rendering(document, left)
        return NodeResult("pass", output=text, data=document), files

    @property
    def read_output(self) -> str:
        """The value ``.output`` has to read."""
        return self.result()[0].output


def _node() -> dict[str, Any]:
    return {"id": NODE_ID, "name": NAME, "kind": "code"}


def _fill(context: RunContext, count: int = 30) -> None:
    """Results of other nodes, so many and so large that the context sheds the output and then the data of the older ones (``RunContext._fit``)."""
    for i in range(count):
        context.record(
            {"id": f"filler-{i}", "name": f"Filler {i}", "kind": "code"},
            NodeResult("pass", output="y" * 4000, data={"filler": "z" * 3000}),
            "pass",
        )


def _is_shed(context: RunContext) -> None:
    entry = context.nodes["Gap_Analysis"]
    assert entry["output"] == REMOVED_OUTPUT and entry["data"] is None, "the situation did arise"
    assert len(context.dumps().encode()) <= CONTEXT_LIMIT_BYTES


@dataclass
class Run:
    """A run at the point a node reads: its context, the files of the execution, and the kind of the node that is read."""

    context: RunContext
    files: dict[tuple[str, str], str]
    produced: Produced

    def read(self, text: str) -> str:
        """``text`` as the engine reads the settings of a node: it loads the files the text names, then renders (``Engine._view_with_files``)."""
        graph = {
            "name": "Load",
            "nodes": [{"id": NODE_ID, "kind": self.produced.kind, "name": NAME, "config": {}}],
        }
        index = NodeIndex.of_graphs([graph])
        config = {"value": text}
        wanted = file_references(config) | spilled_references(config, self.context, index)
        listing: dict[str, list[str]] = {}
        for node_id, path in self.files:
            listing.setdefault(node_id, []).append(path)
        loaded = RunFiles(
            {pair: self.files[pair] for pair in wanted if pair in self.files},
            {node_id: sorted(listing.get(node_id, [])) for node_id, _ in wanted},
        )
        view = RunView(self.context, index, files=loaded)
        return view.render(text)


def _recorded(produced: Produced, context: RunContext | None = None) -> Run:
    context = RunContext() if context is None else context
    result, files = produced.result()
    context.record({**_node(), "kind": produced.kind}, result, "pass")
    return Run(context, files, produced)


# ── the forms of a reference ─────────────────────────────────────────

#: Form -> (the reference, what it has to read of what the node produced). Every form is read in every situation below.
FORMS: dict[str, tuple[str, Callable[[Produced], str]]] = {
    "output by id": (f"${{node:{NODE_ID}.output}}", lambda p: p.read_output),
    "output by name": ("${node.Gap_Analysis.output}", lambda p: p.read_output),
    "output by label": (f"${{({NAME}).output}}", lambda p: p.read_output),
    "data.FIELD": (f"${{node:{NODE_ID}.data.body}}", lambda p: p.body),
    "data.FIELD by name": ("${node.Gap_Analysis.data.body}", lambda p: p.body),
    "data.FIELD.INDEX": (f"${{node:{NODE_ID}.data.items.1}}", lambda p: p.items[1]),
    "data.FIELD.length": (f"${{node:{NODE_ID}.data.items.length}}", lambda p: str(len(p.items))),
    "file:PATH": (f"${{node:{NODE_ID}.file:{FILE_PATH}}}", lambda p: p.notes),
    # a node that reads its own result of the round before: a setting of the node itself (card #591)
    "own earlier result": (
        f"previous = ${{node:{NODE_ID}.data.body}}",
        lambda p: f"previous = {p.body}",
    ),
}
#: The answer of an agent that passed is also the file ``output.md``, whatever its size (ADR-174).
AGENT_FORMS = {"file:output.md": (f"${{node:{NODE_ID}.file:output.md}}", lambda p: p.read_output)}


# ── the situations ───────────────────────────────────────────────────

SMALL = Produced()
OUTPUT_14K = Produced(output=_text(14_172))
OUTPUT_256K = Produced(output=_text(260_000), body=_text(20_000, "the proposed body\n"))
BODY_20K = Produced(body=_text(20_000, "the proposed body\n"))
#: A document over 16 KiB: the body is left in a file of the node (an agent with an answer format).
SPILLED = Produced(
    body=_text(22_307, "Gap: the login fails after a timeout.\n"), spilled=True, kind="agent"
)
AGENT_14K = Produced(output=_text(14_172), kind="agent")


def _fresh(produced: Produced) -> Run:
    return _recorded(produced)


def _filled(produced: Produced) -> Run:
    """The context passed 64 KiB: the output and then the data of this node are shed."""
    run = _recorded(produced)
    _fill(run.context)
    _is_shed(run.context)
    return run


def _copy_of(make: Callable[[Produced], Run]) -> Callable[[Produced], Run]:
    """What a guard's action works on (``RunContext.copy``)."""

    def build(produced: Produced) -> Run:
        run = make(produced)
        return Run(run.context.copy(), run.files, run.produced)

    return build


def _rounds(produced: Produced) -> Run:
    """The node ran three times in a loop, the run grew in between; what is read is the last round."""
    context = RunContext()
    for round_no in (1, 2):
        older = Produced(
            output=f"round {round_no}", body=f"body of round {round_no}", items=("x", "y", "z")
        )
        _recorded(older, context)
        _fill(context, 10)
    run = _recorded(produced, context)
    _fill(context)
    _is_shed(context)
    return run


def _again_shed(produced: Produced) -> Run:
    """Shed once, the node ran again and is the newest: its own values, not the shed ones of the round before."""
    context = RunContext()
    _recorded(Produced(output="old output", body="old body", items=("1", "2", "3")), context)
    _fill(context)
    return _recorded(produced, context)


SITUATIONS: dict[str, tuple[Callable[[Produced], Run], Produced]] = {
    "fresh small run": (_fresh, SMALL),
    "output over 4 KiB": (_fresh, OUTPUT_14K),
    "output over 256 KiB": (_fresh, OUTPUT_256K),
    "data of 20 KB": (_fresh, BODY_20K),
    "context over 64 KiB, small result": (_filled, SMALL),
    "context over 64 KiB, long output": (_filled, OUTPUT_14K),
    "context over 64 KiB, long data": (_filled, BODY_20K),
    "answer field over the document limit": (_fresh, SPILLED),
    "answer field over the document limit, context over 64 KiB": (_filled, SPILLED),
    "agent, output over 4 KiB": (_fresh, AGENT_14K),
    "agent, output over 4 KiB, context over 64 KiB": (_filled, AGENT_14K),
    "several rounds of the same node": (_rounds, BODY_20K),
    "several rounds, answer in a file": (_rounds, SPILLED),
    "node ran again after the context shed it": (_again_shed, OUTPUT_14K),
    "guard copy of a fresh run": (_copy_of(_fresh), OUTPUT_14K),
    "guard copy, context over 64 KiB": (_copy_of(_filled), OUTPUT_14K),
    "guard copy, answer in a file, context over 64 KiB": (_copy_of(_filled), SPILLED),
    "guard copy of a run with several rounds": (_copy_of(_rounds), BODY_20K),
}


def _cells() -> list[Any]:
    cells = []
    for situation in SITUATIONS:
        kind = SITUATIONS[situation][1].kind
        for form in {**FORMS, **(AGENT_FORMS if kind == "agent" else {})}:
            cells.append(pytest.param(situation, form, id=f"{situation} | {form}"))
    return cells


@pytest.mark.parametrize(("situation", "form"), _cells())
def test_a_reference_reads_what_the_node_produced_whatever_the_size_of_the_run(
    situation: str, form: str
) -> None:
    build, produced = SITUATIONS[situation]
    reference, expected = {**FORMS, **AGENT_FORMS}[form]
    run = build(produced)
    assert run.read(reference) == expected(produced)


def test_the_spilled_answer_reads_as_the_text_in_the_output_and_through_its_data_field() -> None:
    """The two readings of the same answer agree with each other (ADR-175): the text is the file's, the marker never reaches a mapping."""
    run = _filled(SPILLED)
    written = json.loads(run.read(f"${{node:{NODE_ID}.output}}"))
    assert written["body"] == SPILLED.body == run.read(f"${{node:{NODE_ID}.data.body}}")
    assert "spilled_to_file" not in run.read(f"${{node:{NODE_ID}.output}}")


def test_the_matrix_covers_the_situations_it_names() -> None:
    """The situations that were meant to arise did arise: a cell that does not shed anything would pass for any reader."""
    long_output = _fresh(OUTPUT_14K).context.nodes["Gap_Analysis"]
    assert (
        long_output["truncated"] is True
        and len(long_output["output"]) < NODE_OUTPUT_LIMIT_BYTES + 100
    )
    assert _filled(SMALL).context.nodes["Gap_Analysis"]["output"] == REMOVED_OUTPUT
    copied = _copy_of(_filled)(SMALL).context
    assert copied.nodes["Gap_Analysis"]["data"] is None, (
        "the copy is read back from the stored text"
    )
    spilled = _fresh(SPILLED).context.nodes["Gap_Analysis"]["data"]["body"]
    assert spilled == marker("answer_body.md", len(SPILLED.body))


# ── documented errors: the reason names no size limit ────────────────


def test_a_node_that_has_not_run_says_so_and_names_no_limit() -> None:
    run = Run(RunContext(), {}, SMALL)
    with pytest.raises(ContextError, match=r'node "Gap Analysis" has not run yet') as error:
        run.read(f"${{node:{NODE_ID}.data.body}}")
    assert "limit" not in str(error.value) and "KiB" not in str(error.value)


def test_a_node_that_ran_again_without_data_has_no_data_whatever_the_context_shed_before() -> None:
    """The data of the round before is not read when the newest result has none (a shed one is only the newest result's own)."""
    context = _again_shed(SMALL).context
    _recorded_without_data = NodeResult("pass", output="x")
    context.record(_node(), _recorded_without_data, "pass")
    with pytest.raises(ContextError, match="has no data"):
        Run(context, {}, SMALL).read(f"${{node:{NODE_ID}.data.body}}")


def test_a_field_that_is_not_there_is_the_same_error_in_a_small_and_in_a_shed_context() -> None:
    errors = []
    for build in (_fresh, _filled):
        with pytest.raises(ContextError) as error:
            build(SMALL).read(f"${{node:{NODE_ID}.data.nothing}}")
        errors.append(str(error.value))
    assert errors[0] == errors[1] and "limit" not in errors[0]


def test_a_spilled_text_without_its_file_fails_and_says_where_the_text_is() -> None:
    run = _filled(SPILLED)
    with pytest.raises(ContextError, match=r"answer_body\.md of the run, which could not be read"):
        RunView(
            run.context,
            NodeIndex.of_graphs(
                [
                    {
                        "name": "L",
                        "nodes": [{"id": NODE_ID, "kind": "agent", "name": NAME, "config": {}}],
                    }
                ]
            ),
        ).render(f"${{node:{NODE_ID}.data.body}}")


def test_a_dropped_context_that_is_read_from_stored_text_says_what_it_lacks_without_a_limit() -> (
    None
):
    """A context read back from its stored text has no shed data until the engine restores it: the failure is 'has no data', no size is named."""
    stored = RunContext.loads(_filled(BODY_20K).context.dumps())
    with pytest.raises(ContextError, match="has no data") as error:
        Run(stored, {}, BODY_20K).read(f"${{node:{NODE_ID}.data.body}}")
    assert "KiB" not in str(error.value) and "limit" not in str(error.value)


# ── the readers that are not the resolver ────────────────────────────


def test_the_dry_run_marker_of_a_node_is_seen_although_the_context_shed_its_data() -> None:
    context = RunContext()
    context.record(
        _node(), NodeResult("pass", output="", data={"dry_run": True, "would_have": "sent"}), "pass"
    )
    _fill(context)
    assert context.nodes["Gap_Analysis"]["data"] is None
    with pytest.raises(ContextError, match="was skipped in the dry run"):
        Run(context, {}, SMALL).read(f"${{node:{NODE_ID}.output}}")


def test_the_hint_for_a_workbench_read_is_given_although_the_context_shed_its_data() -> None:
    def failing(shed: bool) -> str:
        context = RunContext()
        context.record(
            {**_node(), "kind": "workbench"},
            NodeResult("pass", output="", data={"path": "a.md", "files": ["a.md"]}),
            "pass",
        )
        if shed:
            _fill(context)
            assert context.nodes["Gap_Analysis"]["data"] is None
        graph = {
            "name": "L",
            "nodes": [{"id": NODE_ID, "kind": "workbench", "name": NAME, "config": {}}],
        }
        view = RunView(
            context, NodeIndex.of_graphs([graph]), files=RunFiles({}, {NODE_ID: ["a.md"]})
        )
        with pytest.raises(ContextError, match="Hand over as") as error:
            view.render(f"${{node:{NODE_ID}.file:other.md}}")
        return str(error.value)

    assert failing(shed=True) == failing(shed=False)


def _nodes_source(context: RunContext, names: list[str]) -> str:
    view = RunView(context, NodeIndex(), "task-1", "exec-1")
    sections = asyncio.run(
        context_builder.read_sources(
            [{"source": "nodes", "names": names}],
            view=view,
            cards=None,
            comments=None,
            item_limit=100_000,
        )
    )
    return "\n".join(sections["nodes"].items)


def test_build_context_shows_the_output_of_a_node_whatever_the_context_cut_of_it() -> None:
    fresh = _nodes_source(_fresh(OUTPUT_14K).context, [NAME])
    shed = _nodes_source(_filled(OUTPUT_14K).context, [NAME])
    assert fresh == shed and OUTPUT_14K.output.strip() in fresh
    assert "cut by the run" not in fresh, "the whole text is there, nothing was cut"


def test_build_context_says_so_when_the_run_has_only_the_cut_output() -> None:
    stored = RunContext.loads(_fresh(OUTPUT_14K).context.dumps())
    assert "[output was cut by the run]" in _nodes_source(stored, [NAME])


def test_build_context_shows_the_document_a_handover_tool_made_whatever_the_context_shed() -> None:
    def shown(shed: bool) -> str:
        context = RunContext()
        context.record(
            {"id": "h-1", "name": "Hand over", "kind": "handover_tool"},
            NodeResult("pass", output="", data={"verdict": "ok", "reasons": ["a", "b"]}),
            "pass",
        )
        if shed:
            _fill(context)
            assert context.nodes["Hand_over"]["data"] is None
        view = RunView(context, NodeIndex(), "task-1", "exec-1")
        sections = asyncio.run(
            context_builder.read_sources(
                [{"source": "handovers", "names": []}],
                view=view,
                cards=None,
                comments=None,
                item_limit=10_000,
            )
        )
        return "\n".join(sections["handovers"].items)

    assert shown(True) == shown(False) and "verdict: ok" in shown(True)


class _Gateway:
    def __init__(self) -> None:
        self.keys: list[str | None] = []

    async def create(self, changes: Any, author: Any, key: str | None) -> dict[str, Any]:
        self.keys.append(key)
        return {"number": 5, "title": "T", "url": "/?artifact=5", "lane": "backlog"}

    def is_deleted(self, task_id: str) -> bool:
        return False


class _Author:
    def __init__(self, *args: Any) -> None:
        pass


def _visits(shed: bool) -> list[str | None]:
    """The idempotency keys of the Artifact node's Create in three visits of the same node, in a run recorded as the engine records it."""
    from openartifact.engine.artifact_runner import CREATE, run_artifact

    config = {"operation": CREATE, "changes": [{"change": "title", "value": "T"}]}
    gateway = _Gateway()
    context = RunContext()

    async def visit() -> NodeResult:
        view = RunView(context, NodeIndex(), "task-1", "exec-1")
        return await run_artifact(
            config, node_name="Make", view=view, gateway=None, author_factory=_Author,
            artifacts=gateway, node_id=NODE_ID,  # type: ignore[arg-type]
        )  # fmt: skip

    for _ in range(3):
        result = asyncio.run(visit())
        context.record({"id": NODE_ID, "name": "Make", "kind": "artifact"}, result, "pass")
        if shed:
            _fill(context)
            assert context.nodes["Make"]["data"] is None
    return gateway.keys


def test_the_visit_of_the_artifact_node_counts_on_in_a_context_that_shed_its_data() -> None:
    expected = [f"run:exec-1:{NODE_ID}:{n}" for n in (1, 2, 3)]
    assert _visits(shed=False) == expected, "a later visit of the node is a new card"
    assert _visits(shed=True) == expected


def test_a_question_carries_the_data_a_context_shed_and_the_new_run_reads_it() -> None:
    carried_body = Produced(body=_text(12_000, "the proposed body\n"))  # under ENTRY_MAX_CHARS
    context = _filled(carried_body).context
    entry = context.nodes["Gap_Analysis"]
    carried = resume._trim(entry, context.whole_output(entry), context.whole_data(entry))
    assert carried["data"]["body"] == carried_body.body and carried["output"] == carried_body.output
    new = RunContext()
    resume._put(new, {**carried, "restored": True})
    assert Run(new, {}, carried_body).read(f"${{node:{NODE_ID}.data.body}}") == carried_body.body


def test_a_result_of_30000_characters_is_carried_whole_and_the_new_run_reads_its_data() -> None:
    """Was ``..._larger_than_a_question_carries_fails_with_the_documented_mark`` (ADR-174 section 3, ADR-105): a result over 20,000 characters lost its data. The
    carrying has no such limit any more (ADR-142, the standard length of a content string); the data and the output of 30,000 characters come through."""
    produced = Produced(body="b" * 30_000)
    run = _recorded(produced)
    context = run.context
    entry = context.nodes["Gap_Analysis"]
    carried = resume._trim(
        entry, context.whole_output(entry), context.whole_data(entry), held_in="exec-1"
    )
    assert carried["data"]["body"] == produced.body and carried["output"] == produced.output
    new = RunContext()
    resume._put(new, {**carried, "restored": True})
    assert Run(new, {}, SMALL).read(f"${{node:{NODE_ID}.data.body}}") == produced.body


def test_a_result_over_the_entry_bound_whose_execution_is_gone_fails_with_the_reason() -> None:
    """The one place where the carrying still has a bound: a result over ``ENTRY_MAX_CHARS`` is carried by reference. When the execution that keeps it whole
    has been deleted, a reference to its data says why there is none (it never says only 'has no data')."""
    run = _recorded(Produced(body="b" * (resume.ENTRY_MAX_CHARS + 1)))
    context = run.context
    entry = context.nodes["Gap_Analysis"]
    carried = resume._trim(
        entry, context.whole_output(entry), context.whole_data(entry), held_in="exec-1"
    )
    assert carried["data"] is None and carried["output"].endswith(TRUNCATED_MARK)
    new = RunContext()
    resume._put(new, {**carried, "restored": True})
    with pytest.raises(
        ContextError,
        match=r"has no data: its result was carried over from an earlier execution.*no longer holds it",
    ):
        Run(new, {}, SMALL).read(f"${{node:{NODE_ID}.data.body}}")


def test_a_spilled_text_after_a_question_fails_with_the_name_of_its_file_and_no_size() -> None:
    """Known exception: the files of an execution end with it (a question ends it), so the text of a field that was left in a file is not there in the
    run that goes on. The marker is carried (it is small); the reference says where the text was and never passes the marker on as the text."""
    just_over = Produced(body=_text(17_000, "the proposed body\n"), spilled=True, kind="agent")
    context = _filled(
        just_over
    ).context  # the answer is also in the output, so the carried result is as long as the text
    entry = context.nodes["Gap_Analysis"]
    carried = resume._trim(entry, context.whole_output(entry), context.whole_data(entry))
    assert carried["data"]["body"] == marker("answer_body.md", 17_000)
    new = RunContext()
    resume._put(new, {**carried, "restored": True})
    with pytest.raises(ContextError, match=r"kept in the file answer_body\.md of the run") as error:
        Run(new, {}, just_over).read(f"${{node:{NODE_ID}.data.body}}")
    assert "KiB" not in str(error.value)


# ── the engine: a context read back from its stored text ─────────────

BODY = (
    "the proposed body\n" * 280
)  # about 5 KB: the last line of a Code node's output is its result and is read up to 8 KiB
LONG_LINE = "x" * 14172
HEAD = (
    "import json\n"
    f"body = {BODY!r}\n"
    f"print({LONG_LINE!r})\n"
    "print(json.dumps({'ok': True, 'data': {'body': body, 'items': ['alpha', 'beta', 'gamma']}}))\n"
)
PADDING = (
    "import json\n"
    "print('y' * 100)\n"
    "print(json.dumps({'ok': True, 'data': {'filler': 'z' * 7500}}))\n"
)
PADS = 10  # together with the Head over 64 KiB, so the stored context sheds the output and then the data of the oldest results


def _restored(client: TestClient, settings: Settings) -> tuple[RunContext, RunContext, str]:
    """A run of Code nodes whose results together are over 64 KiB, its stored context, the same context after the engine's restore, and the
    whole output of the first node as its step holds it."""
    pipeline, task, _ = _use_chain(
        client,
        ("code", "Head", _code(HEAD, "python")),
        *[("code", f"Pad {n}", _code(PADDING, "python")) for n in range(PADS)],
    )
    _start(client, pipeline, task)
    done = wait_for_run(client, task, "done")
    execution_id = _execution_id(client, task)
    step = next(r for r in done["node_results"] if r["node_name"] == "Head")
    url = f"/api/tasks/{task['id']}/executions/{execution_id}/steps/{step['id']}"
    whole = client.get(url).json()["output"]
    stored = json.dumps(_detail(client, task)["context"])
    bare = RunContext.loads(stored)
    restored = RunContext.loads(stored)

    async def restore() -> None:
        async with db_session_context(settings) as session:
            await _restore_whole_outputs(session, execution_id, restored)

    asyncio.run(restore())
    return bare, restored, whole


def test_the_engine_restores_what_a_context_shed_when_it_reads_the_stored_text_again(
    ctx_client: TestClient, migrated_settings: Settings
) -> None:
    bare, restored, whole = _restored(ctx_client, migrated_settings)
    head = bare.nodes["Head"]
    assert len(whole) > 14172, "the step holds the whole output"
    assert head["data"] is None and head["output"] == REMOVED_OUTPUT, "the stored text did shed it"
    node_id = head["id"]
    graph = {
        "name": "Load",
        "nodes": [{"id": node_id, "kind": "code", "name": "Head", "config": {}}],
    }
    index = NodeIndex.of_graphs([graph])
    expected = {
        f"${{node:{node_id}.data.body}}": BODY,
        f"${{node:{node_id}.data.items.1}}": "beta",
        "${node.Head.data.items.2}": "gamma",
        f"${{node:{node_id}.output}}": whole,
    }
    for reference, value in expected.items():
        assert RunView(restored, index).render(reference) == value, reference
    with pytest.raises(ContextError, match="has no data"):
        RunView(bare, index).render(f"${{node:{node_id}.data.body}}")
    assert restored.dumps() == bare.dumps(), "what is restored is not stored"


# ── the context file of a Code node (ADR-174 addendum 6) ────────────

SPILLED_TEXT = _text(17_000, "A line of the report with an umlaut ä and a euro €.\n")
SPILLED_LIST = [f"item {n}: " + "x" * 400 for n in range(50)]  # 50 items is the most a list holds
#: Two fields that are each over the document limit: the longest leaves first, the second leaves because the rest is still over it.
CODE_FIELDS = [
    {"name": "report", "type": "text", "required": True},
    {"name": "items", "type": "list", "required": False},
]


def _answered(context: RunContext | None = None) -> tuple[RunContext, dict[tuple[str, str], str]]:
    """An agent answered with a text and a list that both were left in files: the context holds the document with two markers."""
    document, left = spill(CODE_FIELDS, {"report": SPILLED_TEXT, "items": SPILLED_LIST}, 16384)
    assert {f.path for f in left} == {"answer_report.md", "answer_items.json"}
    context = RunContext() if context is None else context
    context.record(
        {**_node(), "kind": "agent"},
        NodeResult("pass", output=rendering(document, left), data=document),
        "pass",
    )
    return context, {(NODE_ID, f.path): f.content for f in left}


def _file_of(context: RunContext, files: dict[tuple[str, str], str] | None) -> dict[str, Any]:
    """``context.json`` as a Code node would read it, with the files the engine loaded for it (``None``: none)."""
    loaded = RunFiles(files, {}) if files is not None else None
    file: dict[str, Any] = json.loads(RunView(context, NodeIndex(), files=loaded).context_file())
    return file


def test_the_context_file_has_the_text_and_the_list_a_node_left_in_files() -> None:
    context, files = _answered()
    data = _file_of(context, files)["nodes"]["Gap_Analysis"]["data"]
    assert data["report"] == SPILLED_TEXT and data["items"] == SPILLED_LIST
    assert "spilled_to_file" not in json.dumps(data)
    assert "spilled_to_file" in context.dumps(), "the stored context still holds the markers"


def test_the_context_file_has_what_a_node_left_in_files_also_when_the_context_shed_its_data() -> (
    None
):
    context, files = _answered()
    _fill(context)
    assert context.nodes["Gap_Analysis"]["data"] is None
    assert context.spilled_files() == set(files), "the engine finds the files in the data it shed"
    data = _file_of(context, files)["nodes"]["Gap_Analysis"]["data"]
    assert data["report"] == SPILLED_TEXT and data["items"] == SPILLED_LIST


def test_the_context_file_has_the_data_the_context_shed() -> None:
    context = _recorded(BODY_20K).context
    _fill(context)
    data = _file_of(context, None)["nodes"]["Gap_Analysis"]["data"]
    assert data == {"body": BODY_20K.body, "items": list(BODY_20K.items)}


def test_the_context_file_of_a_run_with_nothing_to_restore_is_the_stored_context() -> None:
    context = _recorded(OUTPUT_14K).context  # a cut output only: the outputs stay what they are
    assert context.spilled_files() == set()
    view = RunView(context, NodeIndex())
    assert view.context_file() == context.dumps()
    node = json.loads(view.context_file())["nodes"]["Gap_Analysis"]
    assert node["truncated"] is True and node["output"].endswith(TRUNCATED_MARK)


def test_a_marker_whose_file_is_not_there_stays_a_marker_in_the_context_file() -> None:
    context, files = _answered()
    only_one = {k: v for k, v in files.items() if k[1] == "answer_items.json"}
    data = _file_of(context, only_one)["nodes"]["Gap_Analysis"]["data"]
    assert data["items"] == SPILLED_LIST
    assert data["report"] == marker("answer_report.md", len(SPILLED_TEXT))
    assert _file_of(context, None)["nodes"]["Gap_Analysis"]["data"]["items"] == marker(
        "answer_items.json", len(json.dumps(SPILLED_LIST, ensure_ascii=False, indent=2))
    )


def test_what_the_context_file_gets_back_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    from openartifact.engine.limits import RunLimits

    context, files = _answered()
    # the bound is the run's (four times its whole outputs, ADR-178): made small here
    monkeypatch.setattr(RunLimits, "restore_bytes", property(lambda self: 10_000))
    data = _file_of(context, files)["nodes"]["Gap_Analysis"]["data"]
    assert data == context.nodes["Gap_Analysis"]["data"], (
        "it does not fit: the data stays as stored"
    )


def test_the_outputs_in_the_context_file_stay_the_capped_ones() -> None:
    """ADR-174 section 2: a script that needs a whole output takes it through a reference; only the data comes back whole."""
    context, files = _answered()
    _fill(context)
    node = _file_of(context, files)["nodes"]["Gap_Analysis"]
    assert node["output"] == REMOVED_OUTPUT and node["truncated"] is True


def test_the_files_a_code_node_needs_are_loaded_within_a_bound(
    ctx_client: TestClient, migrated_settings: Settings
) -> None:
    """``run_files.load_within`` reads the sizes first and loads the smallest files that fit; a file that does not fit is not loaded."""
    from openartifact.engine import run_files
    from openartifact.engine.results import FileLimits

    pipeline, task, _ = _use_chain(ctx_client, ("code", "Any", _code("printf x")))
    _start(ctx_client, pipeline, task)
    wait_for_run(ctx_client, task, "done")
    execution_id = _execution_id(ctx_client, task)
    texts = {"a.md": "x" * 100, "b.md": "y" * 5000, "c.md": "z" * 300}
    wanted = {(NODE_ID, path) for path in texts} | {(NODE_ID, "missing.md")}

    async def go() -> tuple[RunFiles, RunFiles]:
        async with db_session_context(migrated_settings) as session:
            await run_files.keep(
                session,
                execution_id,
                NODE_ID,
                1,
                [ResultFile(path, text) for path, text in texts.items()],
                FileLimits(),
            )
            return (
                await run_files.load_within(session, execution_id, wanted, 1000),
                await run_files.load_within(session, execution_id, wanted, 100_000),
            )

    small, large = asyncio.run(go())
    assert small.contents == {(NODE_ID, "a.md"): texts["a.md"], (NODE_ID, "c.md"): texts["c.md"]}
    assert large.contents == {(NODE_ID, path): text for path, text in texts.items()}


READER = (
    "import json\n"
    "d = json.load(open('context.json'))['nodes']['Ask']['data']\n"
    "print(json.dumps({'report': [type(d['report']).__name__, len(d['report'])],\n"
    "                  'items': [type(d['items']).__name__, len(d['items']), d['items'][-1][:12]]}))\n"
)


def _agent_then_code(client: TestClient, llm: FakeLlm, answer: dict[str, Any]) -> dict[str, Any]:
    """A real run without a real model: an agent (a scripted fake) answers with ``answer``, then a Code node reads ``context.json``; what it printed."""
    from tests.agent_support import completion, make_agent, make_provider
    from tests.helpers import (
        build_pipeline,
        connect,
        graph_url,
        kind_of,
        link,
        make_task,
        node,
        post,
    )
    from tests.test_agent_tools_run import tool_answer

    make_provider(client, llm)
    action = post(client, "/api/actions", name="Review")
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    ask = node(
        client,
        action,
        "agent",
        name="Ask",
        config={
            "agent_id": make_agent(client)["id"],
            "inputs": "ticket = T-1",
            "answer_format": CODE_FIELDS,
        },
    )
    reader = node(client, action, "code", name="Reader", config=_code(READER, "python"))
    connect(client, action, trigger, "out", ask, "in")
    connect(client, action, ask, "pass", reader, "in")
    connect(client, action, reader, "pass", output, "pass")
    pipeline = build_pipeline(client, stages=1)
    link(client, pipeline, pipeline["stages"][0][1], action)
    llm.script = [(200, tool_answer(("c1", "report_result", answer))), (200, completion("done"))]
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    done = wait_for_run(client, task, "done", timeout=30)
    detail = client.get(f"/api/tasks/{task['id']}/executions/{done['execution_id']}").json()
    stored = detail["context"]["nodes"]["Ask"]["data"]
    return {"printed": json.loads(detail["context"]["nodes"]["Reader"]["output"]), "stored": stored}


def test_a_code_node_reads_the_text_and_the_list_a_node_left_in_files(
    api: TestClient, llm: FakeLlm
) -> None:
    run = _agent_then_code(api, llm, {"report": SPILLED_TEXT, "items": SPILLED_LIST})
    assert run["stored"]["items"] == marker(
        "answer_items.json", run["stored"]["items"]["characters"]
    ), "the stored context still holds the markers"
    assert run["printed"] == {
        "report": ["str", len(SPILLED_TEXT)],
        "items": ["list", 50, SPILLED_LIST[-1][:12]],
    }


def test_a_code_node_reads_an_answer_without_markers_as_it_always_did(
    api: TestClient, llm: FakeLlm
) -> None:
    run = _agent_then_code(api, llm, {"report": "short", "items": ["a", "b"]})
    assert (run["stored"]["report"], run["stored"]["items"]) == ("short", ["a", "b"])
    assert run["printed"] == {"report": ["str", 5], "items": ["list", 2, "b"]}


# ── the readers of the data and the output of a result ───────────────

#: Every place in ``openartifact/engine`` and ``openartifact/agents`` that reads ``x["data"]``, ``x["output"]``, ``x.get("data")`` or ``x.get("output")``
#: (not a write), as ``(file, function, the thing read from, key)`` with how many times it happens there. The resolver itself reads the entry with
#: a key it computes (``entry.get(ref.field)``), which is not listed: it is the one place that reads through ``whole_output`` and ``whole_data``.
#: A new reader fails ``test_every_reader_of_data_and_output_is_known`` until it is added here with its class:
#:
#: ``accessor``: the context's own accessors and what keeps what the context sheds (they hold the entry's own value as the fallback).
#: ``safe``: reads the value through ``whole_output`` / ``whole_data`` (or only compares with it), a matrix cell below proves it.
#: ``restore``: puts the whole values back into a context that was read from its stored text, from the steps of the execution.
#: ``stored``: reads the stored context on purpose, because the contract says so (ADR-174: the Code node's context file, the cut text marks itself).
#: ``unrelated``: not an entry of a run context (a model's answer, a mock, a script's report).
KNOWN_READERS: dict[tuple[str, str, str, str], tuple[int, str]] = {
    ("engine/context.py", "RunContext._fit", "entry", "data"): (2, "accessor: keeps the data it sheds"),
    ("engine/context.py", "RunContext._fit", "entry", "output"): (3, "accessor: keeps the output it sheds"),
    ("engine/context.py", "RunContext.cap_restored", "entry", "output"): (1, "accessor: the whole text of a carried result, kept beside"),
    ("engine/context.py", "RunContext.whole_data", "entry", "data"): (2, "accessor"),
    ("engine/context.py", "RunContext.whole_output", "entry", "output"): (1, "accessor"),
    ("engine/context.py", "RunView.context_file", "entry", "data"): (4, "safe: compares with what whole_data gives to see what the stored one lacks; test_the_context_file_*"),
    ("engine/context_builder.py", "_handover_block", "entry", "data"): (2, "safe: gets the entry with the data a reference reads; test_build_context_shows_the_document_*"),
    ("engine/context_builder.py", "read_sources", "result", "output"): (1, "safe: compares with whole_output to tell a cut text; test_build_context_*"),
    ("engine/resume.py", "_trim", "entry", "output"): (1, "safe: compares with the whole output the caller passes; test_a_question_carries_*"),
    ("engine/resume.py", "_trim", "kept", "data"): (1, "safe: puts in the whole data the caller passes where the entry has none; test_a_question_carries_the_data_a_context_shed_*"),
    ("engine/resume.py", "_by_reference", "kept", "data"): (1, "safe: a result over ENTRY_MAX_CHARS is carried by reference, the data stays whole in the steps of its execution and is put back (ADR-142, ADR-105); test_a_result_that_is_larger_*"),
    ("engine/resume.py", "_by_reference", "kept", "output"): (1, "safe: the same, the head of the output ends with the mark"),
    ("engine/runner.py", "_put_back", "entry", "data"): (1, "restore: test_the_engine_restores_what_a_context_shed_*, test_content_standard_carrying"),
    ("engine/runner.py", "_put_back", "entry", "output"): (1, "restore: the same"),
    ("engine/context.py", "evicted_references", "entry", "data"): (1, "restore: finds the data a reference reads that the run let go of from memory, put back from the step before the node runs (card #632 WP5); test_size_limits_stored"),
    ("engine/code_runner.py", "interpret", "report", "data"): (1, "unrelated: the result a script printed"),
    ("engine/script_runner.py", "parse_result", "raw", "data"): (1, "unrelated: the result a script returned"),
    ("engine/script_runner.py", "parse_result", "raw", "output"): (1, "unrelated: the result a script returned"),
    ("engine/dry_run.py", "mocked", "mock", "data"): (1, "unrelated: the stored mock of a node"),
    ("engine/dry_run.py", "mocked", "mock", "output"): (1, "unrelated: the stored mock of a node"),
    ("agents/client.py", "check_key", "body", "data"): (1, "unrelated: the answer of a provider"),
    ("agents/client.py", "list_models", "body", "data"): (1, "unrelated: the answer of a provider"),
    ("agents/external/opencode.py", "OpenCodeAdapter.parse", "data", "data"): (1, "unrelated: a line of the external agent's stream"),
}  # fmt: skip

_KEYS = {"data", "output"}


def _scan(source: str, relative: str) -> Counter[tuple[str, str, str, str]]:
    """The reads of ``["data"]``, ``["output"]``, ``.get("data")`` and ``.get("output")`` in ``source`` (see :data:`KNOWN_READERS`)."""
    found: Counter[tuple[str, str, str, str]] = Counter()
    scope: list[str] = []

    class Finder(ast.NodeVisitor):
        def _enter(self, node: ast.AST) -> None:
            scope.append(node.name)  # type: ignore[attr-defined]
            self.generic_visit(node)
            scope.pop()

        visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = _enter  # noqa: N815

        def visit_Call(self, node: ast.Call) -> None:
            func, args = node.func, node.args
            if (
                isinstance(func, ast.Attribute)
                and func.attr == "get"
                and args
                and isinstance(args[0], ast.Constant)
                and args[0].value in _KEYS
            ):
                found[(relative, ".".join(scope), ast.unparse(func.value), args[0].value)] += 1
            self.generic_visit(node)

        def visit_Subscript(self, node: ast.Subscript) -> None:
            key = node.slice
            if (
                isinstance(node.ctx, ast.Load)
                and isinstance(key, ast.Constant)
                and key.value in _KEYS
            ):
                found[(relative, ".".join(scope), ast.unparse(node.value), key.value)] += 1
            self.generic_visit(node)

    Finder().visit(ast.parse(source))
    return found


def _readers() -> Counter[tuple[str, str, str, str]]:
    root = Path(openartifact.__file__).parent
    found: Counter[tuple[str, str, str, str]] = Counter()
    for folder in ("engine", "agents"):
        for path in sorted((root / folder).rglob("*.py")):
            found += _scan(path.read_text(encoding="utf-8"), str(path.relative_to(root)))
    return found


def test_every_reader_of_data_and_output_is_known() -> None:
    """A reader of the data or the output of a result that is not listed fails here. Read it through ``RunContext.whole_output`` / ``whole_data``
    (or prove in the matrix above that it does not depend on size), then add it to :data:`KNOWN_READERS` with its class."""
    found = _readers()
    known = Counter({key: count for key, (count, _why) in KNOWN_READERS.items()})
    new = sorted((found - known).items())
    gone = sorted((known - found).items())
    assert not new, (
        f"new reader(s) of the data or the output of a result: {new}. Make sure it reads what a reference reads "
        "(RunContext.whole_output / whole_data) and add it to KNOWN_READERS with its class"
    )
    assert not gone, f"readers in KNOWN_READERS that are not in the code any more: {gone}"


def test_the_scan_sees_a_reader_and_no_write_and_no_other_key() -> None:
    """The scan itself is not hollow: it finds the reads of the keys with their place, and neither a write nor a read of another key."""
    source = (
        "class C:\n"
        "    def f(self, entry, other):\n"
        "        entry['data'] = None\n"
        "        return entry.get('data'), entry['output'], other.get('name'), other['kind']\n"
    )
    assert _scan(source, "x.py") == Counter(
        {("x.py", "C.f", "entry", "data"): 1, ("x.py", "C.f", "entry", "output"): 1}
    )
    assert _readers()[("engine/runner.py", "_put_back", "entry", "data")] == 1
