"""Run limits: how many steps and how much time one execution may take (ADR-039).

The values are settings users change on *Settings > Personal > Execution* (rows of ``app_settings``); a value that was
never set has its default, which is what the engine did before: 1000 steps, no time limit. An execution reads
them once, when it starts, and keeps them in its snapshot (``snapshot["limits"]``): changing a limit affects the
executions that start afterwards, never a running one. A snapshot of before ADR-039 has no limits and gets the
defaults. ``workbench_max_*`` (card #241) are the limits of the files the Workbench nodes keep. ``list_max_items`` (card #237) is the most items of a list a list node takes in; ``loop_max_rounds`` (card #239) is the most rounds
a Repeat node runs, whatever its own setting says.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.models import AppSetting
from openartifact.schemas_common import UtcDateTime

MAX_STEPS_DEFAULT, MAX_STEPS_MIN, MAX_STEPS_MAX = 1000, 10, 100_000
TIME_LIMIT_DEFAULT, TIME_LIMIT_MIN, TIME_LIMIT_MAX = 0, 0, 7 * 24 * 60
#: The most items of a list the list nodes take in (Split List, Join List; card #237, ADR-120).
LIST_MAX_ITEMS_DEFAULT, LIST_MAX_ITEMS_MIN, LIST_MAX_ITEMS_MAX = 200, 1, 1000
#: The most rounds a Repeat runs (card #239, ADR-122): the smaller of this and the setting ``max_rounds`` of the node counts.
LOOP_MAX_ROUNDS_DEFAULT, LOOP_MAX_ROUNDS_MIN, LOOP_MAX_ROUNDS_MAX = 100, 1, 1000
#: The files of the Workbench (card #241, ADR-123): the most files one execution may keep, the most KiB of one file and the most KiB of all files of one
#: execution. The defaults are the owner's (50 files, 1 MiB each, 5 MiB together); larger values are the user's responsibility.
WORKBENCH_MAX_FILES_DEFAULT, WORKBENCH_MAX_FILES_MIN, WORKBENCH_MAX_FILES_MAX = 50, 1, 1000
WORKBENCH_MAX_FILE_KIB_DEFAULT, WORKBENCH_MAX_FILE_KIB_MIN, WORKBENCH_MAX_FILE_KIB_MAX = (
    1024,
    1,
    10240,
)
WORKBENCH_MAX_TOTAL_KIB_DEFAULT, WORKBENCH_MAX_TOTAL_KIB_MIN, WORKBENCH_MAX_TOTAL_KIB_MAX = (
    5120,
    1,
    102400,
)
_KEYS = {
    "max_steps": "run.max_steps",
    "time_limit_minutes": "run.time_limit_minutes",
    "list_max_items": "run.list_max_items",
    "loop_max_rounds": "run.loop_max_rounds",
    "workbench_max_files": "run.workbench_max_files",
    "workbench_max_file_kib": "run.workbench_max_file_kib",
    "workbench_max_total_kib": "run.workbench_max_total_kib",
}


@dataclass(frozen=True)
class WorkbenchLimits:
    """What the Workbench nodes of one execution may keep (the limits the execution froze, in bytes)."""

    max_files: int = WORKBENCH_MAX_FILES_DEFAULT
    max_file_bytes: int = WORKBENCH_MAX_FILE_KIB_DEFAULT * 1024
    max_total_bytes: int = WORKBENCH_MAX_TOTAL_KIB_DEFAULT * 1024


@dataclass(frozen=True)
class RunLimits:
    """The limits of one execution. ``time_limit_minutes`` 0: no time limit."""

    max_steps: int = MAX_STEPS_DEFAULT
    time_limit_minutes: int = TIME_LIMIT_DEFAULT
    #: How many items a list may have (card #237); an older snapshot has none and gets the default.
    list_max_items: int = LIST_MAX_ITEMS_DEFAULT
    #: How many rounds a Repeat may run (card #239); an older snapshot has none and gets the default.
    loop_max_rounds: int = LOOP_MAX_ROUNDS_DEFAULT
    #: The limits of the files of the Workbench (card #241); an older snapshot has none and gets the defaults.
    workbench_max_files: int = WORKBENCH_MAX_FILES_DEFAULT
    workbench_max_file_kib: int = WORKBENCH_MAX_FILE_KIB_DEFAULT
    workbench_max_total_kib: int = WORKBENCH_MAX_TOTAL_KIB_DEFAULT

    def workbench(self) -> WorkbenchLimits:
        return WorkbenchLimits(
            self.workbench_max_files,
            self.workbench_max_file_kib * 1024,
            self.workbench_max_total_kib * 1024,
        )

    def to_data(self) -> dict[str, int]:
        return asdict(self)

    @classmethod
    def of_snapshot(cls, snapshot: dict[str, Any]) -> RunLimits:
        """The limits an execution froze at its start; the defaults for an older snapshot."""
        data = snapshot.get("limits")
        if not isinstance(data, dict):
            return cls()
        return cls(
            int(data.get("max_steps", MAX_STEPS_DEFAULT)),
            int(data.get("time_limit_minutes", TIME_LIMIT_DEFAULT)),
            int(data.get("list_max_items", LIST_MAX_ITEMS_DEFAULT)),
            int(data.get("loop_max_rounds", LOOP_MAX_ROUNDS_DEFAULT)),
            int(data.get("workbench_max_files", WORKBENCH_MAX_FILES_DEFAULT)),
            int(data.get("workbench_max_file_kib", WORKBENCH_MAX_FILE_KIB_DEFAULT)),
            int(data.get("workbench_max_total_kib", WORKBENCH_MAX_TOTAL_KIB_DEFAULT)),
        )


class RunLimitsWrite(BaseModel):
    """New limits; a field that is left out keeps its value."""

    model_config = ConfigDict(extra="forbid")

    max_steps: int | None = Field(default=None, ge=MAX_STEPS_MIN, le=MAX_STEPS_MAX)
    time_limit_minutes: int | None = Field(default=None, ge=TIME_LIMIT_MIN, le=TIME_LIMIT_MAX)
    list_max_items: int | None = Field(default=None, ge=LIST_MAX_ITEMS_MIN, le=LIST_MAX_ITEMS_MAX)
    loop_max_rounds: int | None = Field(
        default=None, ge=LOOP_MAX_ROUNDS_MIN, le=LOOP_MAX_ROUNDS_MAX
    )
    workbench_max_files: int | None = Field(
        default=None, ge=WORKBENCH_MAX_FILES_MIN, le=WORKBENCH_MAX_FILES_MAX
    )
    workbench_max_file_kib: int | None = Field(
        default=None, ge=WORKBENCH_MAX_FILE_KIB_MIN, le=WORKBENCH_MAX_FILE_KIB_MAX
    )
    workbench_max_total_kib: int | None = Field(
        default=None, ge=WORKBENCH_MAX_TOTAL_KIB_MIN, le=WORKBENCH_MAX_TOTAL_KIB_MAX
    )


class RunLimitsRead(BaseModel):
    """The limits in effect for executions that start now, their bounds, and the limit of parallel runs,
    which is a setting of the operator (``OPENARTIFACT_MAX_CONCURRENT_RUNS``) and read-only here."""

    max_steps: int
    time_limit_minutes: int
    list_max_items: int
    loop_max_rounds: int
    workbench_max_files: int
    workbench_max_file_kib: int
    workbench_max_total_kib: int
    max_steps_bounds: tuple[int, int] = (MAX_STEPS_MIN, MAX_STEPS_MAX)
    time_limit_bounds: tuple[int, int] = (TIME_LIMIT_MIN, TIME_LIMIT_MAX)
    list_max_items_bounds: tuple[int, int] = (LIST_MAX_ITEMS_MIN, LIST_MAX_ITEMS_MAX)
    loop_max_rounds_bounds: tuple[int, int] = (LOOP_MAX_ROUNDS_MIN, LOOP_MAX_ROUNDS_MAX)
    workbench_max_files_bounds: tuple[int, int] = (WORKBENCH_MAX_FILES_MIN, WORKBENCH_MAX_FILES_MAX)
    workbench_max_file_kib_bounds: tuple[int, int] = (
        WORKBENCH_MAX_FILE_KIB_MIN,
        WORKBENCH_MAX_FILE_KIB_MAX,
    )
    workbench_max_total_kib_bounds: tuple[int, int] = (
        WORKBENCH_MAX_TOTAL_KIB_MIN,
        WORKBENCH_MAX_TOTAL_KIB_MAX,
    )
    max_concurrent_runs: int
    updated_at: UtcDateTime | None


async def load_limits(session: AsyncSession) -> tuple[RunLimits, Any]:
    """The limits in effect and when they were last changed (``None``: never)."""
    rows = {
        r.key: r
        for r in await session.scalars(select(AppSetting).where(AppSetting.key.in_(_KEYS.values())))
    }
    values: dict[str, int] = {}
    for field, key in _KEYS.items():
        if key in rows:
            values[field] = int(json.loads(rows[key].value))
    changed = max((r.updated_at for r in rows.values()), default=None)
    return RunLimits(**values), changed


async def save_limits(session: AsyncSession, data: RunLimitsWrite) -> None:
    """Store the fields that were sent (the caller commits)."""
    for field in data.model_fields_set:
        value = getattr(data, field)
        if value is None:
            continue
        key = _KEYS[field]
        row = await session.get(AppSetting, key)
        if row is None:
            session.add(AppSetting(key=key, value=json.dumps(value)))
        else:
            row.value = json.dumps(value)
