"""Run limits: how many steps and how much time one execution may take (ADR-039), and the sizes a user sets (ADR-178).

The values are settings users change on *Settings > Personal > Execution* (rows of ``app_settings``); a value that was
never set has its default, which is what the engine did before: 1000 steps, no time limit. An execution reads
them once, when it starts, and keeps them in its snapshot (``snapshot["limits"]``): changing a limit affects the
executions that start afterwards, never a running one. A snapshot of before ADR-039 has no limits and gets the
defaults. ``workbench_max_*`` (card #241) are the limits of the files the Workbench nodes keep. ``list_max_items`` (card #237) is the most items of a list a list node takes in; ``loop_max_rounds`` (card #239) is the most rounds
a Repeat node runs, whatever its own setting says.

**The sizes (ADR-178, card #632).** ``content_max_chars`` (the length of a content text, at least the standard 100,000), ``value_max_kib``
(the size of a value a run keeps whole) and ``context_default_kib`` (the default size of a Build Context package) are stored, served and frozen
like the limits above. This module is the one place that reads them: :func:`current` and the functions after it give the sizes in effect
where the code runs:

- in an execution, the values it froze at its start (the engine enters them in the task of the run, :func:`enter`, and around a guard's
  action, :func:`frozen`);
- in a request (the API, the pages, the MCP server), the values stored now (the middleware :class:`InEffect` enters the application's
  :class:`LimitsSource`, which a change of the settings refreshes);
- in a task of the application's background, the same source (the start of the application enters it in the lifespan, whose tasks inherit it);
- with nothing entered (a script, a helper in a test), the defaults: today's values, never a smaller one.

A ContextVar carries the choice, never a variable of the module: several applications in one process (the tests) each have their own source.
:func:`check` holds the rules between the sizes and the instance's limits (the environment, the code runner); the API refuses what breaks
one and shows the notes.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Collection, Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import asdict, dataclass, replace
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationInfo
from pydantic_core import PydanticCustomError
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.models import AppSetting
from openartifact.runtime import protocol
from openartifact.schemas_common import BODY_MAX_LENGTH, UtcDateTime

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
#: The length of a content text in characters (ADR-178): the standard (``BODY_MAX_LENGTH``) is the least, it can only be raised. The most is
#: the largest length a carried result holds twice (``resume.ENTRY_MAX_CHARS``); a stored step output holds it whole at every size (it follows the
#: size of a value, :attr:`RunLimits.stored_step_chars`; it was 256 Ki characters until card #632 WP5).
CONTENT_MAX_CHARS_DEFAULT, CONTENT_MAX_CHARS_MIN, CONTENT_MAX_CHARS_MAX = (
    BODY_MAX_LENGTH,
    BODY_MAX_LENGTH,
    250_000,
)
#: The size of a value a run keeps whole, in KiB (ADR-178): today's ``context.WHOLE_VALUE_LIMIT_BYTES`` (960 KiB) is the least, 2 MiB the most
#: (a run keeps up to four times a whole output in memory).
VALUE_MAX_KIB_DEFAULT, VALUE_MAX_KIB_MIN, VALUE_MAX_KIB_MAX = 960, 960, 2048
#: The default size of a Build Context package, in KiB (ADR-178): 1 KiB (the node's own least) up to the size of a whole value.
CONTEXT_DEFAULT_KIB_DEFAULT, CONTEXT_DEFAULT_KIB_MIN = 960, 1
#: The three sizes (ADR-178), as the fields of :class:`RunLimits` are called.
SIZE_FIELDS = ("content_max_chars", "value_max_kib", "context_default_kib")
#: What wraps a value (the other keys of the data) and the context a run keeps (``context.CONTEXT_LIMIT_BYTES``).
_WRAP_BYTES = 64 * 1024
_MIB = 1024 * 1024
#: A character of a text is at most four bytes of UTF-8, and twelve as escaped JSON (``\\ud83d\\ude00``).
_UTF8_BYTES, _ESCAPED_BYTES = 4, 12
_KEYS = {
    "max_steps": "run.max_steps",
    "time_limit_minutes": "run.time_limit_minutes",
    "list_max_items": "run.list_max_items",
    "loop_max_rounds": "run.loop_max_rounds",
    "workbench_max_files": "run.workbench_max_files",
    "workbench_max_file_kib": "run.workbench_max_file_kib",
    "workbench_max_total_kib": "run.workbench_max_total_kib",
    "content_max_chars": "run.content_max_chars",
    "value_max_kib": "run.value_max_kib",
    "context_default_kib": "run.context_default_kib",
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
    #: The sizes (ADR-178); a snapshot of before them has none and gets the defaults, which are today's values.
    content_max_chars: int = CONTENT_MAX_CHARS_DEFAULT
    value_max_kib: int = VALUE_MAX_KIB_DEFAULT
    context_default_kib: int = CONTEXT_DEFAULT_KIB_DEFAULT

    def workbench(self) -> WorkbenchLimits:
        return WorkbenchLimits(
            self.workbench_max_files,
            self.workbench_max_file_kib * 1024,
            self.workbench_max_total_kib * 1024,
        )

    # ── the sizes and what follows from them (ADR-178, section 3 of the inventory of card #632) ──────────────────────────
    # At the defaults each is the constant the code has today (a test keeps them equal). The engine reads whole_value_bytes, context_default_bytes,
    # full_output_chars and restore_bytes through current() (ADR-178 addendum 1), the content length and what follows from it (card_bytes, values_bytes,
    # external_answer_bytes, external_prompt_chars) through content_chars() and current() (addendum 3).

    @property
    def whole_value_bytes(self) -> int:
        """The most a value may take so that the run keeps it whole (``context.WHOLE_VALUE_LIMIT_BYTES``)."""
        return self.value_max_kib * 1024

    @property
    def context_default_bytes(self) -> int:
        """The default size of a Build Context package (``context_builder.LIMIT_DEFAULT``)."""
        return self.context_default_kib * 1024

    @property
    def full_output_chars(self) -> int:
        """The whole outputs a run keeps beside its context: a whole value and what wraps it (``context.FULL_OUTPUT_LIMIT_CHARS``)."""
        return self.whole_value_bytes + _WRAP_BYTES

    @property
    def stored_step_chars(self) -> int:
        """The longest output of a step that is stored whole, in characters (card #632, WP5): a whole value, so a value kept whole while the run
        lasts is whole in its step after it (``storage.STEP_OUTPUT_CHARS`` at the default size); the 64 KiB more an execution keeps
        (:attr:`stored_run_chars`) are room for the outputs of its other steps. The user's *Data storage* limit may be lower (:func:`stored_step_chars`)."""
        return self.whole_value_bytes

    @property
    def stored_run_chars(self) -> int:
        """All stored outputs of one execution together, in characters (card #632, WP5): at least 1 Mi, and a whole output with what wraps it
        (``storage.RUN_OUTPUT_CHARS`` at the default size)."""
        return max(_MIB, self.full_output_chars)

    @property
    def restore_bytes(self) -> int:
        """What the context file of a Code node gets back: the whole outputs in the widest UTF-8 (``context.CONTEXT_FILE_RESTORE_LIMIT_BYTES``)."""
        return _UTF8_BYTES * self.full_output_chars

    @property
    def card_bytes(self) -> int:
        """The card a run holds: five bodies of the content length in the widest UTF-8, at least 2 MiB (``context.CARD_LIMIT_BYTES``)."""
        return max(2 * _MIB, 5 * _UTF8_BYTES * self.content_max_chars)

    @property
    def values_bytes(self) -> int:
        """All field values of an artifact: ten fields of the content length, at least 1 MiB (``artifact_fields.rules.VALUES_LIMIT_BYTES``)."""
        return max(_MIB, 10 * self.content_max_chars)

    @property
    def external_answer_bytes(self) -> int:
        """The answer of an external coding agent, a content text as escaped JSON (``job_script.LAST_LIMIT_BYTES``)."""
        return max(1_500_000, _ESCAPED_BYTES * self.content_max_chars + _WRAP_BYTES)

    @property
    def external_prompt_chars(self) -> int:
        """The prompt handed to an external coding agent (``claude_code.MAX_PROMPT_CHARS``)."""
        return max(200_000, 2 * self.content_max_chars)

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
            int(data.get("content_max_chars", CONTENT_MAX_CHARS_DEFAULT)),
            int(data.get("value_max_kib", VALUE_MAX_KIB_DEFAULT)),
            int(data.get("context_default_kib", CONTEXT_DEFAULT_KIB_DEFAULT)),
        )

    def merged(self, data: RunLimitsWrite) -> RunLimits:
        """These limits with the fields ``data`` sets (a field left out, or ``None``, keeps its value)."""
        sent = {f: getattr(data, f) for f in data.model_fields_set if getattr(data, f) is not None}
        return replace(self, **sent)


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
    content_max_chars: int | None = Field(
        default=None, ge=CONTENT_MAX_CHARS_MIN, le=CONTENT_MAX_CHARS_MAX
    )
    value_max_kib: int | None = Field(default=None, ge=VALUE_MAX_KIB_MIN, le=VALUE_MAX_KIB_MAX)
    #: At most ``value_max_kib`` (the rule of :func:`check`); the static bound is the most ``value_max_kib`` can be.
    context_default_kib: int | None = Field(
        default=None, ge=CONTEXT_DEFAULT_KIB_MIN, le=VALUE_MAX_KIB_MAX
    )


