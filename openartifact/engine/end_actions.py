"""What a run asked to be done to its own card when it ends (ADR-111): archive it or delete it. No database and no engine.

An entry is made while the run works, by task id: ``(execution id, "archive" | "delete", who asked)``. It lives in the process only: a restart
interrupts the run, and the card stays as it was. The engine does the action (``RunEngine.on_run_end``); this owner only keeps and hands out the entries.

The rule that holds for every end of a run: whoever takes the job of a run owes its end action, and every end of the run clears its entry. The
job applies it when it ends by itself, a stop applies it when it took the job (``RunSlots.took_job``), and the wake-up that ends a waiting run
as lost applies it. Taking an entry removes it, so an action is applied once, and only by the run it was asked for. A run that the shutdown
aborts applies nothing: its entry is forgotten (:meth:`forget`).

Everything here is synchronous: it takes part in decisions of the engine that must have no ``await`` between a check and what follows it.
"""

from __future__ import annotations

from typing import Any


class EndActions:
    """The entries of the end actions, by task id, and the only place that holds them."""

    def __init__(self) -> None:
        #: What each card's run asked for: ``(execution id, action, who asked)``.
        self._entries: dict[str, tuple[str, str, Any]] = {}

    def defer(self, task_id: str, execution_id: str, action: str, actor: Any = None) -> None:
        """Remember that the run ``execution_id`` asked (as ``actor``) to archive or delete its own card when it ends. A delete of the same run
        wins over an archive; an entry of another run is replaced."""
        found = self._entries.get(task_id)
        if found is not None and found[0] == execution_id and found[1] == "delete":
            return
        self._entries[task_id] = (execution_id, action, actor)

    def deferred(self, task_id: str) -> str | None:
        """``"archive"`` or ``"delete"`` when the run that works on the card asked for it at its end, else ``None``."""
        found = self._entries.get(task_id)
        return found[1] if found else None

    def take(self, task_id: str, execution_id: str) -> tuple[str, Any] | None:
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
