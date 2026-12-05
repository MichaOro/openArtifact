"""The steps of start and stop: the slot ``lifecycle.steps`` (ADR-131, addendum 6).

The core declares one additive slot, :data:`LIFECYCLE_SLOT`. A contribution is a :class:`Step`: a name, an async ``start(app)`` and
an optional async ``stop(app)``. :func:`run` is the lifespan of the application between the lock of the data directory (the
host's) and the service: it starts the steps in the order of the slot, then yields while the service runs, then stops them in the
reverse order. The order is not cosmetic: a step may rely on every step before it (the database before the recovery, the recovery
before the background tasks), so a distribution that needs to run between two steps takes a number between theirs.

**A failing step of the host is not cleaned up after.** This is what the application always did, and it is kept for the steps and
tasks of the distribution that is given as ``host`` (and for every distribution when none is given): when a ``start`` raises, the
error is logged with the name of the step and its distribution and then passes on; the steps before it are not stopped and the later
ones never start. A ``stop`` that raises is logged and passes on likewise.

**A failing step or task of a foreign distribution is contained** (ADR-131, addendum 15). The lifespan runs after the application
is built, so a whole-distribution refusal (the rebuild of the other slots) is not possible any more without a restart. The defensive
minimum is: the failure is logged, that distribution's steps that already started are stopped in reverse order, its tasks are
cancelled, its later steps and tasks never start, the other distributions are not affected, and :func:`run` hands the failures
(``{distribution: sentence}``) to the host, which records a startup finding for each. A contribution that is no :class:`Step` or no
:class:`BackgroundTask` is found earlier, when the application is built (:func:`check`), and refuses its distribution as a whole.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Coroutine
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from openartifact_core.contract import FailClosedError

if TYPE_CHECKING:
    from fastapi import FastAPI

    from openartifact_core.registry import Registry

logger = logging.getLogger(__name__)


class LifecycleError(FailClosedError):
    """A contribution of the lifecycle slots that is no :class:`Step` or no :class:`BackgroundTask`."""


LIFECYCLE_SLOT = "lifecycle.steps"
TASKS_SLOT = "lifecycle.tasks"
#: The slots of this module with the sentence that describes each (the registry declares them).
SLOTS = {
    LIFECYCLE_SLOT: "the steps of start and stop: started in this order, stopped in the reverse order, a failing step is not cleaned up after",
    TASKS_SLOT: "the background tasks (loops beside the service): created in this order by the step that starts them, cancelled in this order and awaited by the step that stops them",
}

Hook = Callable[["FastAPI"], Awaitable[None]]


@dataclass(frozen=True)
class Step:
    """One step of the lifecycle: ``start(app)`` runs when the application starts, ``stop(app)`` when it stops (if given)."""

    name: str
    start: Hook
    stop: Hook | None = None


@dataclass(frozen=True)
class BackgroundTask:
    """A loop that runs beside the service: ``run(app)`` returns the coroutine (called when the tasks start, so a test can replace what
    it calls), ``enabled(app)`` (optional) says whether it runs at all."""

    name: str
    run: Callable[[FastAPI], Coroutine[Any, Any, None]]
    enabled: Callable[[FastAPI], bool] | None = None


def tasks_of(registry: Registry) -> list[tuple[str, BackgroundTask]]:
    """``(distribution, task)`` for every contribution of the slot in its order. A value that is no :class:`BackgroundTask` is refused (logged)."""
    found: list[tuple[str, BackgroundTask]] = []
    for contribution in registry.contributions(TASKS_SLOT):
        if not isinstance(contribution.value, BackgroundTask):
            logger.error(
                "background task %s/%s refused: it is no BackgroundTask",
                contribution.distribution,
                contribution.key,
            )
            continue
        found.append((contribution.distribution, contribution.value))
    return found


_RUNNING = "background_tasks"
_OWNERS = "background_task_owners"
_FAILED = "lifecycle_failed"
_HOST = "lifecycle_host"


def _kind(error: BaseException) -> str:
    return type(error).__name__


def _contained(app: FastAPI, distribution: str) -> bool:
    """Whether a failure of ``distribution`` is contained (it is a foreign one while :func:`run` has a host) or passes on."""
    host = getattr(app.state, _HOST, None)
    return host is not None and distribution != host


async def start_background(app: FastAPI) -> None:
    """Create the tasks of the slot (``app.state.core``) in its order; the ones that are not enabled are skipped, and so are the ones of
    a distribution whose step failed. A step of a distribution: it takes the place in the order of the steps where the tasks begin.

    A task whose ``enabled`` or ``run`` fails: the host's passes the error on, a foreign one is contained: its distribution is
    recorded as failed, the tasks it already started are cancelled (:func:`run` stops its steps)."""
    running: list[asyncio.Task[None]] = []
    owners: list[tuple[str, asyncio.Task[None]]] = []
    setattr(app.state, _RUNNING, running)
    setattr(app.state, _OWNERS, owners)
    failed: dict[str, str] = getattr(app.state, _FAILED, {})
    for distribution, task in tasks_of(app.state.core):
        if distribution in failed:
            continue
        try:
            if task.enabled is not None and not task.enabled(app):
                logger.debug(
                    "lifecycle: background task %s/%s is not enabled", distribution, task.name
                )
                continue
            logger.debug("lifecycle: starting background task %s/%s", distribution, task.name)
            created = asyncio.create_task(task.run(app))
        except Exception as error:
            if not _contained(app, distribution):
                raise
            logger.error(
                "background task %s/%s failed to start (%s: %s): the distribution is stopped, its other steps and tasks do not run",
                distribution,
                task.name,
                _kind(error),
                error,
            )
            failed[distribution] = (
                f"its background task {task.name!r} failed to start ({_kind(error)})"
            )
            await cancel_background_of(app, distribution)
            continue
        running.append(created)
        owners.append((distribution, created))


async def cancel_background_of(app: FastAPI, distribution: str) -> None:
    """Cancel the tasks of one distribution and wait for them."""
    mine = [t for d, t in getattr(app.state, _OWNERS, []) if d == distribution]
    for task in mine:
        task.cancel()
    await asyncio.gather(*mine, return_exceptions=True)


async def stop_background(app: FastAPI) -> None:
    """Cancel every task, in the order they were created, then wait for all of them (a loop that is still in a database call when the
    engine is disposed leaves its connection open). What a task raises on its way out is not raised here."""
    running: list[asyncio.Task[None]] = getattr(app.state, _RUNNING)
    for task in running:
        task.cancel()
    await asyncio.gather(*running, return_exceptions=True)


#: The ready-made step of the background tasks: a distribution contributes it to :data:`LIFECYCLE_SLOT` at the position where they begin
#: (after the steps they rely on) and they are cancelled when this step stops, i.e. after the steps that came later have stopped.
BACKGROUND_STEP = Step("background", start_background, stop_background)


def steps_of(registry: Registry) -> list[tuple[str, Step]]:
    """``(distribution, step)`` for every contribution of the slot in its order. A value that is no :class:`Step` is refused (logged)."""
    found: list[tuple[str, Step]] = []
    for contribution in registry.contributions(LIFECYCLE_SLOT):
        if not isinstance(contribution.value, Step):
            logger.error(
                "lifecycle step %s/%s refused: it is no Step",
                contribution.distribution,
                contribution.key,
            )
            continue
        found.append((contribution.distribution, contribution.value))
    return found


def check(registry: Registry) -> None:
    """Raise a :class:`LifecycleError` for the first contribution of the two slots that is no :class:`Step` or no :class:`BackgroundTask`
    (fail closed: the host refuses its distribution as a whole, or does not start when it is its own). Called when the application is built."""
    for slot, kind, name in (
        (LIFECYCLE_SLOT, Step, "Step"),
        (TASKS_SLOT, BackgroundTask, "BackgroundTask"),
    ):
        if not registry.has_slot(slot):
            continue
        for contribution in registry.contributions(slot):
            if not isinstance(contribution.value, kind):
                raise LifecycleError(
                    contribution.distribution,
                    f"{slot} {contribution.distribution}/{contribution.key} is no {name}: {contribution.value!r}",
                    summary=f"{slot} contribution {contribution.key!r} is no {name}",
                )


async def _stop_all_of(app: FastAPI, started: list[tuple[str, Step]], distribution: str) -> None:
    """Stop the started steps of one distribution in reverse order (a stop that fails is logged, the others still stop), and its tasks."""
    await cancel_background_of(app, distribution)
    for owner, step in reversed(list(started)):
        if owner != distribution:
            continue
        started.remove((owner, step))
        if step.stop is None:
            continue
        try:
            await step.stop(app)
        except Exception as error:
            logger.error(
                "lifecycle step %s/%s failed to stop (%s: %s)",
                owner,
                step.name,
                _kind(error),
                error,
            )


@asynccontextmanager
async def run(
    app: FastAPI, registry: Registry, *, host: str | None = None
) -> AsyncGenerator[dict[str, str], None]:
    """Start the steps in order, yield while the service runs, then stop the steps in the reverse order.

    With a ``host`` (the name of the distribution that owns the application) a step or task of another distribution that fails to
    start is contained (see the module); without one every failure passes on. What is yielded is the dict of the contained failures,
    ``{distribution: sentence}`` (the kind of the error, never its text), for the host to record."""
    steps = steps_of(registry)
    failures: dict[str, str] = {}
    setattr(app.state, _FAILED, failures)
    setattr(app.state, _HOST, host)
    started: list[tuple[str, Step]] = []
    unwound: set[str] = set()

    async def unwind_new() -> None:
        for distribution in [d for d in failures if d not in unwound]:
            unwound.add(distribution)
            await _stop_all_of(app, started, distribution)

    for distribution, step in steps:
        if distribution in failures:
            logger.debug(
                "lifecycle: %s/%s not started: the distribution failed", distribution, step.name
            )
            continue
        logger.debug("lifecycle: starting %s/%s", distribution, step.name)
        try:
            await step.start(app)
        except Exception as error:
            if host is None or distribution == host:
                logger.error(
                    "lifecycle step %s/%s failed to start (%s: %s); the steps before it are not stopped, the later ones do not start",
                    distribution,
                    step.name,
                    _kind(error),
                    error,
                )
                raise
            logger.error(
                "lifecycle step %s/%s failed to start (%s: %s); the distribution is stopped, its other steps and tasks do not run, the others go on",
                distribution,
                step.name,
                _kind(error),
                error,
            )
            failures[distribution] = f"its step {step.name!r} failed to start ({_kind(error)})"
        else:
            started.append((distribution, step))
        await unwind_new()
    yield failures
    for distribution, step in reversed(started):
        if step.stop is None:
            continue
        logger.debug("lifecycle: stopping %s/%s", distribution, step.name)
        try:
            await step.stop(app)
        except Exception as error:
            logger.error(
                "lifecycle step %s/%s failed to stop (%s: %s); the steps before it are not stopped",
                distribution,
                step.name,
                _kind(error),
                error,
            )
            raise
