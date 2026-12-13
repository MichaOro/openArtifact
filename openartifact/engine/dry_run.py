"""What a dry run does with a node that writes (ADR-086).

A dry run runs under real conditions and executes nothing that changes something outside the run. A node whose effect is writing
(``graph/effects.py``) is not run: it is **skipped**, and its step says what it would have done ("Dry run: would have added this
comment: ..."). The step passes and carries ``data.dry_run = true`` and ``data.would_have``; it leaves no result of its own, so a later node
that needs one (the number of a comment it would have made) fails with a message that names the skipped node and says to use mock data
(``engine/context.py``).

What the node would have been given is worked out first: a reference that cannot be resolved, or an address that is not allowed, fails the
step the way the real run would, so the dry run does not hide a mistake behind the skip.
"""

from __future__ import annotations

from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.engine.agent_output import attach_output_file
from openartifact.engine.artifact_card_runner import (
    DELETING_OFF,
    card_ref,
    label_name,
    new_card_changes,
    update_change,
)
from openartifact.engine.artifact_runner import (
    ARCHIVE,
    ARTIFACT_OPERATIONS,
    CREATE,
    DELETE,
    checked_text,
    rendered_changes,
    target_of,
)
from openartifact.engine.chain import pipeline_chain
from openartifact.engine.context import ContextError, RunView, check_url_placement
from openartifact.engine.error_kinds import is_kind
from openartifact.engine.family_runner import place_of
from openartifact.engine.github_runner import BRANCH_WRITES
from openartifact.engine.long_values import spilled_path, whole_text
from openartifact.engine.results import NodeResult, ResultFile, failed
from openartifact.engine.script_runner import files_detail
from openartifact.exceptions import ArtifactError
from openartifact.graph import artifact_changes, artifact_operations
from openartifact.graph.publishing import graph_for_run
from openartifact.models import Graph, GraphKind, NodeKind

SHOWN_CHARS = 300


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= SHOWN_CHARS else text[: SHOWN_CHARS - 1] + "…"


def would_have(node: dict[str, Any], view: RunView) -> str:
    """What the node would have done, in words, with its inputs worked out (raises :class:`ContextError` like the real run)."""
    config = node.get("config") or {}
    kind = node.get("kind")
    if kind == NodeKind.ARTIFACT:
        if artifact_operations.is_new_shape(
            config
        ):  # a Get reads, so it is run and never gets here; what is not offered is said as it is
            return _card_operation_would_have(config, view)
        operation = str(config.get("operation") or "")
        if operation in ARTIFACT_OPERATIONS:
            return _artifact_would_have(operation, config, view)
        text = view.render(str(config.get("text") or ""))
        if config.get("operation") == "Ask the user":
            return f"asked the user this question on the artifact (and the run would have ended there): {_short(text)}"
        if config.get("operation") == "Ask yes or no":
            return f"asked the user this yes or no question on the artifact (and the run would have ended there): {_short(text)}"
        return f"added this comment to the artifact: {_short(text)}"
    if kind == NodeKind.WORKBENCH:
        return _workbench_would_have(config, view)
    if kind == NodeKind.WAIT_CHILDREN:
        return "waited for the children of the card (and the run would have ended there until a child woke it, or gone on at once when they are done)"
    if kind == NodeKind.HTTP:
        method = str(config.get("method") or "GET")
        url = str(config.get("url") or "")
        check_url_placement(url)
        address = view.render(url, percent_encode=True)
        view.render(str(config.get("headers") or ""))
        body = view.render(str(config.get("body") or ""))
        sent = f" with a body of {len(body)} characters" if body else ""
        return f"sent {method} {_short(address)}{sent}"
    if kind == NodeKind.GITHUB:
        operation = str(config.get("operation") or "Get repository")
        repository = view.render(str(config.get("repository") or ""))
        # what a write would have sent: the comment, else the title, the text, the commit message
        comment = ""
        for key in ("comment", "title", "body", "commit_message"):
            if comment := view.render(str(config.get(key) or "")):
                break
        number = view.render(str(config.get("number") or ""))
        where = f" on {repository}" if repository else ""
        target = f" #{number}" if number else ""
        said = f": {_short(comment)}" if comment.strip() else ""
        if (
            operation in BRANCH_WRITES
        ):  # which branch, and at or to which commit (the other texts of the node are no part of it)
            branch = view.render(str(config.get("branch") or ""))
            commit = view.render(str(config.get("commit") or ""))
            how = {"Create branch": "at", "Update branch": "to"}.get(operation, "")
            said = f": branch '{_short(branch)}'" + (f" {how} '{_short(commit)}'" if how else "")
        return f"run the GitHub operation '{operation}'{where}{target}{said}"
    if kind == NodeKind.POSTGRES:
        values = view.render(str(config.get("values") or ""))
        count = len([line for line in values.splitlines() if line.strip()])
        first = str(config.get("query") or "").strip().splitlines()[:1]
        statement = _short(first[0]) if first else "(no statement)"
        return f"run this statement with {count} parameter(s) that is allowed to change data: {statement}"
    if kind == NodeKind.CODE:
        code = str(config.get("code") or "")
        lines = len([line for line in code.splitlines() if line.strip()])
        return f"run the {config.get('language') or 'sh'} script of {lines} line(s)"
    return f"run the node '{node.get('name') or node.get('label') or kind}'"


