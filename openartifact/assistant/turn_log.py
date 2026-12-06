"""The rounds of an assistant session, written while the session runs (ADR-141, the sink of ADR-130 for a session).

The turn loop (``agents/loop.py``) hands every round to a sink twice: when the model has answered (the text, the tokens, the calls it asked
for) and when those calls are done (their arguments and results). :class:`SessionTurnLog` writes them into the messages of the session:

* at the first write of a round it appends the assistant message (the masked text, the round's tokens with their split, the calls by name) and
  adds the round's prompt and completion tokens to the totals of the session;
* at the second write it fills in the arguments and the outcome of the calls and appends one ``tool`` message per result, in the order of the calls.

A round that failed (an error, no text, no call) writes no message. What is written is **masked** for the secrets of the run first. A tool result
is stored as the model read it: the loop cuts it at its limit (``tool_result_chars``) with the note it got, and the store cuts it again only at
its own, larger limit. The sink never raises: a write that fails is logged without content and ends the writing, the run goes on and the
session is closed as usual.

Every write is a transaction of its own, so a reader sees a finished round as soon as it is made and a stop, a restart or a crash keeps every
round written so far.
"""

from __future__ import annotations

import logging
from typing import Any

from openartifact import database
from openartifact.assistant import store
from openartifact.credentials.refs import mask_text

logger = logging.getLogger(__name__)


def _number(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _optional(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


class SessionTurnLog:
    """The sink of one session run (``TurnSink``): ``await sink(number, round)``."""

    def __init__(self, session_id: str, secrets: list[str] | None = None) -> None:
        self._session_id = session_id
        self._secrets = [s for s in (secrets or []) if s]
        #: The ``seq`` of the message of each round that has been written (``None``: the round made no message).
        self._messages: dict[int, int | None] = {}
        #: How many results of each round are stored already.
        self._answered: dict[int, int] = {}
        self._broken = False

    def _mask(self, text: Any) -> str:
        value = text if isinstance(text, str) else ""
        return mask_text(value, self._secrets) if self._secrets else value

    async def __call__(self, number: int, turn: dict[str, Any]) -> None:
        if self._broken:
            return
        try:
            async with database.new_session() as db:
                if number not in self._messages:
                    await self._asked(db, number, turn)
                else:
                    await self._done(db, number, turn)
                await db.commit()
        except Exception as error:  # the run goes on, the session is closed as usual; the text of an error may hold what was written
            self._broken = True
            logger.warning(
                "The rounds of an assistant session could not be stored (%s)", type(error).__name__
            )

    async def _asked(self, db: Any, number: int, turn: dict[str, Any]) -> None:
        """The model has answered: the message of the round (with the calls only named) and the tokens of the round."""
        text = self._mask(turn.get("text"))
        asked = [
            {"name": str(call.get("tool", "")), "arguments": "", "ok": True}
            for call in turn.get("asked") or []
            if isinstance(call, dict)
        ]
        prompt, completion = (
            _optional(turn.get("prompt_tokens")),
            _optional(turn.get("completion_tokens")),
        )
        seq: int | None = None
        if text.strip() or asked:
            written = await store.append_message(
                db,
                self._session_id,
                "assistant",
                text,
                tool_calls=asked,
                tokens=_number(turn.get("tokens")),
                prompt_tokens=prompt,
                completion_tokens=completion,
            )
            seq = written.seq
        self._messages[number] = seq
        self._answered[number] = 0
        if prompt or completion:
            await store.add_tokens(db, self._session_id, prompt or 0, completion or 0)

    async def _done(self, db: Any, number: int, turn: dict[str, Any]) -> None:
        """The calls of the round are done (or the run was cut off after some of them): their arguments, outcome and results."""
        done = [c for c in turn.get("tool_calls") or [] if isinstance(c, dict)]
        asked = [c for c in turn.get("asked") or [] if isinstance(c, dict)]
        calls = [
            {
                "name": str(c.get("tool", "")),
                "arguments": self._mask(c.get("arguments")),
                "ok": not c.get("error"),
            }
            for c in done
        ]
        # a call that was asked for and never ran stays named, and is no answered one
        calls += [
            {"name": str(c.get("tool", "")), "arguments": "", "ok": False}
            for c in asked[len(done) :]
        ]
        seq = self._messages[number]
        if seq is None and calls:
            written = await store.append_message(
                db, self._session_id, "assistant", "", tool_calls=calls
            )
            self._messages[number] = written.seq
        elif seq is not None:
            await store.update_tool_calls(db, self._session_id, seq, calls)
        for call in done[self._answered[number] :]:
            await store.append_message(db, self._session_id, "tool", self._mask(call.get("result")))
        self._answered[number] = len(done)
