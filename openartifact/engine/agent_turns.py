"""The rounds of an agent step, kept while the agent works (card #430, ADR-135).

An agent step is written to ``run_node_results`` when it ends, so a stop, a crash or a restart in the middle lost everything the agent had
done, and nobody could look at its rounds while it worked. Each round is now written to ``run_agent_turns`` when it is made: once when the
model has answered (the text, the tool calls it asked for, the tokens), once more when the tool calls of the round are done (their results).
The key is the execution, the node and the *visit* (the n-th time this node's agent ran in the execution: a loop or a retry runs it
again) and the round's own number.

What is kept is what the step's detail kept, with the same care:

* **masked** for the secrets of the node, every form (``credentials/refs.py``), before anything is written;
* **cut per entry** at the user's *step output* limit (the text of the model, an argument, a result, a prompt): the entry says so, with
  ``cut`` (a tool call) or ``text_cut`` (the round), and the text itself ends in the note ``[truncated: n characters left out]``;
* **cut per execution** at :data:`RUN_BYTES`: a round that does not fit any more is written with its numbers only (tokens, times, names,
  fingerprints, errors) and ``omitted: "run_limit"``; nothing is dropped without that note;
* **counted** in ``storage_run_data_mib`` (``engine/storage.py``) and removed with the execution and with the emptying of its step data.

When the step ends, its ``detail["turns"]`` is replaced by ``detail["turns_visit"]`` (the rounds exist once, here); :func:`expand` puts them
back when the step is read, so a reader of the API sees the same ``detail.turns`` as before, and the steps of before this table keep theirs.
A round that could not be written (the database failed) is not lost: the step then keeps ``detail["turns"]`` as it always did.

The guards never read this table: the views ``v_guard_agent_turns`` and ``v_guard_agent_calls`` (``engine/guard_views.py``) are their door,
and they hold no argument and no result of a tool.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.credentials.refs import mask_data
from openartifact.engine.storage import STEP_OUTPUT_CHARS, cut_detail
from openartifact.models import AgentTurn

logger = logging.getLogger(__name__)

#: The most bytes of all rounds of one execution (every agent step of it together). 8 MiB is some 600 rounds with results of 12 KiB.
RUN_BYTES = 8 * 1024 * 1024
#: How often a visit that another writer took at the same moment is asked for again.
_VISIT_TRIES = 5


#: The keys of a round :func:`fit` cuts itself, one entry at a time.
_HANDLED = frozenset({"text", "prompts", "tool_calls"})


def _size(payload: dict[str, Any]) -> int:
    return len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _cut_text(value: Any, limit: int) -> tuple[Any, bool]:
    if not isinstance(value, str):
        return value, False
    cut, count = cut_detail(value, limit)
    return cut, bool(count)


def fit(payload: dict[str, Any], entry_chars: int, room: int) -> tuple[dict[str, Any], int]:
    """The round as it is stored: each long text cut at ``entry_chars`` and said so, and, when the round is still bigger than ``room`` bytes
    (what the execution may still take), its numbers only with ``omitted: "run_limit"``. Returns the round and its size in bytes."""
    kept: dict[str, Any] = dict(payload)
    text, cut = _cut_text(kept.get("text"), entry_chars)
    if cut:
        kept["text"], kept["text_cut"] = text, True
    prompts = kept.get("prompts")
    if isinstance(prompts, dict):
        kept["prompts"] = {
            key: cut_detail(value, entry_chars)[0] if isinstance(value, str) else value
            for key, value in prompts.items()
        }
    calls: list[dict[str, Any]] = []
    for call in kept.get("tool_calls") or []:
        entry = dict(call)
        for key in ("arguments", "result"):
            value, was_cut = _cut_text(entry.get(key), entry_chars)
            if was_cut:
                entry[key], entry["cut"] = value, True
        calls.append(entry)
    kept["tool_calls"] = calls
    # whatever else is long (an error text) is cut with the note in its text; what was cut above is not cut again
    others = cut_detail({k: v for k, v in kept.items() if k not in _HANDLED}, entry_chars)[0]
    kept = {**kept, **others}
    size = _size(kept)
    if size <= room:
        return kept, size
    light = {k: v for k, v in kept.items() if k not in ("text", "prompts")}
    light["text_chars"] = len(str(payload.get("text") or ""))
    light["tool_calls"] = [
        {
            **{k: v for k, v in call.items() if k not in ("arguments", "result")},
            "arguments": "",
            "result": "",
            "cut": True,
        }
        for call in calls
    ]
    light["omitted"] = "run_limit"
    return light, _size(light)


#: How much of the text of the model the guard views show.
SAID_CHARS = 500


def _number(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def columns_of(payload: dict[str, Any]) -> dict[str, Any]:
    """The columns the guard views read, made from a stored round: numbers, names, fingerprints, error signs and the first
    :data:`SAID_CHARS` characters of the text of the model. **No argument and no result of a tool, no error text** (text from outside)."""
    attempts = [a for a in payload.get("attempts") or [] if isinstance(a, dict)]
    said = payload.get("text")
    calls = [
        {
            "tool": call.get("tool"),
            "tool_node": call.get("node_name") or None,
            "args_key": call.get("args_key"),
            "result_chars": _number(call.get("result_chars")),
            "is_error": bool(call.get("error")),
            "cut": bool(call.get("cut") or call.get("result_cut")),
            "duration_ms": _number(call.get("duration_ms")),
        }
        for call in payload.get("tool_calls") or []
        if isinstance(call, dict)
    ]
    return {
        "attempts": len(attempts),
        "http_status": _number(attempts[-1].get("http_status")) if attempts else None,
        "is_error": payload.get("error") is not None,
        "finish_reason": str(payload["finish_reason"])[:32]
        if payload.get("finish_reason")
        else None,
        "wrap_up": payload.get("wrap_up") is not None,
        "tokens": _number(payload.get("tokens")),
        "prompt_tokens": _number(payload.get("prompt_tokens")),
        "completion_tokens": _number(payload.get("completion_tokens")),
        "cached_tokens": _number(payload.get("cached_tokens")),
        "text_chars": len(said)
        if isinstance(said, str)
        else _number(payload.get("text_chars")) or 0,
        "said": said[:SAID_CHARS] if isinstance(said, str) and said else None,
        "omitted": str(payload["omitted"])[:16] if payload.get("omitted") else None,
        "calls": calls,
    }


class TurnStore:
    """Reads and writes ``run_agent_turns``; each call is a transaction of its own (a round is written while the agent works)."""

    def __init__(self, session_factory: Callable[[], Any]) -> None:
        self._session = session_factory

    async def next_visit(self, execution_id: str, node_id: str) -> int:
        """The number of the next visit of this node in this execution (1 for the first)."""
        async with self._session() as session:
            top = await session.scalar(
                select(func.max(AgentTurn.visit)).where(
                    AgentTurn.execution_id == execution_id, AgentTurn.node_id == node_id
                )
            )
        return int(top or 0) + 1

    async def save(
        self,
        execution_id: str,
        node_id: str,
        visit: int,
        number: int,
        payload: dict[str, Any],
        *,
        started_at: datetime,
        entry_chars: int,
        run_bytes: int,
    ) -> None:
        """Write the round (or replace what an earlier write of it held), cut to the limits."""
        async with self._session() as session:
            row = await session.scalar(
                select(AgentTurn).where(
                    AgentTurn.execution_id == execution_id,
                    AgentTurn.node_id == node_id,
                    AgentTurn.visit == visit,
                    AgentTurn.turn == number,
                )
            )
            used = await session.scalar(
                select(func.coalesce(func.sum(AgentTurn.size), 0)).where(
                    AgentTurn.execution_id == execution_id,
                    *([AgentTurn.id != row.id] if row is not None else []),
                )
            )
            fitted, size = fit(payload, entry_chars, max(run_bytes - int(used or 0), 0))
            columns = columns_of(fitted)
            size += len(columns["said"] or "") + _size({"calls": columns["calls"]})
            now = datetime.now(UTC)
            if row is None:
                session.add(
                    AgentTurn(
                        id=str(uuid.uuid4()),
                        execution_id=execution_id,
                        node_id=node_id,
                        visit=visit,
                        turn=number,
                        payload=fitted,
                        size=size,
                        **columns,
                        started_at=started_at,
                        finished_at=now,
                    )
                )
            else:
                row.payload, row.size, row.finished_at = fitted, size, now
                for key, value in columns.items():
                    setattr(row, key, value)
            await session.commit()

    async def load(
        self, execution_id: str, node_id: str, visit: int | None = None, after: int = 0
    ) -> tuple[int, list[dict[str, Any]]]:
        """The rounds of one visit of the node (the latest one when ``visit`` is ``None``) with a number above ``after``, in order, as
        ``(visit, rounds)``; ``(0, [])`` when there are none."""
        async with self._session() as session:
            return await rounds_of(session, execution_id, node_id, visit, after)


async def rounds_of(
    session: AsyncSession,
    execution_id: str,
    node_id: str,
    visit: int | None = None,
    after: int = 0,
) -> tuple[int, list[dict[str, Any]]]:
    """:meth:`TurnStore.load` in the caller's session."""
    if visit is None:
        visit = await session.scalar(
            select(func.max(AgentTurn.visit)).where(
                AgentTurn.execution_id == execution_id, AgentTurn.node_id == node_id
            )
        )
        if visit is None:
            return 0, []
    rows = (
        await session.execute(
            select(AgentTurn)
            .where(
                AgentTurn.execution_id == execution_id,
                AgentTurn.node_id == node_id,
                AgentTurn.visit == visit,
                AgentTurn.turn > after,
            )
            .order_by(AgentTurn.turn)
        )
    ).scalars()
    return int(visit), [{**row.payload, "turn": row.turn} for row in rows]