class RunLimitsRead(BaseModel):
    """The limits in effect for executions that start now, their bounds, and the limit of parallel runs,
    which is a setting of the operator (``OPENARTIFACT_MAX_CONCURRENT_RUNS``) and read-only here. ``max_request_bytes`` and
    ``run_inputs_max_bytes`` are the operator's too (``OPENARTIFACT_MAX_REQUEST_BYTES``, ``OPENARTIFACT_RUN_INPUTS_MAX_BYTES``), read-only;
    ``notes`` are what :func:`check` says about the values stored now."""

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
    content_max_chars: int = CONTENT_MAX_CHARS_DEFAULT
    value_max_kib: int = VALUE_MAX_KIB_DEFAULT
    context_default_kib: int = CONTEXT_DEFAULT_KIB_DEFAULT
    content_max_chars_bounds: tuple[int, int] = (CONTENT_MAX_CHARS_MIN, CONTENT_MAX_CHARS_MAX)
    value_max_kib_bounds: tuple[int, int] = (VALUE_MAX_KIB_MIN, VALUE_MAX_KIB_MAX)
    #: The most is the ``value_max_kib`` stored now.
    context_default_kib_bounds: tuple[int, int] = (CONTEXT_DEFAULT_KIB_MIN, VALUE_MAX_KIB_DEFAULT)
    max_concurrent_runs: int
    max_request_bytes: int
    run_inputs_max_bytes: int
    notes: list[str] = Field(default_factory=list)
    #: The lengths (characters) of the saved texts longer than the standard length, by kind (:data:`LONG_TEXT_KINDS`), longest first: the form
    #: counts from them how many a lower content length leaves longer, before it is saved (ADR-178 addendum 4). Nothing is ever cut.
    long_texts: dict[str, list[int]] = Field(default_factory=dict)
    updated_at: UtcDateTime | None