def _card_operation_would_have(config: dict[str, Any], view: RunView) -> str:
    """What an operation of the Artifact node's second shape that writes would have done (ADR-155, ADR-156, ADR-157), its values worked out; what the real run refuses
    fails the step the same way (the board itself is not asked)."""
    operator = str(artifact_operations.value(config, "operator"))
    resource = str(artifact_operations.value(config, "object"))
    if (operator, resource) not in {
        (op, name) for op, names in artifact_operations.OFFERED.items() for name in names
    } or operator == artifact_operations.GET:
        return f"run the artifact operation '{operator} {resource}'"
    if message := artifact_operations.problem(config):
        raise ContextError(message)
    try:
        where = card_ref(config, view)
    except ArtifactError as error:
        raise ContextError(error.message) from None
    card = f"artifact #{where}" if where else "the artifact of this run"
    if operator == artifact_operations.START:
        return f"started the processing of {card} (with the pipeline, stage and action it has)"
    if operator == artifact_operations.WAKE:
        place = place_of(config)
        there = "" if place is None else f", where it goes on at {' / '.join(place.values())}"
        return f"woke the parent of the artifact of this run{there} (it is told that something changed; whether it goes on depends on what it waits for)"
    if operator == artifact_operations.ARCHIVE:
        return f"archived {card}"
    if operator == artifact_operations.DELETE:
        if not artifact_operations.value(config, "allow_deleting"):
            raise ContextError(DELETING_OFF)
        return f"deleted {card} {'at once' if where else 'when the run ends'}"
    try:
        if operator == artifact_operations.UPDATE:
            row = update_change(resource, config, view)
            if row["change"] == "body" and not row["value"].strip():
                return f"cleared the text of {card}"
            if row["change"] == "field" and not row["value"]:
                return f"cleared the field {row['field']} of {card}"
            return f"changed {card}: {_short(_change_words(row))}"
        if resource == artifact_operations.COMMENT:
            what = artifact_operations.what_is_written(config)
            text = _short(
                checked_text(view, str(artifact_operations.value(config, "value") or ""), what)
            )
            if what == "comment":
                return f"added this comment to the artifact: {text}"
            kind = (
                "question"
                if artifact_operations.value(config, "write_as") == artifact_operations.QUESTION_AS
                else "yes or no question"
            )
            return f"asked the user this {kind} on the artifact (and the run would have ended there): {text}"
        if resource == artifact_operations.LABEL:
            name = _short(label_name(config, view))
            if operator == artifact_operations.CREATE:
                return f"put the label '{name}' on {card}"
            return f"took the label '{name}' off {card}"
        said = "; ".join(_change_words(row) for row in new_card_changes(config, view))
    except ValueError as error:
        raise ContextError(str(error)) from None
    return f"created an artifact: {_short(said)}"


def _artifact_would_have(operation: str, config: dict[str, Any], view: RunView) -> str:
    """What an artifact operation of the Artifact node would have done (ADR-111), its values worked out; a list that could not be done
    fails the step like the real run (the board itself is not asked: nothing is looked up or changed)."""
    if operation == DELETE:
        if not config.get("allow_delete"):
            raise ContextError(
                "Deleting is off: switch on Allow deleting to delete the card of this run"
            )
        return "deleted the artifact of this run when the run ends"
    try:
        where = target_of(config, view)
    except ArtifactError as error:
        raise ContextError(error.message) from None
    card = f"artifact #{where}" if where else "the artifact of this run"
    if operation == ARCHIVE:
        return f"archived {card}"
    try:
        changes = rendered_changes(config, view)
    except ValueError as error:
        raise ContextError(str(error)) from None
    if problem := artifact_changes.run_problem(changes, creating=operation == CREATE):
        raise ContextError(problem)
    said = "; ".join(_change_words(row) for row in changes)
    if operation == CREATE:
        return f"created an artifact: {_short(said)}"
    return f"changed {card}: {_short(said)}"


