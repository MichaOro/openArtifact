"""The background tasks of distribution 0: loops that run beside the service, as contributions to the core's slot ``lifecycle.tasks``.

ADR-131, addendum 10. They were the body of the ``tasks`` step of :mod:`openartifact.lifecycle`; the step now starts whatever the slot
holds. The slot is read in its order for both the creation and the cancellation, so the order below is the order they are cancelled in
(the storage loop, the queue watch, the sweeper); the numbers leave room between them.

====== ================= =================================================================================== =======================
order  task              what it does                                                                        enabled
====== ================= =================================================================================== =======================
100    ``storage``       runs a data storage pass when the user's interval has passed
200    ``queue_watch``   begins what waited through the restart, looks at the queue again every 30 seconds   (ADR-129)
300    ``sweeper``       applies the card rules every ``card_sweep_interval_seconds``                        only with an interval > 0
====== ================= =================================================================================== =======================
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Coroutine
from typing import Any

from fastapi import FastAPI

from openartifact.config import Settings
from openartifact_core import TASKS_SLOT, BackgroundTask, DistributionContext

logger = logging.getLogger(__name__)


def storage(app: FastAPI) -> Coroutine[Any, Any, None]:
    """The coroutine itself, not a wrapper around it: the task is the loop of the storage."""
    return app.state.storage.loop()  # type: ignore[no-any-return]


def queue_watch(app: FastAPI) -> Coroutine[Any, Any, None]:
    # the queue of executions (ADR-129): what waited through the restart begins, and every 30 seconds it is looked at again
    return app.state.engine.watch_queue()  # type: ignore[no-any-return]


async def sweeper(app: FastAPI) -> None:
    settings: Settings = app.state.settings
    while True:
        await asyncio.sleep(settings.card_sweep_interval_seconds)
        try:
            await app.state.artifacts.sweep()
        except Exception:  # a failed pass must not end the loop
            logger.exception("The card rules could not be applied")


def sweeping(app: FastAPI) -> bool:
    return bool(app.state.settings.card_sweep_interval_seconds > 0)


TASKS = [
    ("storage", BackgroundTask("storage", storage)),
    ("queue_watch", BackgroundTask("queue_watch", queue_watch)),
    ("sweeper", BackgroundTask("sweeper", sweeper, sweeping)),
]


def contribute_background(ctx: DistributionContext) -> None:
    """Contribute the tasks, 100 apart."""
    for position, (key, task) in enumerate(TASKS, start=1):
        ctx.contribute(TASKS_SLOT, key, task, order=position * 100)