def stored_run_chars(limits: RunLimits, user: int | None) -> int:
    """All stored outputs of one execution together, in characters: the user's *Data storage* limit (``user``, ``None`` when not set) when it
    is lower, else :attr:`RunLimits.stored_run_chars`."""
    most = limits.stored_run_chars
    return min(user, most) if user else most


def stored_step_chars(limits: RunLimits, user_step: int | None, user_run: int | None) -> int:
    """The longest stored output of a step, in characters: the user's *Data storage* limit (``user_step``) when it is lower, else
    :attr:`RunLimits.stored_step_chars`; never more than all outputs of the execution may take (``user_run``), so the last output is cut with
    its mark instead of silently by the bound of the execution."""
    most = limits.stored_step_chars
    step = min(user_step, most) if user_step else most
    return min(step, stored_run_chars(limits, user_run))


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


#: The saved content texts :func:`long_texts` measures, as its answer names them: a card's body, a comment, a prompt of an agent's draft (the
#: user and the system prompt each). A published version is never changed again, so it is not counted.
LONG_TEXT_KINDS = ("cards", "comments", "agent_prompts")
_LONG_TEXTS = {
    "cards": "SELECT length(body) FROM tasks WHERE body IS NOT NULL AND length(body) > :least",
    "comments": "SELECT length(body) FROM task_comments WHERE length(body) > :least",
    "agent_prompts": (
        "SELECT length(prompt) FROM (SELECT json_extract(draft, '$.user_prompt') AS prompt FROM agents WHERE json_valid(draft) "
        "UNION ALL SELECT json_extract(draft, '$.system_prompt') FROM agents WHERE json_valid(draft)) "
        "WHERE typeof(prompt) = 'text' AND length(prompt) > :least"
    ),
}


