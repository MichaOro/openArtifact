"""The holder of a branch (ADR-183, 6.6): one run of this process that pushes to a repository and branch at a time. A second one is refused
before any job starts, never queued, and the branch is given back when the run ends in every way (it ended, failed, was cancelled, raised).
What the holder does not see (another instance, a person) is the expected value of the push, tested with the real server in
``test_external_job_script.py``."""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import Iterator
from typing import Any

import pytest

from openartifact.agents.external import branch_holder
from openartifact.agents.external.branch_holder import HOLDER, BranchBusyError, BranchHolder
from openartifact.engine import external_runner
from openartifact.engine.context import NodeIndex, RunContext, RunView
from openartifact.engine.executors import _agent
from openartifact.runtime.base import Job
from openartifact.runtime.protocol import JobOutcome, StreamOutput
from tests.test_external_node import PUSHING, VIEW, _limits, _node, _view
from tests.test_external_service import KEY, OPEN, TOKEN, TRANSCRIPT, StandIn, _ok

SITE = "https://github.com/acme/site"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


# ── the owner ────────────────────────────────────────────────────────


def test_a_second_run_on_the_same_repository_and_branch_is_refused_with_who_holds_it_and_since_when() -> (
    None
):
    clock = Clock()
    holder = BranchHolder(clock)
    first = holder.take(SITE, "export-csv", step="Code", execution_id="e1")
    clock.now += 4 * 60 + 20
    with pytest.raises(BranchBusyError) as refused:
        holder.take(SITE, "export-csv", step="Fix", execution_id="e2")
    assert str(refused.value) == (
        "The branch export-csv is being worked on by the step Code, started 4 min ago: a branch has one run that pushes to it at a time. "
        "Start this step again when that run has ended"
    )
    assert holder.holdings() == (first,)  # the refusal changed nothing: the first still holds it


@pytest.mark.parametrize(
    ("seconds", "said"),
    [
        (5, "less than a minute ago"),
        (59, "less than a minute ago"),
        (60, "1 min ago"),
        (3599, "59 min ago"),
        (3600, "1 h ago"),
        (7300, "2 h ago"),
    ],
)
def test_the_age_of_a_holding_is_said_in_minutes_and_hours(seconds: int, said: str) -> None:
    clock = Clock()
    holder = BranchHolder(clock)
    holder.take(SITE, "b", step="Code")
    clock.now += seconds
    with pytest.raises(BranchBusyError, match=f"started {said}: "):
        holder.take(SITE, "b", step="Code")


def test_a_branch_is_free_again_after_it_is_given_back_and_giving_it_back_twice_is_harmless() -> (
    None
):
    holder = BranchHolder()
    first = holder.take(SITE, "export-csv", step="Code")
    holder.release(first)
    holder.release(first)
    assert holder.holdings() == ()
    second = holder.take(SITE, "export-csv", step="Fix")
    holder.release(first)  # a late release of the old holding does not free the new one
    assert holder.holdings() == (second,)
    with pytest.raises(BranchBusyError):
        holder.take(SITE, "export-csv", step="Third")


def test_another_branch_or_another_repository_is_held_at_the_same_time() -> None:
    holder = BranchHolder()
    holder.take(SITE, "export-csv", step="A")
    holder.take(SITE, "work/41", step="B")
    holder.take("https://github.com/acme/other", "export-csv", step="C")
    assert len(holder.holdings()) == 3


@pytest.mark.parametrize(
    "same",
    [
        "https://github.com/acme/site.git",
        "https://github.com/acme/site/",
        "https://GitHub.com/acme/site",
        "https://github.com/acme/site.git/",
        " https://github.com/acme/site ",
    ],
)
def test_one_repository_written_in_another_way_is_the_same_repository(same: str) -> None:
    holder = BranchHolder()
    holder.take(SITE, "export-csv", step="A")
    with pytest.raises(BranchBusyError, match="is being worked on by the step A"):
        holder.take(same, "export-csv", step="B")


