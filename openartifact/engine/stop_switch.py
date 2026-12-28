"""The emergency stop (ADR-076): one global switch that blocks every execution.

While it is on, no execution starts from any source (browser, API, MCP, anything automatic) and every execution that
runs is aborted at the moment it is switched on. Cards, pipelines, actions, guards and the history keep working; only
the execution is blocked. The state is one row of ``app_settings`` (``execution.stop``), so it survives a restart: a new
system has no row, which means off.

Whether the switch is *offered* (the button, the API and the MCP tools) is a personal setting (``show_stop_switch``);
that is the service's business (``tasks/service.py``), this module only stores and reads the state.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Never, NoReturn, Self, overload

from pydantic import BaseModel, SerializerFunctionWrapHandler, model_serializer
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.models.settings import AppSetting

KEY = "execution.stop"
#: The machine word of a refused start (``code`` of the 409 answer).
CODE = "stopped"
MESSAGE = (
    "The emergency stop is on: pipeline processing is stopped. Switch it off to start executions."
)
#: The note of an execution that the switch aborted (shown in the list and the history).
NOTE = "EMERGENCY STOP"


class StopState(BaseModel):
    """What the switch says now."""

    #: Whether the emergency stop is on.
    active: bool
    #: Since when (UTC) while it is on, else ``None``.
    since: datetime | None = None
    #: Whether the feature is switched on in the personal settings (``show_stop_switch``): the button, the API and the MCP set it only then.
    available: bool = False
    #: How many executions run right now (what switching the emergency stop on would abort).
    running: int = 0
    #: How many executions this change aborted (only in the answer of a change to on).
    aborted: int = 0
    #: The cards whose run the change could not stop (their stop failed; the others were stopped). Only in the answer of a change to on, and
    #: left out of the answer when it is empty.
    not_stopped: list[str] = []

    def mark(self) -> str:
        """A short text that changes whenever what a page shows of the switch changes (on or off, since when, offered or not): the page
        carries it from its first HTML to the event stream, which then tells it the state if it has changed meanwhile."""
        since = self.since.isoformat() if self.since else ""
        return f"{int(self.active)}.{int(self.available)}.{since}"

    # No return annotation on purpose: pydantic takes the serialization schema of the document from the annotation, and ``dict[str, Any]``
    # (or ``Any``) would describe the answer as an object without fields. Without one, the schema is the model's own.
    @model_serializer(mode="wrap")
    def _leave_out_an_empty_list(  # type: ignore[no-untyped-def]
        self, handler: SerializerFunctionWrapHandler
    ):
        data: dict[str, Any] = handler(self)
        if not data.get("not_stopped"):
            data.pop("not_stopped", None)
        return data


async def load(session: AsyncSession) -> tuple[bool, datetime | None]:
    """Whether the emergency stop is on and since when; no row, or a row that does not read, is off."""
    row = await session.get(AppSetting, KEY)
    if row is None:
        return False, None
    try:
        data = json.loads(row.value)
        active = data["active"] is True
        since = datetime.fromisoformat(data["since"]) if active and data.get("since") else None
    except (ValueError, KeyError, TypeError):
        return False, None
    return active, since


async def store(session: AsyncSession, active: bool, now: datetime) -> None:
    """Write the state (the caller commits)."""
    value = json.dumps({"active": active, "since": now.isoformat() if active else None})
    row = await session.get(AppSetting, KEY)
    if row is None:
        session.add(AppSetting(key=KEY, value=value))
    else:
        row.value = value


class _ReadOnlyFlag:
    """A flag that others read as an attribute and that only the methods of its holder change: assigning it from outside raises
    ``AttributeError``. The value lives in the holder under the same name with a leading underscore."""

    def __set_name__(self, owner: type, name: str) -> None:
        self._slot = f"_{name}"

    @overload
    def __get__(self, obj: None, owner: type) -> Self: ...

    @overload
    def __get__(self, obj: object, owner: type) -> bool: ...

    def __get__(self, obj: object | None, owner: type) -> Self | bool:
        if obj is None:
            return self
        return bool(getattr(obj, self._slot))

    def __set__(self, obj: object, value: Never) -> NoReturn:
        raise AttributeError(
            f"{self._slot[1:]} is read-only: it is changed through the methods of the gate"
        )


class StopGate:
    """The emergency stop as this process last saw it, and the only place that holds it.

    It mirrors the row ``execution.stop``: :meth:`refresh` reads the row and remembers it, :meth:`remember` takes a value
    that was just committed. A value that was read does not overwrite a value that was remembered after the read began:
    the read may be older than that commit. Reading :attr:`active` and :meth:`remember` are synchronous, so a check of the
    memory and what follows it have no await between them. :meth:`blocks` is the last word before a start is committed: the memory,
    and only while it says off, the row in the caller's transaction (that read is not remembered). The gate opens no
    session; the caller hands it one.
    """

    #: Whether the emergency stop is on, as this process last saw it (read-only: :meth:`remember` and :meth:`refresh` change it).
    active: _ReadOnlyFlag = _ReadOnlyFlag()

    def __init__(self) -> None:
        self._active = False
        #: How many values :meth:`remember` has taken: a read that began before the last of them is older than it.
        self._remembered = 0

    def remember(self, active: bool) -> None:
        """Take the state that was just written to the database."""
        self._active = active
        self._remembered += 1

    async def refresh(self, session: AsyncSession) -> bool:
        """Read the state from the database and remember it, unless a value was remembered while it read; return the memory."""
        remembered = self._remembered
        active = (await load(session))[0]
        if self._remembered == remembered:
            self._active = active
        return self.active

    async def blocks(self, session: AsyncSession) -> bool:
        """Whether a start must be refused: the memory says on, or (only then read) the row in this session says on."""
        return self.active or (await load(session))[0]