async def long_texts(session: AsyncSession) -> dict[str, list[int]]:
    """The lengths of the saved content texts longer than the standard length (100,000 characters), by kind, longest first. Only a raised content
    length lets such a text be saved, and lowering it again leaves the text as it is (ADR-178 3.8): the Execution tab says how many a lower length
    leaves longer. SQLite's ``length`` of a text counts characters, as the check of a content text does."""
    found: dict[str, list[int]] = {}
    for kind in LONG_TEXT_KINDS:
        rows = await session.execute(text(_LONG_TEXTS[kind]), {"least": CONTENT_MAX_CHARS_MIN})
        found[kind] = sorted((int(length) for (length,) in rows), reverse=True)
    return found


# ── the rules between the sizes and the instance (ADR-178; section 4 of the inventory of card #632) ──────────────────────


@dataclass(frozen=True)
class Instance:
    """What the sizes are checked against, read-only here: the operator's ``OPENARTIFACT_MAX_REQUEST_BYTES`` and
    ``OPENARTIFACT_RUN_INPUTS_MAX_BYTES``, and the user's *Data storage* limits of the longest stored output of a step and of an execution in
    characters (``None``: not set, the stored output follows the size of a value, card #632 WP5)."""

    max_request_bytes: int
    run_inputs_max_bytes: int
    step_output_chars: int | None = None
    run_output_chars: int | None = None

    def stored_step_chars(self, limits: RunLimits) -> int:
        """The longest output of a step stored whole at these sizes (:func:`stored_step_chars`)."""
        return stored_step_chars(limits, self.step_output_chars, self.run_output_chars)


@dataclass(frozen=True)
class Checked:
    """``errors``: the sentences of the rules a change breaks (the API refuses it with the first); ``notes``: what is worth knowing and refuses
    nothing."""

    errors: list[str]
    notes: list[str]


def _whole_value(limits: RunLimits, instance: Instance) -> str | None:
    # R2: one text of the content length in the widest characters, and what wraps it, fits in a whole value
    need = _UTF8_BYTES * limits.content_max_chars + _WRAP_BYTES
    if need <= limits.whole_value_bytes:
        return None
    return (
        f"content_max_chars {limits.content_max_chars} needs value_max_kib ≥ {math.ceil(need / 1024)} (it is {limits.value_max_kib}): "
        "one text of that length in the widest characters must fit in a whole value"
    )


def _request(limits: RunLimits, instance: Instance) -> str | None:
    # R3: one such text fits in a request to the API
    need = _UTF8_BYTES * limits.content_max_chars + _WRAP_BYTES
    if need <= instance.max_request_bytes:
        return None
    return (
        f"content_max_chars {limits.content_max_chars} needs OPENARTIFACT_MAX_REQUEST_BYTES ≥ {need} (it is {instance.max_request_bytes}): "
        "one text of that length in the widest characters must fit in a request"
    )


def _inputs(limits: RunLimits, instance: Instance) -> str | None:
    # R4: one such text fits in the inputs of a call
    need = _UTF8_BYTES * limits.content_max_chars
    if need <= instance.run_inputs_max_bytes:
        return None
    return (
        f"content_max_chars {limits.content_max_chars} needs OPENARTIFACT_RUN_INPUTS_MAX_BYTES ≥ {need} (it is {instance.run_inputs_max_bytes}): "
        "one text input of that length in the widest characters must fit in the inputs of a call"
    )


def _package(limits: RunLimits, instance: Instance) -> str | None:
    # R8: a Build Context package is never larger than a whole value
    if limits.context_default_kib <= limits.value_max_kib:
        return None
    return (
        f"context_default_kib {limits.context_default_kib} needs value_max_kib ≥ {limits.context_default_kib} (it is {limits.value_max_kib}): "
        "a Build Context package is never larger than a whole value"
    )


