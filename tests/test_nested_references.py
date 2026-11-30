"""Card #209, defect 1: a field that holds a reference is resolved through (bounded), and what stays unresolved is never silent."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from openartifact.agents.render import fill, resolve_inputs
from openartifact.agents.runtime import run_node
from openartifact.agents.tools import Tool, Toolbox
from openartifact.engine.context import (
    REFERENCE_DEPTH_LIMIT,
    ContextError,
    NodeIndex,
    RunContext,
    RunView,
    unresolved_references,
)
from tests.test_agent_runtime import OK, Scripted, _frozen

REPO = "Durchsuche das Repo: ${card.repository} und erzaehle einen Witz"


def _view(card: dict[str, Any]) -> RunView:
    return RunView(RunContext.initial({"number": 98, "title": "T", **card}), NodeIndex())


def test_a_card_field_that_holds_a_reference_is_resolved_through() -> None:
    view = _view({"promt": REPO, "repository": "MichaOro/vCardOrologas"})
    assert view.render("${card.promt}") == (
        "Durchsuche das Repo: MichaOro/vCardOrologas und erzaehle einen Witz"
    )


def test_an_agent_prompt_that_points_at_such_a_field_is_resolved_through() -> None:
    view = _view({"promt": REPO, "repository": "MichaOro/vCardOrologas"})
    assert "MichaOro/vCardOrologas" in fill("Task: ${card.promt}", [], view=view)
    spec = {"name": "task", "type": "string", "required": True}
    states = resolve_inputs([spec], {"task": "${card.promt}"}, view)
    assert states[0].value is not None and "${card." not in states[0].value


def test_a_circle_is_an_error_that_names_the_way_round() -> None:
    view = _view({"a": "x ${card.b}", "b": "y ${card.a}"})
    with pytest.raises(
        ContextError, match=r"circular.*\$\{card\.a\}.*\$\{card\.b\}.*\$\{card\.a\}"
    ):
        view.render("${card.a}")


def test_the_depth_is_limited() -> None:
    card = {f"f{i}": f"${{card.f{i + 1}}}" for i in range(REFERENCE_DEPTH_LIMIT + 3)}
    card[f"f{REFERENCE_DEPTH_LIMIT + 3}"] = "end"
    with pytest.raises(ContextError, match=f"deeper than {REFERENCE_DEPTH_LIMIT}"):
        _view(card).render("${card.f0}")
    short = {"f0": "${card.f1}", "f1": "${card.f2}", "f2": "end"}
    assert _view(short).render("${card.f0}") == "end"


def test_a_secret_is_never_read_through_a_field() -> None:
    view = _view({"note": "token ${secret:GITHUB}"})
    out = view.render("${card.note}", secrets={"GITHUB": "s3cret"})
    assert "s3cret" not in out
    assert out == "token ${secret:GITHUB}"


def test_the_length_of_the_result_is_limited() -> None:
    card = {"big": "${card.mid}" * 40, "mid": "${card.leaf}" * 40, "leaf": "x" * 2000}
    with pytest.raises(ContextError, match="longer than"):
        _view(card).render("${card.big}")


def test_a_nested_unknown_field_stays_as_written_and_is_found_as_unresolved() -> None:
    out = _view({"a": "see ${card.nothing}"}).render("${card.a}")
    assert out == "see ${card.nothing}"
    assert unresolved_references(out) == ["${card.nothing}"]
    assert unresolved_references("echo ${HOME} and ${secret:X}") == ["${secret:X}"]


def test_a_tool_call_with_an_unresolved_reference_is_refused_not_passed_on() -> None:
    seen: list[dict[str, Any]] = []

    async def run(arguments: dict[str, Any]) -> str:
        seen.append(arguments)
        return "ok"

    async def go() -> Any:
        box = Toolbox([])
        box.add(Tool("github", "d", {"type": "object"}, run))
        return await box.call("c1", "github", json.dumps({"repo": "${card/repository}"}))

    record = asyncio.run(go())
    assert record.error is True
    assert "${card/repository}" in record.result and "not resolved" in record.result
    assert seen == []


def test_a_secret_the_model_wrote_in_a_tool_call_stays_literal_and_the_call_is_made() -> None:
    seen: list[dict[str, Any]] = []

    async def run(arguments: dict[str, Any]) -> str:
        seen.append(arguments)
        return "ok"

    async def go() -> Any:
        box = Toolbox([])
        box.add(Tool("echo", "d", {"type": "object"}, run))
        return await box.call("c1", "echo", json.dumps({"text": "hi ${secret:KEY} ${HOME}"}))

    record = asyncio.run(go())
    assert record.error is False
    assert seen == [{"text": "hi ${secret:KEY} ${HOME}"}]


# ── the agent node (card #98: the prompt of the action points at a field that holds a reference) ──


def _card_view(**fields: str) -> RunView:
    card = {"number": 98, "title": "T", **fields}
    return RunView(RunContext.initial(card), NodeIndex())


async def test_the_prompt_of_the_agent_node_reaches_the_repository_through_the_field() -> None:
    script = Scripted(OK)
    view = _card_view(promt=REPO, repository="MichaOro/vCardOrologas")
    result = await run_node(
        _frozen(user_prompt="Task: ${card.promt}", inputs="ticket = none"),
        view,
        "key",
        complete=script.complete,
        sleep=script.sleep,
    )
    assert result.outcome == "pass"
    sent = script.calls[0]["messages"][-1]["content"]
    assert sent == "Task: Durchsuche das Repo: MichaOro/vCardOrologas und erzaehle einen Witz"
    assert "not resolved" not in (result.reason or "")


async def test_an_unresolved_reference_in_the_prompt_is_a_warning_at_the_step() -> None:
    script = Scripted(OK)
    view = _card_view(promt="Repo: ${card.repository}")  # the field repository does not exist
    result = await run_node(
        _frozen(user_prompt="Task: ${card.promt}", inputs="ticket = none"),
        view,
        "key",
        complete=script.complete,
        sleep=script.sleep,
    )
    assert result.outcome == "pass"
    assert result.reason is not None
    assert "reference ${card.repository} was not resolved" in result.reason
    assert result.detail is not None and result.detail["prompt_warnings"] == [
        "reference ${card.repository} was not resolved"
    ]