def test_the_path_of_a_repository_keeps_its_case_and_the_branch_too() -> None:
    """Over-refusing is the wrong side to be careless on and under-refusing costs nothing (the push is the backstop), so only the host is
    folded: two names that differ in case are two repositories or branches here."""
    holder = BranchHolder()
    holder.take(SITE, "export-csv", step="A")
    holder.take("https://github.com/Acme/Site", "export-csv", step="B")
    holder.take(SITE, "Export-CSV", step="C")
    assert len(holder.holdings()) == 3


def test_the_one_holder_of_the_process_is_the_module_s() -> None:
    assert isinstance(branch_holder.HOLDER, BranchHolder) and branch_holder.HOLDER is HOLDER


# ── the engine ───────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _nothing_is_left_held() -> Iterator[None]:
    """Every test ends with no branch held: a run that ended in any way gave its branch back."""
    assert HOLDER.holdings() == ()
    yield
    leftover = HOLDER.holdings()
    for holding in leftover:
        HOLDER.release(holding)
    assert leftover == ()


class Blocking(StandIn):
    """A runtime whose job does not end until the test lets it."""

    def __init__(self, *outcomes: JobOutcome, raises: BaseException | None = None) -> None:
        super().__init__(*outcomes)
        self.started = asyncio.Event()
        self.go = asyncio.Event()
        self.raises = raises

    async def run(self, job: Job) -> JobOutcome:
        self.jobs.append(job)
        self.started.set()
        await self.go.wait()
        if self.raises is not None:
            raise self.raises
        return self.outcomes.pop(0)


def _named(branch: str | None = "export-csv", **settings: Any) -> dict[str, Any]:
    return _node({**PUSHING, "branch": branch, **settings})


HELD = (
    "The branch export-csv is being worked on by the step Code, started less than a minute ago: a branch has one run that pushes to it at a time. "
    "Start this step again when that run has ended"
)


async def test_a_second_step_on_the_branch_of_a_running_one_is_refused_before_any_job_and_is_not_queued() -> (
    None
):
    first = Blocking(_ok(TRANSCRIPT))
    running = asyncio.create_task(_agent(_named(), _limits(first), VIEW))
    await first.started.wait()
    assert [h.branch for h in HOLDER.holdings()] == ["export-csv"]
    second = StandIn()
    refused = await _agent(_named(), _limits(second), VIEW)
    assert (refused.outcome, refused.error_kind, refused.reason) == ("fail", "refused", HELD)
    assert second.jobs == []  # nothing was started for it, and it did not wait for the first
    assert not running.done()  # the first runs on
    again = await _agent(_named(), _limits(second), VIEW)  # the refusal did not free the branch
    assert again.reason == HELD
    first.go.set()
    done = await running
    assert done.outcome == "pass", done.reason
    assert HOLDER.holdings() == ()


async def test_the_branch_is_free_after_a_run_that_passed_and_one_that_failed() -> None:
    third = StandIn(_ok(TRANSCRIPT))
    failing = StandIn(
        JobOutcome(
            exit_code=1, stdout=StreamOutput(), stderr=StreamOutput(head="boom", tail="boom")
        )
    )
    result = await _agent(_named(), _limits(failing), VIEW)
    assert result.outcome == "fail" and result.error_kind != "refused"
    assert HOLDER.holdings() == ()
    result = await _agent(_named(), _limits(third), VIEW)
    assert result.outcome == "pass", result.reason
    assert HOLDER.holdings() == ()


async def test_the_branch_is_given_back_when_the_run_is_cancelled() -> None:
    runtime = Blocking()
    running = asyncio.create_task(_agent(_named(), _limits(runtime), VIEW))
    await runtime.started.wait()
    assert len(HOLDER.holdings()) == 1
    running.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await running
    assert running.cancelled() and HOLDER.holdings() == ()
    result = await _agent(_named(), _limits(StandIn(_ok(TRANSCRIPT))), VIEW)
    assert result.outcome == "pass", result.reason