def runner_request_bytes(limits: RunLimits, inputs_bytes: int) -> int:
    """R9: the largest request to the code runner these sizes can make: the card, the inputs, the stored context, what is put back of the whole
    values (four times a whole output in the widest UTF-8) and the code."""
    return (
        limits.card_bytes
        + inputs_bytes
        + _WRAP_BYTES
        + _UTF8_BYTES * limits.full_output_chars
        + _UTF8_BYTES * limits.content_max_chars
    )


def _runner(limits: RunLimits, instance: Instance) -> str | None:
    # R9: the largest request to the code runner fits in what the runner reads
    need = runner_request_bytes(limits, instance.run_inputs_max_bytes)
    if need <= protocol.MAX_REQUEST_BYTES:
        return None
    room = max(0, protocol.MAX_REQUEST_BYTES - runner_request_bytes(limits, 0))
    return (
        f"value_max_kib {limits.value_max_kib} with content_max_chars {limits.content_max_chars} needs OPENARTIFACT_RUN_INPUTS_MAX_BYTES ≤ {room} "
        f"(it is {instance.run_inputs_max_bytes}): a request to the code runner takes at most {protocol.MAX_REQUEST_BYTES} bytes"
    )


def _ten_texts(limits: RunLimits, instance: Instance) -> str | None:
    # R3b (a note): ten such texts in one request, the margin of ADR-142
    need = 10 * _UTF8_BYTES * limits.content_max_chars + _WRAP_BYTES
    if need <= instance.max_request_bytes:
        return None
    return (
        f"Ten texts of {limits.content_max_chars} characters in the widest characters need OPENARTIFACT_MAX_REQUEST_BYTES ≥ {need} "
        f"(it is {instance.max_request_bytes}); a request that carries them is refused with 413"
    )


def _twenty_inputs(limits: RunLimits, instance: Instance) -> str | None:
    # R4 (the margin, a note): twenty such text inputs in one call
    need = 20 * _UTF8_BYTES * limits.content_max_chars
    if need <= instance.run_inputs_max_bytes:
        return None
    return (
        f"Twenty text inputs of {limits.content_max_chars} characters in the widest characters need OPENARTIFACT_RUN_INPUTS_MAX_BYTES ≥ {need} "
        f"(it is {instance.run_inputs_max_bytes}); a call whose inputs are larger fails"
    )


def _stored_text(limits: RunLimits, instance: Instance) -> str | None:
    # R7 (a note): a text of the content length is stored whole as the output of a step; only the user's lower Data storage limit breaks it
    stored = instance.stored_step_chars(limits)
    if limits.content_max_chars <= stored:
        return None
    return (
        f"A step output of {limits.content_max_chars} characters is stored cut after the run: the longest stored output of a step is "
        f"{stored} characters (Settings > Personal > Data storage)"
    )


def _stored_value(limits: RunLimits, instance: Instance) -> str | None:
    # R11 (a note): the stored output of a step follows the whole value (card #632, WP5); only the user's lower Data storage limit breaks it
    stored = instance.stored_step_chars(limits)
    if limits.whole_value_bytes <= stored:
        return None
    return (
        f"A whole value of {limits.value_max_kib} KiB is kept whole while the run lasts but stored cut after it: the longest stored output "
        f"of a step is {stored} characters (Settings > Personal > Data storage). After the run, after a restart and after a question or a "
        "handover, a node whose reference reads such a value fails and says why"
    )


@dataclass(frozen=True)
class _Rule:
    #: The fields of :data:`SIZE_FIELDS` the rule is about: only a change of one of them can break it.
    fields: frozenset[str]
    #: Broken by a change, the change is refused; otherwise it is a note.
    hard: bool
    #: The sentence when ``limits`` break the rule, ``None`` when they keep it.
    broken: Callable[[RunLimits, Instance], str | None]