def _workbench_would_have(config: dict[str, Any], view: RunView) -> str:
    """What a Workbench node would have done (card #241): its file name and content worked out, nothing kept or removed."""
    operation = str(config.get("operation") or "List")
    name = view.render(str(config.get("file_name") or "")).strip()
    if operation == "Remove":
        return f"removed the file '{_short(name)}' from the Workbench of this card"
    text = view.render(str(config.get("source") or ""))
    verb, rename = (
        ("replaced", "")
        if config.get("overwrite")
        else ("kept", " (under a new name if it is taken)")
    )
    return f"{verb} the file '{_short(name)}' of {len(text.encode('utf-8'))} bytes in the Workbench of this card{rename}"


def _change_words(row: dict[str, str]) -> str:
    label = artifact_changes.CHANGES[row["change"]].label.lower()
    if "field" in row:
        return f"{label} {row['field']} = {row.get('value', '')}"
    return f"{label} {row['value']}" if row.get("value") else label


async def placements_of_action(session: AsyncSession, definition_id: str) -> list[dict[str, str]]:
    """Where an action definition is placed in a pipeline (by the version that runs): ``{pipeline_id, pipeline_name, stage_id, stage_name,
    action_id}`` for each placement. A dry run of an action starts at one of them; an action in no pipeline has no way to run (ADR-086)."""
    found: list[dict[str, str]] = []
    pipelines = (
        await session.execute(
            select(Graph.id, Graph.name)
            .where(Graph.kind == GraphKind.PIPELINE)
            .order_by(Graph.name)
        )
    ).all()
    for pipeline_id, name in pipelines:
        content = await graph_for_run(session, pipeline_id)
        stages = {s["id"]: s for s in pipeline_chain(content["nodes"], content["edges"])}
        for node in content["nodes"]:
            stage = stages.get(node.get("stage_id") or "")
            if (
                node["kind"] == NodeKind.ACTION
                and node.get("definition_id") == definition_id
                and stage
            ):
                found.append(
                    {
                        "pipeline_id": pipeline_id,
                        "pipeline_name": str(name),
                        "stage_id": stage["id"],
                        "stage_name": str(stage.get("name") or ""),
                        "action_id": node["id"],
                    }
                )
    return found


def has_mock(node: dict[str, Any]) -> bool:
    """Whether the node of a dry run hands over its stored mock instead of running (ADR-087): the snapshot of the DRAFT carries it, a
    published version and the snapshot of a real run never do."""
    mock = node.get("mock")
    return isinstance(mock, dict) and mock.get("enabled") is True


async def mocked(node: dict[str, Any], limits: Any, view: RunView | None = None) -> NodeResult:
    """The result of a node that has a mock: what was stored, as the node's own result. The node is not run (no call, no tokens, no write); the
    text is never read for ``${...}``. A failing mock leaves by On Fail like a failed node. ``data.mock`` marks the step."""
    mock = node.get("mock") or {}
    data = dict(mock.get("data") or {})
    data["mock"] = True
    outcome: Literal["pass", "fail"] = "fail" if mock.get("outcome") == "fail" else "pass"
    reason = str(mock.get("reason") or "")
    if outcome == "fail" and not reason:
        reason = "Mock data: the stored result is a failure"
    kind = str(mock.get("error_kind") or "")
    files = [ResultFile(str(f["path"]), str(f["content"])) for f in mock.get("files") or []]
    held = {item.path for item in files}
    absent = sorted(
        {path for value in data.values() if (path := spilled_path(value)) and path not in held}
    )
    if (
        absent and outcome == "pass"
    ):  # a result taken from a run names the file of a long text, which is gone with that run (ADR-172)
        note = (
            f"Mock: the data names the file {', '.join(absent)}, but the mock holds no such file, so a reference to that text fails. "
            "Add the file under Files in the Mock tab, or write the text itself into the data"
        )
        reason = f"{reason}. {note}" if reason else note
    if files:  # the list the step shows is the one of the files it carries, not the copy a result of a run left in the data (ADR-172)
        data["files"] = (files_detail(files) or {})["files"]
    result = NodeResult(
        outcome,
        output=str(mock.get("output") or ""),
        reason=reason or None,
        data=data,
        error_kind=kind
        if outcome == "fail" and is_kind(kind)
        else "",  # "": a failure says ``unknown``
        files=files,
    )
    if (
        str(node.get("kind")) == "agent"
    ):  # a long answer is also the file output.md of an agent, as in a real run (ADR-142)
        result.output = whole_text(
            result.output, files
        )  # the output is the whole answer, as in a real run (ADR-175)
        result = attach_output_file(result, str(node.get("name") or ""), limits.files)
    return result


async def skipped(node: dict[str, Any], limits: Any, view: RunView | None = None) -> NodeResult:
    """The result of a node a dry run does not run: a pass that says what it would have done, with no data of its own."""
    try:
        what = would_have(node, view or RunView())
    except ContextError as error:
        return failed(str(error), kind="invalid_input")
    return NodeResult(
        "pass",
        reason=f"Dry run: would have {what}",
        data={"dry_run": True, "would_have": what},
    )
