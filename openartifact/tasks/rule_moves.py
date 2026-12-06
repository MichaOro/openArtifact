"""The card rule action *Move card to lane* (card #369; ADR-071 addendum 9): which rule moves a card, and the guard against rules that move it in circles.

The service (``TaskService._rule_moves``) calls this after every saved change of a card (a label, the state, a lane entered: creating a card, a move,
taking it out of the archive). The pieces here have no session of their own and do no move:

* :func:`pick` says which rule moves the card now: the rules of the card's lane come before those of the board, each in the order of its list, and the
  **first** rule that is on and holds wins (a rule whose target lane is gone does not fit any more and is passed over). One trigger moves a card at most
  once; the move is a normal change, so the entry rules of the target lane run (ADR-109) and may be followed by the next move of the same *chain*.
* **Guard 1, one chain** (kept in memory by the service): the lanes a chain has been in; a move into a lane the chain has been in is not done
  (``rule_move_skipped``, reason ``cycle``). Every new trigger is a new chain, so a card that walks Review, In Progress, Review over a week is no loop.
* **Guard 2, over chains** (kept in the database, the card's activity): :data:`LOOP_MOVES` moves by rules within :data:`LOOP_WINDOW_SECONDS` seconds
  with no person in between are a loop. Every move by a rule is an activity entry of the actor :data:`RULE_ACTOR` and names the rule, so who triggered each
  move is recorded: a rule, or the other actors, whose own entries stand between the moves; :func:`recent_moves` reads them. Then the rules that made
  the moves are switched off (``Rule.disabled_reason`` ``loop``) and a finding is raised (``startup_findings.rule_loop``).

Why 5 and 30 seconds: a person needs clearly more than half a minute for five moves of one card (look, decide, drag), a computer does a loop of five in
well under a second, so no person is ever taken for a loop and a loop is caught after five moves. A person is a ``user`` (the browser) or the ``assistant``
(somebody who asked it in the chat); a script that moves cards through the API or the MCP tools is not one: it can loop with the rules like a rule can.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.activity.recorder import record
from openartifact.comments.schemas import Author
from openartifact.database import SessionOpener
from openartifact.events import EventBus
from openartifact.exceptions import ArtifactError
from openartifact.models import PipelineRun, RunStatus, Task, TaskActivity
from openartifact.notifications import Notifications
from openartifact.startup_findings import rule_loop
from openartifact.startup_findings_service import StartupFindings
from openartifact.tasks import card_rules
from openartifact.tasks.lanes import lane_rows

logger = logging.getLogger(__name__)

#: How many moves of one card by rules, within :data:`LOOP_WINDOW_SECONDS` and without a person in between, are a loop.
LOOP_MOVES = 5
#: The window of the loop guard, in seconds.
LOOP_WINDOW_SECONDS = 30.0
#: The actors of whom one activity entry ends a run of moves by rules: a person at the browser, or one who asks the assistant in the chat.
HUMAN_KINDS = ("user", "assistant")
#: Who the card's history names for a move by a rule, and for a move that was not done (the page shows it as "Card rule").
RULE_ACTOR = Author("system", "card rule")
#: The activity kind of a move that a rule wanted and did not make; ``data.reason`` is one of :data:`REASONS`.
SKIPPED = "rule_move_skipped"
#: ``processing`` (a run works on the card, ADR-111), ``archived``, ``cycle`` (the chain was in that lane already), ``loop`` (the guard of the window),
#: ``refused`` (the move itself was refused, for example the lane was deleted in the meantime).
REASONS = ("processing", "archived", "cycle", "loop", "refused")
#: How many entries of a card are read to find its last moves: more than the loop needs, as other entries lie between the moves.
_LOOKBACK = LOOP_MOVES * 20


@dataclass(frozen=True)
class RuleRef:
    """Which rule: its place (``lane`` with the lane's id, or ``board``), its 1-based position in the list, its name (if any) and its key."""

    place: str
    lane_id: str | None
    index: int
    name: str | None
    key: str

    def data(self, titles: Mapping[str, str]) -> dict[str, Any]:
        """What the card's activity says of the rule (names at the time, no text of the card)."""
        return {
            "place": self.place,
            "lane": titles.get(self.lane_id or "") if self.lane_id else None,
            "lane_id": self.lane_id,
            "index": self.index,
            "name": self.name,
            "key": self.key,
        }


@dataclass(frozen=True)
class Pick:
    """The rule that moves the card, and the id of the lane it names."""

    ref: RuleRef
    target: str
    #: The rule also has *Notify*: once the card has been moved, the rule tells that it was executed (ADR-145).
    notify: bool = False


def pick(
    rules: card_rules.CardRules,
    lane: str,
    facts: Mapping[str, Any],
    lanes: set[str],
) -> Pick | None:
    """The first rule that is on, has a *Move card to lane* action whose lane is there and holds for the card in ``lane`` (``None``: no rule moves it).
    The rules of the lane come before those of the board. A lane rule that names its own lane is not a rule (it is refused when saved); a board rule that
    names the card's own lane holds and wins, the card stays."""
    for place, lane_id, items in (
        ("lane", lane, rules.lanes.get(lane, [])),
        ("board", None, rules.board),
    ):
        for index, rule in enumerate(items):
            if not rule.enabled or not rule.has("move"):
                continue
            target = str(rule.of("move")[0].params["lane_id"])
            if target not in lanes or (place == "lane" and target == lane):
                continue  # the lane is gone: the rule no longer fits and does nothing (ADR-071 addendum 8)
            if card_rules.holds(rule, facts):
                ref = RuleRef(place, lane_id, index + 1, rule.name, card_rules.rule_key(rule))
                return Pick(ref, target, rule.has("notify"))
    return None


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


async def recent_moves(
    session: AsyncSession, task_id: str, now: datetime | None = None
) -> list[dict[str, Any]]:
    """The moves of the card by rules within the window and after the last change by a person, newest first: the ``data`` of their activity entries
    (``from``, ``to``, ``rule``). The entries of scripts, runs and the system between the moves do not end the run, only a person does."""
    moment = now or datetime.now(UTC)
    cutoff = moment - timedelta(seconds=LOOP_WINDOW_SECONDS)
    rows = await session.scalars(
        select(TaskActivity)
        .where(TaskActivity.task_id == task_id)
        .order_by(TaskActivity.created_at.desc(), TaskActivity.id)
        .limit(_LOOKBACK)
    )
    found: list[dict[str, Any]] = []
    for row in rows:
        if _aware(row.created_at) < cutoff or row.actor_kind in HUMAN_KINDS:
            break
        if row.kind == "lane" and (row.actor_kind, row.actor_name) == (
            RULE_ACTOR.kind,
            RULE_ACTOR.name,
        ):
            try:
                data = json.loads(row.data)
            except ValueError:
                continue
            if isinstance(data, dict) and isinstance(data.get("rule"), dict):
                found.append(data)
    return found


def refs_of(moves: list[dict[str, Any]]) -> set[tuple[str, str | None, str]]:
    """The rules that made these moves, as ``card_rules.switch_off`` takes them."""
    return {
        (str(m["rule"]["place"]), m["rule"].get("lane_id"), str(m["rule"]["key"])) for m in moves
    }


def describe(
    rule: card_rules.Rule, place: str, lane_id: str | None, index: int, titles: Mapping[str, str]
) -> str:
    """A rule in words for the finding and the history: ``rule 2 of lane Review`` or ``board rule 1``, with the rule's name when it has one."""
    where = (
        f"rule {index} of lane {titles.get(lane_id or '', '?')}"
        if place == "lane"
        else f"board rule {index}"
    )
    return f'{where} "{rule.name}"' if rule.name else where


def route_of(moves: list[dict[str, Any]]) -> list[str]:
    """The lanes a card went through in these moves (newest first, as :func:`recent_moves` gives them), in the order of the moves."""
    ordered = list(reversed(moves))
    if not ordered:
        return []
    return [str(ordered[0].get("from") or "?"), *(str(m.get("to") or "?") for m in ordered)]


#: What the mover calls to make one move: ``(task id, target lane id, the rule)``; the service's own update, so that the move is a change like any
#: other (events, history, the entry rules of the lane). It raises ``ArtifactError`` when the move is refused.
MoveFn = Callable[[str, str, RuleRef], Awaitable[None]]


class RuleMover:
    """Looks at a card after a saved change and makes the moves its rules ask for, one chain (see the module's text)."""

    def __init__(
        self,
        session: SessionOpener,
        bus: EventBus,
        move: MoveFn,
        findings: StartupFindings | None = None,
    ) -> None:
        self._session = session
        self._bus = bus
        self._move = move
        self._findings = findings

    async def run(self, task_id: str, visited: set[str]) -> bool:
        """Make the moves of the rules for the card, one after the other, until no rule moves it, a lane would be entered twice, the card cannot be
        moved or the loop guard stops it. ``visited`` is the set of the lanes this chain has been in (the lane the card was in and the one it is in).
        Returns whether the card was moved."""
        moved = False
        while True:
            async with self._session() as session:
                rules = await card_rules.load_rules(session)
                if not rules.has_moves():
                    return moved
                task = await session.get(Task, task_id)
                if task is None:
                    return moved
                facts = (
                    await card_rules.load_facts(
                        session,
                        [task],
                        datetime.now(UTC),
                        labels=card_rules.uses_field(rules, "label"),
                        phase=card_rules.uses_field(rules, "phase"),
                    )
                )[task.id]
                lanes = {row.key: row.title for row in await lane_rows(session)}
                winner = pick(rules, task.status, facts, set(lanes))
                if winner is None or winner.target == task.status:
                    return moved
                number, technical = task.number, task.technical
                reason = await self._reason(session, task, visited, winner.target)
                if reason is not None:
                    await self._skip(session, task, winner, reason, lanes)
                    return moved
            try:
                await self._move(task_id, winner.target, winner.ref)
            except ArtifactError as error:
                why = (
                    "processing"
                    if error.status == 409 and "processed" in error.message
                    else "refused"
                )
                async with self._session() as session:
                    again = await session.get(Task, task_id)
                    if again is not None:
                        await self._skip(session, again, winner, why, lanes)
                return moved
            visited.add(winner.target)
            moved = True
            if winner.notify and not technical:
                Notifications(self._bus).rule_executed(
                    winner.ref.name, winner.ref.index, link=card_rules.card_link(number)
                )
            async with self._session() as session:
                recent = await recent_moves(session, task_id)
                if len(recent) >= LOOP_MOVES:
                    await self._trip(session, task_id, recent, lanes)
                    return moved

    @staticmethod
    async def _reason(
        session: AsyncSession, task: Task, visited: set[str], target: str
    ) -> str | None:
        """Why the move is not made, or ``None``: the card is archived, a run works on it (ADR-111), the chain has been in that lane, or the guard of
        the window says it is a loop already."""
        if task.archived_at is not None:
            return "archived"
        running = await session.scalar(
            select(PipelineRun.id)
            .where(PipelineRun.task_id == task.id, PipelineRun.status == RunStatus.RUNNING)
            .limit(1)
        )
        if running is not None:
            return "processing"
        if target in visited:
            return "cycle"
        if len(await recent_moves(session, task.id)) >= LOOP_MOVES:
            return "loop"
        return None

    async def _skip(
        self, session: AsyncSession, task: Task, winner: Pick, reason: str, lanes: Mapping[str, str]
    ) -> None:
        """Write down, in the card's history, a move that a rule wanted and did not make (never silent); the guard of the window also switches the rules off."""
        if reason == "loop":
            await self._trip(session, task.id, await recent_moves(session, task.id), lanes)
            return
        entry = await record(
            session,
            task.id,
            SKIPPED,
            RULE_ACTOR,
            {
                "reason": reason,
                "from": lanes.get(task.status),
                "to": lanes.get(winner.target),
                "rule": winner.ref.data(lanes),
            },
        )
        await session.commit()
        self._bus.publish("activity.created", entry.model_dump(mode="json"))

    async def _trip(
        self,
        session: AsyncSession,
        task_id: str,
        recent: list[dict[str, Any]],
        lanes: Mapping[str, str],
    ) -> None:
        """The loop guard fires: the rules that made the moves are switched off, the card's history says so, the finding goes to the system window."""
        task = await session.get(Task, task_id)
        if task is None:
            return
        done = await card_rules.switch_off(session, refs_of(recent), "loop")
        named = [describe(rule, place, lane, index, lanes) for place, lane, index, rule in done]
        entry = await record(
            session,
            task.id,
            SKIPPED,
            RULE_ACTOR,
            {"reason": "loop", "from": lanes.get(task.status), "to": None, "rules": named},
        )
        await session.commit()
        self._bus.publish("activity.created", entry.model_dump(mode="json"))
        self._bus.publish("cards.rules.changed", {})
        self._bus.publish("board.resync", {})
        logger.warning(
            "Card rules moved card #%s %s times within %s seconds without anyone doing anything to it; switched off: %s",
            task.number,
            len(recent),
            LOOP_WINDOW_SECONDS,
            ", ".join(named) or "none",
        )
        if self._findings is not None:
            await self._findings.raise_one(
                rule_loop(task.number, route_of(recent), named, len(recent))
            )