async def expand(
    session: AsyncSession, execution_id: str, node_id: str, detail: dict[str, Any] | None
) -> dict[str, Any] | None:
    """The step's detail with its rounds back in ``detail["turns"]`` when they were kept in the table (``detail["turns_visit"]``); a detail
    of before the table, or of a step that has no rounds, comes back as it is."""
    if not detail or "turns_visit" not in detail:
        return detail
    visit = detail["turns_visit"]
    if not isinstance(visit, int):
        return detail
    _, rounds = await rounds_of(session, execution_id, node_id, visit)
    return {**detail, "turns": rounds}


class TurnLog:
    """The writer of one run of an agent node (a visit): the loop hands it every round, it masks, cuts and stores it.

    ``stored`` is true while every write worked and at least one was made; the node then drops ``detail["turns"]`` at its end and points to the
    visit. A failed write is logged (never the content) and ends the log: the step keeps its rounds itself.
    """

    def __init__(
        self,
        store: TurnStore,
        execution_id: str,
        node_id: str,
        *,
        secrets: list[str] | None = None,
        entry_chars: int = STEP_OUTPUT_CHARS,
        run_bytes: int = RUN_BYTES,
    ) -> None:
        self._store = store
        self.execution_id = execution_id
        self.node_id = node_id
        self._secrets = [s for s in (secrets or []) if s]
        self._entry_chars = entry_chars
        self._run_bytes = run_bytes
        self.visit: int | None = None
        self.stored = False
        self._broken = False
        self._started: dict[int, datetime] = {}

    async def __call__(self, number: int, turn: dict[str, Any]) -> None:
        if self._broken:
            return
        try:
            if self.visit is None:
                for _ in range(_VISIT_TRIES):
                    self.visit = await self._store.next_visit(self.execution_id, self.node_id)
                    try:
                        await self._write(number, turn)
                    except IntegrityError:  # another writer took this visit at the same moment
                        self.visit = None
                        continue
                    break
                else:
                    raise RuntimeError("no free visit")
            else:
                await self._write(number, turn)
            self.stored = True
        except Exception as error:  # the rounds stay in the step; the agent goes on
            self._broken = True
            self.stored = False
            logger.warning(
                "The rounds of an agent step could not be stored (%s)", type(error).__name__
            )

    async def _write(self, number: int, turn: dict[str, Any]) -> None:
        assert self.visit is not None
        payload = mask_data(turn, self._secrets) if self._secrets else turn
        started = self._started.get(number)
        if started is None:
            began = payload.get("started_at")
            try:
                started = datetime.fromisoformat(str(began)) if began else datetime.now(UTC)
            except ValueError:
                started = datetime.now(UTC)
            self._started[number] = started
        await self._store.save(
            self.execution_id,
            self.node_id,
            self.visit,
            number,
            payload,
            started_at=started,
            entry_chars=self._entry_chars,
            run_bytes=self._run_bytes,
        )
