"""The holder of a branch (ADR-183, 6.6; one owner for this state, in the manner of ADR-136): which run of this process pushes to which branch of which repository.

A run that **pushes** to a branch the user named takes the branch before its job starts and gives it back when it ends, in every way (it ended, it
failed, it was cancelled, it raised). A second run that wants the same repository and branch is **refused at once** with a plain reason; it does not
wait, so it holds neither a place of the engine nor a share of the quota meanwhile (decision 5 of the ADR). A run that only reads (Push off), and a
run with a branch of its own making, take nothing.

The memory is enough: the engine is one process for each data directory (ADR-094), a restart ends every run, and the runner removes the containers,
so nothing of the map has to outlive the process. What this does not see (a person pushing, another instance, a lost map) meets the expected value of
the push in the job (``job_script.py``), which is the guarantee; this is the courtesy that tells the user why before the agent's tokens are spent.

A decision is one plain function with no ``await`` between the look at the map and the change of it (ADR-136, rule 3): the event loop runs one at a
time, so two runs never take one branch.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass


class BranchBusyError(Exception):
    """The branch is held by another run; ``str(error)`` is the reason, in plain words."""


@dataclass(frozen=True)
class Holding:
    """One branch that a run holds."""

    url: str
    branch: str
    #: The step (the name of the node) that holds it, and the execution; for the message and the listing.
    step: str
    execution_id: str
    #: When it was taken, by the clock of the holder.
    since: float

    @property
    def key(self) -> tuple[str, str]:
        return _key(self.url, self.branch)


def _key(url: str, branch: str) -> tuple[str, str]:
    """The repository and branch as one key: the host in lower case, no ``.git`` and no slash at the end. The path and the branch keep their
    case: refusing two spellings of one repository too often is the wrong side to err on, and the push is the guarantee."""
    scheme, _, rest = url.strip().partition("://")
    host, _, path = rest.partition("/")
    path = path.rstrip("/").removesuffix(".git").rstrip("/")
    return f"{scheme}://{host.lower()}/{path}", branch


def age_text(seconds: float) -> str:
    """How long ago, in words: under a minute, minutes, hours."""
    if seconds < 60:
        return "less than a minute ago"
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    return f"{int(seconds // 3600)} h ago"


def busy_message(branch: str, step: str, seconds: float) -> str:
    return (
        f"The branch {branch} is being worked on by the step {step}, started {age_text(seconds)}: "
        "a branch has one run that pushes to it at a time. Start this step again when that run has ended"
    )


class BranchHolder:
    """The map from (repository address, branch) to the run that holds it."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._held: dict[tuple[str, str], Holding] = {}

    def take(self, url: str, branch: str, *, step: str, execution_id: str = "") -> Holding:
        """Hold the branch for a run; :class:`BranchBusyError` (the reason is its text) when another run holds it. Nothing is changed by a refusal."""
        key = _key(url, branch)
        now = self._clock()
        held = self._held.get(key)
        if held is not None:
            raise BranchBusyError(busy_message(branch, held.step, now - held.since))
        holding = Holding(url, branch, step, execution_id, now)
        self._held[key] = holding
        return holding

    def release(self, holding: Holding) -> None:
        """Give the branch back. Harmless when it was given back already, and a late release of an old holding never frees a newer one."""
        if self._held.get(holding.key) is holding:
            del self._held[holding.key]

    def holdings(self) -> tuple[Holding, ...]:
        """What is held now, oldest first (for a test, and for a later view of what is running)."""
        return tuple(sorted(self._held.values(), key=lambda h: h.since))


#: The one holder of this process (ADR-094: one process for each data directory).
HOLDER = BranchHolder()
