"""What a run asked to be done to its own card when it ends (ADR-111): archive it or delete it. No database and no engine.

An entry is made while the run works, by task id: ``(execution id, "archive" | "delete", who asked)``. It lives in the process only: a restart
interrupts the run, and the card stays as it was. The engine does the action (``RunEngine.on_run_end``); this owner only keeps and hands out the entries.

It also knows which executions are open: an execution is opened when a job begins (also the job that goes on with a run that waited for the quota)
and closed in the step that takes or forgets its entry. A run that waits for the quota stays open. The set is not stored either: after a restart it
is empty, and every job that begins opens its execution. :meth:`defer` answers whether the execution is open, so whoever asks for an end action
knows at once whether the run's end will take the entry or the run has ended and the action is to be applied now.

The rule that holds for every end of a run: whoever takes the job of a run owes its end action, and every end of the run clears its entry. The
job applies it when it ends by itself, a stop applies it when it took the job (``RunSlots.took_job``), and the wake-up that ends a waiting run
as lost applies it. Taking an entry removes it, so an action is applied once, and only by the run it was asked for. A run that the shutdown
aborts applies nothing: its entry is forgotten (:meth:`forget`).

Everything here is synchronous: it takes part in decisions of the engine that must have no ``await`` between a check and what follows it.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any


class EndAction(StrEnum):
    """What a run asks to be done to its own card when it ends. The values are the words of the wire and of the activity log."""

    ARCHIVE = "archive"
    DELETE = "delete"


class EndActions:
    """The entries of the end actions, by task id, and the only place that holds them."""

    def __init__(self) -> None:
        #: What each card's run asked for: ``(execution id, action, who asked)``.
        self._entries: dict[str, tuple[str, EndAction, Any]] = {}
        #: The executions whose run has not ended: a job has begun for them and nobody has closed them yet.
        self._open: set[str] = set()

    def open(self, execution_id: str) -> None:
        """The execution has a job (a job begins, or goes on after a wait for the quota). Opening an open execution changes nothing."""
        self._open.add(execution_id)

    def close(self, execution_id: str) -> bool:
        """The run of the execution has ended and its entry is taken or forgotten. Whether it was open."""
        found = execution_id in self._open
        self._open.discard(execution_id)
        return found

    def is_open(self, execution_id: str) -> bool:
        """Whether the run of the execution has not ended: its end takes the entry that is made for it."""
        return execution_id in self._open

    def defer(
        self, task_id: str, execution_id: str, action: EndAction | str, actor: Any = None
    ) -> bool:
        """Remember that the run ``execution_id`` asked (as ``actor``) to archive or delete its own card when it ends. A delete of the same run
        wins over an archive; an entry of another run is replaced.

        Whether the execution is open: ``True`` means the end of the run takes the entry. ``False`` means the run has ended (or never began in
        this process): nobody will take the entry, so the caller applies it at once, and taking it is what makes it happen once.

        A plain word is read as its member; a word that is no end action raises ``ValueError``."""
        action = EndAction(action)
        found = self._entries.get(task_id)
        if found is None or found[0] != execution_id or found[1] != EndAction.DELETE:
            self._entries[task_id] = (execution_id, action, actor)
        return execution_id in self._open

    def deferred(self, task_id: str) -> EndAction | None:
        """The end action the run that works on the card asked for, else ``None``."""
        found = self._entries.get(task_id)
        return found[1] if found else None

    def take(self, task_id: str, execution_id: str) -> tuple[EndAction, Any] | None:
        """Remove the entry of the card and return ``(action, who asked)``, but only if it belongs to the execution; otherwise nothing is
        removed and ``None`` is returned."""
        found = self._entries.get(task_id)
        if found is None or found[0] != execution_id:
            return None
        del self._entries[task_id]
        return found[1], found[2]

    def forget(self, task_id: str, execution_id: str) -> bool:
        """Remove the entry of the card without handing it out, but only if it belongs to the execution. Whether an entry was removed."""
        return self.take(task_id, execution_id) is not None
