"""What the wake-up of the queue is told about one start: ``WakeOutcome`` is a type, the loop handles each of its members, and it does not
try an entry that was gone a second time in the same wake-up."""

from __future__ import annotations

import ast
import asyncio
import inspect
from collections.abc import Callable, Coroutine
from typing import Any

import pytest

from openartifact.engine import queue as run_queue
from openartifact.engine import waker
from openartifact.engine.waker import WakeOutcome
from tests.engine_owner_support import _admission


class _NoSession:
    """A session of nothing: the queue is read through a patched ``head``."""

    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *exc: Any) -> None:
        return None


def _entry(n: int = 1) -> run_queue.Entry:
    return run_queue.Entry(n, f"execution-{n}", f"task-{n}", {"pipeline_id": "p"})


class _Heads:
    """The entries ``head`` answers one after the other (the last one again and again when ``repeat``), and how often it was asked."""

    def __init__(self, entries: list[run_queue.Entry], *, repeat: bool = False) -> None:
        self.entries = entries
        self.repeat = repeat
        self.asked = 0

    async def __call__(self, session: Any) -> run_queue.Entry | None:
        self.asked += 1
        if self.asked <= len(self.entries):
            return self.entries[self.asked - 1]
        return self.entries[-1] if self.repeat else None


def _waker(
    monkeypatch: pytest.MonkeyPatch,
    heads: _Heads,
    start: Callable[[run_queue.Entry], Coroutine[Any, Any, WakeOutcome]],
) -> waker.Waker:
    async def nothing() -> None:
        return None

    async def not_called(entry: run_queue.Entry) -> WakeOutcome:
        raise AssertionError("a queued start was woken as a waiting run")

    def quiet() -> Coroutine[Any, Any, None]:
        return nothing()

    owner = waker.Waker(
        _admission(),
        open_session=_NoSession,  # type: ignore[arg-type]
        publish_places=nothing,
        start_entry=start,
        wake_waiting=not_called,
        quiet_wake=quiet,
    )
    monkeypatch.setattr(owner, "sync_queued", nothing)
    monkeypatch.setattr(run_queue, "head", heads)
    return owner


def test_the_outcomes_are_the_strings_that_logs_and_tests_know() -> None:
    assert {member.name: member.value for member in WakeOutcome} == {
        "STARTED": "started",
        "GONE": "gone",
        "KEPT": "kept",
        "BLOCKED": "blocked",
    }
    assert str(WakeOutcome.GONE) == "gone"
    assert f"{WakeOutcome.KEPT}" == "kept"


@pytest.mark.parametrize("outcome", list(WakeOutcome), ids=lambda member: member.value)
def test_the_wake_loop_handles_every_outcome(
    monkeypatch: pytest.MonkeyPatch, outcome: WakeOutcome
) -> None:
    """``started`` counts and goes on, ``gone`` goes on, ``kept`` and ``blocked`` end the wake-up (first in first out)."""
    attempts: list[str] = []

    async def start(entry: run_queue.Entry) -> WakeOutcome:
        attempts.append(entry.task_id)
        return outcome

    heads = _Heads([_entry(1), _entry(2)])
    owner = _waker(monkeypatch, heads, start)

    started = asyncio.run(owner.wake())

    goes_on = outcome in (WakeOutcome.STARTED, WakeOutcome.GONE)
    assert attempts == (["task-1", "task-2"] if goes_on else ["task-1"])
    assert started == (2 if outcome is WakeOutcome.STARTED else 0)
    assert (
        owner.admission.slots.busy("task-1") is False
    )  # the mark of the start is gone in every case


def _wake_method() -> ast.AsyncFunctionDef:
    tree = ast.parse(inspect.getsource(waker))
    (cls,) = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Waker"]
    (method,) = [n for n in cls.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "wake"]
    return method


def test_the_wake_loop_names_every_outcome_and_ends_in_assert_never() -> None:
    """A new member that the loop does not handle is reported by mypy: the ``match`` ends in ``assert_never``, and no outcome is compared as
    a string."""
    method = _wake_method()
    (match,) = [n for n in ast.walk(method) if isinstance(n, ast.Match)]
    named = {
        node.attr
        for case in match.cases
        for node in ast.walk(case.pattern)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "WakeOutcome"
    }
    assert named == {member.name for member in WakeOutcome}
    last = match.cases[-1]
    assert (
        isinstance(last.pattern, ast.MatchAs) and last.pattern.pattern is None
    )  # the case that catches the rest
    calls = [
        n.func.id
        for stmt in last.body
        for n in ast.walk(stmt)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
    ]
    assert calls == ["assert_never"]
    strings = {
        n.value
        for n in ast.walk(method)
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    }
    assert strings.isdisjoint({member.value for member in WakeOutcome})
