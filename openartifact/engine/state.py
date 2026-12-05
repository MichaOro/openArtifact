"""The state of the run engine's life, as one small object that every part reads: whether the application is shutting down.

It is a fact of the process, not a copy of the database. The engine, the :class:`~openartifact.engine.waker.Waker` and the walk of a run read the
same object, so that nobody asks the waker for a flag of the application, and nothing depends on the order in which the lifecycle ends its parts.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class EngineState:
    """What the parts of the engine share about the life of the application."""

    #: The application is shutting down: no start is accepted, no wake-up begins what waits, and a job that is cancelled now is aborted by
    #: the shutdown (its run is interrupted and does not apply its end action). Set once, by ``Waker.close``, and never cleared.
    closing: bool = False