async def test_the_branch_is_given_back_when_the_runtime_raises() -> None:
    own = BranchHolder()
    runtime = Blocking(raises=RuntimeError("the runner is gone"))
    view = RunView(RunContext({"vars": {"ticket": "x"}, "card": {"repository": SITE}}), NodeIndex())
    running = asyncio.create_task(
        external_runner.run_external_node(
            _named(),
            view,
            {"ANTHROPIC_KEY": KEY, "GITHUB_TOKEN": TOKEN},
            runtime=runtime,
            operator=OPEN,
            local=False,
            holder=own,
        )
    )
    await runtime.started.wait()
    assert len(own.holdings()) == 1
    runtime.go.set()
    with pytest.raises(RuntimeError, match="the runner is gone"):
        await running
    assert own.holdings() == ()
    # the executor turns the same exception into a failed step, and the branch of the process is free as well
    again = Blocking(raises=RuntimeError("the runner is gone"))
    task = asyncio.create_task(_agent(_named(), _limits(again), VIEW))
    await again.started.wait()
    again.go.set()
    assert (await task).outcome == "fail" and HOLDER.holdings() == ()


async def test_a_run_that_does_not_push_or_names_no_branch_takes_nothing_and_is_never_refused() -> (
    None
):
    first = Blocking(_ok(TRANSCRIPT))
    running = asyncio.create_task(_agent(_named(), _limits(first), VIEW))
    await first.started.wait()
    # a read of the same branch (Push off) and a run with a name of its own: no holding, no refusal
    for node in (_named(push=False), _named(None)):
        runtime = StandIn(_ok(TRANSCRIPT))
        result = await _agent(node, _limits(runtime), VIEW)
        assert result.outcome == "pass", result.reason
        assert len(runtime.jobs) == 1
    assert len(HOLDER.holdings()) == 1  # only the first one holds
    first.go.set()
    await running


async def test_another_branch_or_another_repository_runs_beside_a_holding() -> None:
    first = Blocking(_ok(TRANSCRIPT))
    running = asyncio.create_task(_agent(_named(), _limits(first), VIEW))
    await first.started.wait()
    other_branch = StandIn(_ok(TRANSCRIPT))
    result = await _agent(_named("work/41"), _limits(other_branch), VIEW)
    assert result.outcome == "pass", result.reason
    other_repository = StandIn(_ok(TRANSCRIPT))
    result = await _agent(
        _named(), _limits(other_repository), _view({"repository": "https://github.com/acme/other"})
    )
    assert result.outcome == "pass", result.reason
    assert (
        json.loads(other_repository.jobs[0].context_json or "{}")["git"]["url"]
        == "https://github.com/acme/other"
    )
    first.go.set()
    await running


async def test_a_refusal_of_the_run_before_the_job_does_not_take_the_branch() -> None:
    """A name that is no branch name fails the node before anything is held, and so does a missing field of the card."""
    runtime = StandIn()
    result = await _agent(
        _node({**PUSHING, "branch": "${card.slug}"}), _limits(runtime), _view({"slug": "a b"})
    )
    assert result.outcome == "fail" and HOLDER.holdings() == ()


async def test_the_holder_the_run_is_given_is_the_one_it_uses() -> None:
    """A holder handed to the run is used instead of the process's own, so a test (or a later owner) can have its own."""
    own = BranchHolder()
    runtime = Blocking(_ok(TRANSCRIPT))
    view = RunView(RunContext({"vars": {"ticket": "x"}, "card": {"repository": SITE}}), NodeIndex())

    async def run() -> Any:
        return await external_runner.run_external_node(
            _named(),
            view,
            {"ANTHROPIC_KEY": KEY, "GITHUB_TOKEN": TOKEN},
            runtime=runtime,
            operator=OPEN,
            local=False,
            holder=own,
        )

    running = asyncio.create_task(run())
    await runtime.started.wait()
    assert len(own.holdings()) == 1 and HOLDER.holdings() == ()
    runtime.go.set()
    assert (await running).outcome == "pass"
    assert own.holdings() == ()