_CONTENT, _VALUE, _CONTEXT = SIZE_FIELDS
#: In the order the sentences are given: the first broken hard rule is the API's answer.
_RULES = (
    _Rule(frozenset({_CONTEXT, _VALUE}), True, _package),
    _Rule(frozenset({_CONTENT, _VALUE}), True, _whole_value),
    _Rule(frozenset({_CONTENT}), True, _request),
    _Rule(frozenset({_CONTENT}), True, _inputs),
    _Rule(frozenset({_CONTENT, _VALUE}), True, _runner),
    _Rule(frozenset({_CONTENT}), False, _ten_texts),
    _Rule(frozenset({_CONTENT}), False, _twenty_inputs),
    _Rule(frozenset({_CONTENT}), False, _stored_text),
    _Rule(frozenset({_VALUE}), False, _stored_value),
)


def check(limits: RunLimits, instance: Instance, changed: Collection[str] = ()) -> Checked:
    """What the rules say about ``limits``. A hard rule is an error only when ``changed`` (the fields a write sets) holds one of its fields and
    the sizes are what breaks it: a rule the instance breaks even at the default sizes (the operator's environment) is a note, so it never
    refuses a change of something else. ``changed`` empty (a read): every broken rule is a note."""
    defaults = replace(
        limits,
        content_max_chars=CONTENT_MAX_CHARS_DEFAULT,
        value_max_kib=VALUE_MAX_KIB_DEFAULT,
        context_default_kib=CONTEXT_DEFAULT_KIB_DEFAULT,
    )
    errors: list[str] = []
    notes: list[str] = []
    for rule in _RULES:
        sentence = rule.broken(limits, instance)
        if sentence is None:
            continue
        caused = rule.broken(defaults, instance) is None
        if rule.hard and caused and rule.fields & set(changed):
            errors.append(sentence)
        else:
            notes.append(sentence)
    return Checked(errors, notes)


# ── where the sizes in effect come from (ADR-178) ───────────────────────────────────────────────────────────────────


class LimitsSource:
    """The limits stored now, for the requests and the background of one application (``app.state.size_limits``). The start of the
    application reads them (:meth:`refresh`), ``PUT /api/settings/run-limits`` reads them again after it stored a change."""

    def __init__(self) -> None:
        self.limits = RunLimits()

    async def refresh(self, session: AsyncSession) -> RunLimits:
        self.limits = (await load_limits(session))[0]
        return self.limits


#: What :func:`current` reads: the limits an execution froze, the source of the application (a request, its background), or nothing (the defaults).
_IN_EFFECT: ContextVar[RunLimits | LimitsSource | None] = ContextVar(
    "size_limits_in_effect", default=None
)


def current() -> RunLimits:
    """The limits in effect where the code runs: the execution's frozen ones, the stored ones in a request or the background of the
    application, the defaults with nothing entered."""
    held = _IN_EFFECT.get()
    if held is None:
        return RunLimits()
    if isinstance(held, LimitsSource):
        return held.limits
    return held


def content_chars() -> int:
    """The length of a content text in effect (characters)."""
    return current().content_max_chars


#: Where a user changes the length of a content text: every sentence that refuses a text for its length names it (ADR-178 addendum 3).
CONTENT_SETTING = "Settings > Personal > Execution, Content length"


def content_named() -> str:
    """What a sentence that refuses a content text for its length says after the number: the setting that holds it."""
    return f"the content length, {CONTENT_SETTING}"


def content_most(most: int | None = None) -> str:
    """``at most 100000 characters (the content length, Settings > ...)``: the length in effect (or ``most``) as a sentence says it."""
    return f"at most {content_chars() if most is None else most} characters ({content_named()})"


def content_too_long(length: int) -> str | None:
    """:func:`content_most` when a content text of ``length`` characters is longer than the length in effect; ``None`` when it fits."""
    most = content_chars()
    return None if length <= most else content_most(most)


#: The key of a Pydantic validation context (``model_validate(..., context=STORED)``) that says the data was stored before: a content text in it
#: is read as it is, whatever the length in effect (a length lowered later never makes stored content unreadable, ADR-178 3.8).
STORED: dict[str, bool] = {"stored": True}


def is_stored(info: ValidationInfo | None) -> bool:
    """Whether a model is validated from what was stored (:data:`STORED`), not from a write."""
    return info is not None and isinstance(info.context, dict) and bool(info.context.get("stored"))


def _within_content(value: Any, info: ValidationInfo) -> Any:
    """The check of :data:`ContentText`: a text longer than the length in effect is refused with Pydantic's own kind of error (``string_too_long``)
    and the setting named; data read back from the database (:data:`STORED`) is not checked."""
    if not isinstance(value, str) or len(value) <= CONTENT_MAX_CHARS_DEFAULT:
        return value
    if is_stored(info):
        return value
    most = content_chars()
    if len(value) > most:
        raise PydanticCustomError(
            "string_too_long",
            "String should have at most {max_length} characters (" + content_named() + ")",
            {"max_length": most},
        )
    return value


#: A content text of a request body or of a stored configuration (a card's body, a comment, an answer, a prompt, a message to the assistant):
#: at most the length in effect (a request reads the length stored now, a run the length it froze), checked when the model is validated.
#: Pydantic's ``max_length`` is static, so the schema states the most the setting allows and says that the length in effect may be less.
ContentText = Annotated[
    str,
    Field(
        max_length=CONTENT_MAX_CHARS_MAX,
        description=(
            f"A content text: at most the content length in effect ({CONTENT_MAX_CHARS_DEFAULT} characters unless raised, "
            f"{CONTENT_SETTING}; never more than {CONTENT_MAX_CHARS_MAX})."
        ),
    ),
    BeforeValidator(_within_content),
]


def whole_value_bytes() -> int:
    """The size of a value kept whole in effect (bytes)."""
    return current().whole_value_bytes


def context_default_bytes() -> int:
    """The default size of a Build Context package in effect (bytes)."""
    return current().context_default_bytes


#: The words a node manifest writes for a bound or a default that is one of the sizes (``maximum: whole_value``, ``default: context_default``,
#: ADR-178 addendum 1): ``graph/node_types.py`` reads the value in effect whenever it checks a setting or describes it to the editor.
SIZE_TOKENS: dict[str, Callable[[], int]] = {
    "whole_value": whole_value_bytes,
    "context_default": context_default_bytes,
    # the length of a content text: the max_length of a text setting, the maximum and default of a number of characters (ADR-178 addendum 3)
    "content": content_chars,
}


def resolve_size(value: Any) -> Any:
    """``value`` with a word of :data:`SIZE_TOKENS` replaced by the size in effect; anything else as it is."""
    if isinstance(value, str) and value in SIZE_TOKENS:
        return SIZE_TOKENS[value]()
    return value


def within_whole_value(stored: int, label: str) -> tuple[int, str | None]:
    """A node's size setting (bytes) as the size of a whole value in effect allows it, and the sentence that says so when it was larger: a node
    saved while the size was larger keeps its value, the run uses the size in effect and the step says it (ADR-178 addendum 1). ``None``: it fits."""
    most = whole_value_bytes()
    if stored <= most:
        return stored, None
    return most, (
        f"{label} {stored} bytes is more than the size of a value kept whole now ({most} bytes, Settings > Personal > Execution); "
        f"{most} bytes counted"
    )


def enter(held: RunLimits | LimitsSource) -> Token[RunLimits | LimitsSource | None]:
    """Make ``held`` the limits in effect for the rest of this task and the tasks it starts (the task of an execution, the lifespan); the
    token undoes it (:func:`leave`)."""
    return _IN_EFFECT.set(held)


def leave(token: Token[RunLimits | LimitsSource | None]) -> None:
    _IN_EFFECT.reset(token)


@contextmanager
def frozen(limits: RunLimits) -> Iterator[RunLimits]:
    """``limits`` in effect inside the block, whatever task runs it (a guard's action is the run's, even when the guard decides elsewhere)."""
    token = _IN_EFFECT.set(limits)
    try:
        yield limits
    finally:
        _IN_EFFECT.reset(token)


class InEffect:
    """ASGI middleware: a request (the API, the pages, the MCP server) reads the limits stored now. It enters the application's
    :class:`LimitsSource` for the time of the request; the tasks the request starts inherit it (an execution enters its own frozen ones)."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        source = getattr(getattr(scope.get("app"), "state", None), "size_limits", None)
        if scope["type"] not in ("http", "websocket") or not isinstance(source, LimitsSource):
            await self.app(scope, receive, send)
            return
        token = _IN_EFFECT.set(source)
        try:
            await self.app(scope, receive, send)
        finally:
            _IN_EFFECT.reset(token)
