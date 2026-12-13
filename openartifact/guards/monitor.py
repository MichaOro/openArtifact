"""The guards of one running execution (ADR-060): counters per scope, watches, verdicts.

The engine tells the monitor where the flow is: a scope is *entered* (a pipeline after its trigger, a stage before its
entry action, again every time a loop brings the flow back to that action, an action before it runs, the definition
of that action and each execution node inside it before it runs), an action or a node *ends* (On Pass or On Error), a
scope is *left*, the run *fails*. Every step the engine records and every heartbeat
is *progress*. From that the monitor keeps, per scope instance and per run, the counters (``runs``: entries,
``passes``, ``errors``, the last action's status, when it was entered) and per guard on it its own (``guard.runs``:
times it fired, when and at which round it fired last). The counters are never reset within a run; a called
pipeline counts per call (its scopes are keyed by the path of pipeline nodes that leads to it); the scopes of an action
definition (``definition``, ``node``) are keyed by the path *and* the action node that runs it, so the same definition
in two stages, and the same node in two executions of a loop, count apart.

Two kinds of trigger:

- **event**: evaluated in the flow, which waits for the verdict (``continue``, ``pause`` or ``abort``);
- **interval**: a watch (an ``asyncio`` task) registered when the scope is entered and cancelled when it is left;
  it checks every ``every_seconds`` (at least the minimum interval of the settings) while the action keeps running,
  fires once the condition has held for ``for_seconds`` and not within ``cooldown_seconds`` of its last firing, and
  interrupts the run through the engine for ``pause`` and ``abort``.

A guard fires only when its condition holds, its escalation step says it is due, it is enabled and it has not reached
the cap of firings per scope and run. A guard that raises or does not answer in time is recorded as failed and the
flow goes on (fail open). The guard's own action runs as a child of the run: it is not watched by any guard, its
steps are not progress of the run and not steps of the execution.

The engine provides the effects through :class:`Hooks`; the monitor holds no database session.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from openartifact.guards import condition_text
from openartifact.guards.schemas import EscalationStep, GuardGroup
from openartifact.notifications import NOTIFIED
from openartifact.rules import tree

logger = logging.getLogger(__name__)

#: Firings kept in the run's guard state (the activity keeps them too).
MAX_FIRINGS_KEPT = 100
#: Characters of a reason kept with a firing.
SHORT_REASON = 300
#: Characters of the text an action that passed answered, kept with a firing (``reason``); a longer text is cut and the firing says so
#: (``reason_cut``, card #432). The guard's activity entry and the health view show less of it.
REASON_KEPT = 2000
#: Characters of each input value the guard's own action was given that a firing keeps as its preview (ADR-177); a longer value is marked as cut.
#: Only a display: the action received the value whole.
INPUT_PREVIEW_CHARS = 300
#: The most inputs a firing lists (an action declares at most 30, ``MAX_MAPPING``), so a firing stays small in the run's guard state.
INPUTS_LISTED = 30


def now() -> datetime:
    """The monitor's clock (one place, so a test can move it)."""
    return datetime.now(UTC)


async def sleep(seconds: float) -> None:
    """How a watch waits between its checks (one place, so a test can make it short)."""
    await asyncio.sleep(seconds)


@dataclass(frozen=True)
class GuardSettings:
    """Limits of the guards (``OPENARTIFACT_GUARD_*``)."""

    min_interval_seconds: float = 30
    max_firings: int = 20
    timeout_seconds: float = 600
    heartbeat_spacing_seconds: float = 1.0


@dataclass(frozen=True)
class Verdict:
    """What the flow does after the guards of an event: ``continue``, ``pause`` or ``abort`` (with the reason)."""

    kind: str = "continue"
    note: str = ""
    #: What the guard's own action answered when it passed (card #432): kept with the firing, never a reason to stop.
    answer: str = ""

    @property
    def stops(self) -> bool:
        return self.kind in ("pause", "abort")


CONTINUE = Verdict()


class FiringFailedError(Exception):
    """The consequence of a firing could not be carried out, and that is neither a crash nor the decision of the guard's action (an observed run
    cannot see a value its action is given, ADR-088, ADR-177): the firing is recorded as ``failed`` with this text and the flow goes on."""


@dataclass
class Firing:
    """One firing as its consequence sees it: the event it fired at (``interval`` for a watch) and what the guard's own action was given
    (:func:`inputs_shown`, filled by the engine once the inputs are bound, ADR-177)."""

    event: str
    inputs: list[dict[str, Any]] = field(default_factory=list)


def inputs_shown(declared: list[dict[str, Any]], bound: Mapping[str, Any]) -> list[dict[str, Any]]:
    """What a firing keeps of the inputs the guard's own action was given (ADR-177): for each declared input its name, its type, its length in
    characters and the first :data:`INPUT_PREVIEW_CHARS` of it, with ``cut`` when it is longer. A value that is not a text is counted as its JSON
    text; an optional input without a value has the length 0. A preview, never the value: the action got it whole."""
    shown: list[dict[str, Any]] = []
    for spec in declared[:INPUTS_LISTED]:
        name = str(spec.get("name", ""))
        value = bound.get(name)
        text = (
            ""
            if value is None
            else value
            if isinstance(value, str)
            else json.dumps(value, ensure_ascii=False)
        )
        entry: dict[str, Any] = {
            "name": name,
            "type": str(spec.get("type") or "text"),
            "length": len(text),
            "preview": text[:INPUT_PREVIEW_CHARS],
        }
        if len(text) > INPUT_PREVIEW_CHARS:
            entry["cut"] = True
        shown.append(entry)
    return shown


class Hooks(Protocol):
    """What the engine does for the monitor."""

    async def run_body(
        self,
        guard: Mapping[str, Any],
        facts: Mapping[str, Any],
        *,
        event: str = "",
        given: list[dict[str, Any]] | None = None,
    ) -> tuple[bool, str]:
        """Run the guard's own action with the facts as ``${var.guard_*}`` and its inputs bound from the place's mapping (ADR-177): (passed,
        reason). ``event`` is the event the guard fired at (at ``fail`` the inputs of the action that failed are gone, the mapping cannot read
        them); ``given`` receives what the firing shows of the bound inputs (:func:`inputs_shown`). An input that cannot be bound is a failure of
        the action (``(False, why)``), so the guard's fallback applies; :class:`FiringFailedError` ends the firing as ``failed``."""
        ...

    async def interrupt(self, verdict: Verdict) -> None:
        """Stop the run from outside the flow (an interval guard paused or aborted it)."""
        ...

    async def fired(self, firing: Mapping[str, Any], state: str) -> None:
        """Record a firing (activity entry, the run's guard state) and publish it."""
        ...

    async def persist(self, state: str) -> None:
        """Store the guard state of the run (counters) with the execution."""
        ...

    async def notify(self, guard: Mapping[str, Any]) -> str:
        """The consequence ``notify`` (ADR-145): tell the user that the guard fired, with a link to the execution. Returns ``notified``, ``dry_run``
        (a dry run tells nothing) or ``not_sent``; it never raises."""
        ...

    async def ask_user(self, guard: Mapping[str, Any], text: str) -> str:
        """The consequence ``handover`` (ADR-110): write the yes/no question ``text`` on the card with where the run goes on after an approval.
        Returns what became of it: ``asked``, ``dry_run`` (a dry run asks nothing), ``open`` (a question of this run is still unanswered),
        ``nothing_follows`` (the guard fired where nothing is left to run) or ``unsupported`` (inside a called pipeline)."""
        ...


@dataclass
class Scope:
    key: str
    type: str
    id: str
    name: str
    entered_at: datetime
    #: For a node: the name of the action it is in (a firing says "node X of action Y").
    parent: str = ""
    runs: int = 0
    passes: int = 0
    errors: int = 0
    last_status: str = "none"
    cost: float = 0.0
    active: bool = True

    @property
    def label(self) -> str:
        """How a firing names the scope."""
        if self.type == "node":
            return (
                f"node '{self.name}' of action '{self.parent}'"
                if self.parent
                else f"node '{self.name}'"
            )
        return self.name

    def dump(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "id": self.id,
            "name": self.name,
            "parent": self.parent,
            "runs": self.runs,
            "passes": self.passes,
            "errors": self.errors,
            "last_status": self.last_status,
            "entered_at": self.entered_at.isoformat(),
            "active": self.active,
        }


@dataclass
class Count:
    """A guard's own counter on one scope instance."""

    runs: int = 0
    last_fired_runs: int = 0
    last_fired_at: datetime | None = None
    holding_since: datetime | None = None
    capped: bool = False

    def dump(self) -> dict[str, Any]:
        return {
            "runs": self.runs,
            "last_fired_runs": self.last_fired_runs,
            "last_fired_at": self.last_fired_at.isoformat() if self.last_fired_at else None,
            "capped": self.capped,
        }


def due(
    steps: list[EscalationStep], count: Count, runs: int, at: datetime, entered: datetime
) -> bool:
    """Whether the escalation table lets the guard fire now: the step that applies to its next firing (the last
    whose ``from_firing`` it has reached) says every N rounds or every N seconds, counted from its last firing (or
    from the entry of the scope before the first). No step: whenever the condition holds."""
    firing = count.runs + 1
    step = next((s for s in reversed(steps) if s.from_firing <= firing), None)
    if step is None:
        return True
    if step.every_runs is not None:
        return runs - count.last_fired_runs >= step.every_runs
    since = count.last_fired_at or entered
    return (at - since).total_seconds() >= (step.every_seconds or 0)


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def describe_facts(facts: Mapping[str, Any]) -> str:
    """The facts a firing is explained by, in a few words ("round 10, 14 min without progress")."""
    parts = [f"round {facts.get('runs', 0)}"]
    for key, words in (("idle", "without progress"), ("elapsed", "in the scope")):
        seconds = facts.get(key)
        if isinstance(seconds, int | float) and seconds >= 1:
            amount = condition_text.span(seconds)
            parts.append(f"{amount} {words}")
    if facts.get("errors"):
        parts.append(f"{facts['errors']} errors")
    if facts.get("agent.repeat", 0) >= 3:
        parts.append(f"the same tool call {facts['agent.repeat']} times in a row")
    if facts.get("agent.repeat_total", 0) >= 3 and facts.get("agent.repeat_total", 0) > facts.get(
        "agent.repeat", 0
    ):
        parts.append(f"the same tool call {facts['agent.repeat_total']} times in the run")
    if facts.get("agent.tool_errors"):
        parts.append(f"{facts['agent.tool_errors']} failed tool calls")
    idle = facts.get("agent.idle")
    if isinstance(idle, int | float) and idle >= 60:
        parts.append(f"agent quiet for {round(idle / 60)} min")
    return ", ".join(parts)


@dataclass
class _Guard:
    data: dict[str, Any]
    when: GuardGroup
    steps: list[EscalationStep]

    @property
    def once(self) -> bool:
        """The guard fires only the first time in a run (its setting ``fire``)."""
        return self.data.get("fire") == "once"

    @property
    def id(self) -> str:
        return str(self.data["id"])

    @property
    def name(self) -> str:
        return str(self.data["name"])

    @property
    def trigger(self) -> dict[str, Any]:
        return dict(self.data["trigger"])


@dataclass
class Monitor:
    """The guards of one execution."""

    guards: list[dict[str, Any]]
    hooks: Hooks
    settings: GuardSettings = field(default_factory=GuardSettings)
    #: The variables of the run (``var.NAME`` facts), read when a guard evaluates.
    variables: Callable[[], Mapping[str, Any]] = dict
    #: Whether a guard is still enabled (checked live, so switching one off acts on running executions).
    enabled: Callable[[str], Awaitable[bool]] | None = None
    #: The facts about what the agents of the execution do (``agent.*``, from the telemetry), read when a guard evaluates.
    agent: Callable[[], Mapping[str, Any]] = dict
    #: The facts of the board (``lane.<id>``: the artifacts in each lane): looked up only when a condition names one.
    board: Callable[[], Awaitable[Mapping[str, Any]]] | None = None
    #: The titles of the lanes by id (a condition names a lane by its id, the user reads its title): read when a question is worded.
    lane_titles: Callable[[], Awaitable[Mapping[str, str]]] | None = None

    def __post_init__(self) -> None:
        self._guards: list[_Guard] = []
        for data in self.guards:
            try:
                self._guards.append(
                    _Guard(
                        data,
                        GuardGroup.model_validate(data["when"]),
                        [EscalationStep.model_validate(s) for s in data.get("escalation", [])],
                    )
                )
            except (ValueError, KeyError):
                logger.warning("Guard %s is not valid and does not watch", data.get("id"))
        self.scopes: dict[str, Scope] = {}
        self.counts: dict[str, Count] = {}
        #: The guards (by attachment) that have fired in this run; a guard that fires ``once`` does not fire again.
        self._fired_once: set[str] = set()
        self.firings: list[dict[str, Any]] = []
        self.progress_at = now()
        self.heartbeat: dict[str, Any] | None = None
        self._watches: dict[str, list[asyncio.Task[None]]] = {}
        self._lock = asyncio.Lock()
        self._closed = False

    @property
    def watching(self) -> bool:
        return bool(self._guards)

    # ── state ────────────────────────────────────────────────────────

    def dump(self) -> str:
        return json.dumps(
            {
                "scopes": {k: s.dump() for k, s in self.scopes.items()},
                "guards": {k: c.dump() for k, c in self.counts.items()},
                "progress_at": self.progress_at.isoformat(),
                "heartbeat": self.heartbeat,
                "firings": self.firings[-MAX_FIRINGS_KEPT:],
            }
        )

    async def _persist(self) -> None:
        if self.watching or self.heartbeat:
            await self.hooks.persist(self.dump())

    def facts(
        self, scope: Scope, guard: _Guard | None = None, at: datetime | None = None
    ) -> dict[str, Any]:
        """What a condition of a guard on ``scope`` can test, now."""
        at = at or now()
        since = max(self.progress_at, scope.entered_at)
        facts: dict[str, Any] = {
            "runs": scope.runs,
            "elapsed": int((at - scope.entered_at).total_seconds()),
            "idle": int((at - since).total_seconds()),
            "errors": scope.errors,
            "passes": scope.passes,
            "last_status": scope.last_status,
            "guard.runs": self.counts.get(self._count_key(guard, scope), Count()).runs
            if guard
            else 0,
        }
        if scope.cost:
            facts["cost"] = scope.cost
        for name, value in self.variables().items():
            number = _number(value)
            if number is not None:
                facts[f"var.{name}"] = number
        facts.update(self.agent())
        return facts

    @staticmethod
    def _count_key(guard: _Guard | None, scope: Scope) -> str:
        return f"{guard.id if guard else ''}|{scope.key}"

    def _on(self, scope: Scope) -> list[_Guard]:
        return [
            g
            for g in self._guards
            if g.data["scope_type"] == scope.type and g.data.get("scope_id") == scope.id
        ]

    def watches(self, kind: str, ident: str) -> bool:
        """Whether any guard is attached to this scope (the engine asks before it enters one of the scopes that only
        exist for their guards, so a node without a guard costs nothing)."""
        return any(
            g.data["scope_type"] == kind and g.data.get("scope_id") == ident for g in self._guards
        )

    def active(self) -> list[Scope]:
        return [s for s in self.scopes.values() if s.active]

    # ── what the engine reports ──────────────────────────────────────

    def progress(self, note: str | None = None, *, heartbeat: bool = False) -> None:
        """Something happened that counts as progress (a step, a heartbeat): the stall clock starts again."""
        self.progress_at = now()
        if heartbeat:
            count = (self.heartbeat or {}).get("count", 0) + 1
            self.heartbeat = {"at": self.progress_at.isoformat(), "note": note, "count": count}

    async def enter(
        self, kind: str, ident: str, name: str, path: str = "", parent: str = ""
    ) -> Verdict:
        """The flow enters a scope (again, for a loop back to a stage's entry action)."""
        key = f"{path}|{kind}:{ident}"
        scope = self.scopes.get(key)
        at = now()
        if scope is None or not scope.active:
            if scope is None:
                scope = self.scopes[key] = Scope(key, kind, ident, name, at, parent)
            scope.active, scope.entered_at = True, at
            self._watch(scope)
        scope.runs += 1
        verdict = await self._event(scope, "enter")
        await self._persist()
        return verdict

    async def ended(
        self, action_id: str, passed: bool, definition_id: str | None = None
    ) -> Verdict:
        """An action ended by On Pass or On Error: it, its definition and every scope around it count it; then their
        guards (the innermost first). The nodes inside it count themselves (:meth:`node_ended`)."""
        status = "pass" if passed else "error"
        touched = [
            s
            for s in self.active()
            if s.type in ("pipeline", "stage")
            or (s.type == "action" and s.id == action_id)
            or (s.type == "definition" and s.id == definition_id)
        ]
        for scope in touched:
            if passed:
                scope.passes += 1
            else:
                scope.errors += 1
            scope.last_status = status
        verdict = CONTINUE
        for scope in reversed(touched):  # the innermost first
            verdict = await self._event(scope, status)
            if verdict.stops:
                break
        await self._persist()
        return verdict

    async def node_ended(self, node_id: str, path: str, passed: bool) -> Verdict:
        """A node of an action definition ended (it passed, or it failed whatever its failure setting does with that):
        it counts it, then its guards hear it."""
        scope = self.scopes.get(f"{path}|node:{node_id}")
        if scope is None or not scope.active:
            return CONTINUE
        status = "pass" if passed else "error"
        if passed:
            scope.passes += 1
        else:
            scope.errors += 1
        scope.last_status = status
        verdict = await self._event(scope, status)
        await self._persist()
        return verdict

    def add_cost(self, cost: float) -> None:
        for scope in self.active():
            scope.cost += cost

    async def leave(self, kind: str, ident: str, path: str = "") -> Verdict:
        """The flow leaves a scope: its leave guards, then its watches end."""
        scope = self.scopes.get(f"{path}|{kind}:{ident}")
        if scope is None or not scope.active:
            return CONTINUE
        verdict = await self._event(scope, "leave")
        scope.active = False
        self._unwatch(scope)
        await self._persist()
        return verdict

    async def fail(self) -> None:
        """The run fails: the fail guards of every scope that is active (innermost first) are told; the run fails
        whatever they say."""
        for scope in reversed(self.active()):
            await self._event(scope, "fail")
        await self._persist()

    async def close(self) -> None:
        """The run is over: every watch ends."""
        self._closed = True
        for key in list(self._watches):
            for task in self._watches.pop(key):
                if task is not asyncio.current_task():
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await task

    # ── events ───────────────────────────────────────────────────────

    async def _event(self, scope: Scope, event: str) -> Verdict:
        for guard in self._on(scope):
            trigger = guard.trigger
            if trigger.get("type") != "event" or event not in trigger.get("events", []):
                continue
            verdict = await self._consider(guard, scope, event)
            if verdict.stops:
                return verdict
        return CONTINUE

    async def _consider(self, guard: _Guard, scope: Scope, event: str) -> Verdict:
        """Fire the guard if its condition holds and it is due; fail open. The counters are decided under a lock,
        the consequence runs outside it (an interval guard's action does not hold up the flow's events)."""
        async with self._lock:
            facts = await self._decide(guard, scope, event)
        if facts is None:
            return CONTINUE
        return await self._dispatch(guard, scope, event, facts)

    async def _decide(self, guard: _Guard, scope: Scope, event: str) -> dict[str, Any] | None:
        """The facts if the guard fires now (its counter already counts it), else ``None``."""
        at = now()
        count = self.counts.setdefault(self._count_key(guard, scope), Count())
        try:
            facts = self.facts(scope, guard, at)
            if self.board is not None and any(
                f.startswith("lane.") for f in tree.fields_of(guard.when)
            ):
                facts.update(await self.board())
            if not tree.evaluate(guard.when, facts):
                count.holding_since = None
                return None
            trigger = guard.trigger
            if trigger.get("type") == "interval":
                count.holding_since = count.holding_since or at
                if (at - count.holding_since).total_seconds() < trigger.get("for_seconds", 0):
                    return None
                cooldown = trigger.get("cooldown_seconds", 0)
                if count.last_fired_at and (at - count.last_fired_at).total_seconds() < cooldown:
                    return None
            if not due(guard.steps, count, scope.runs, at, scope.entered_at):
                return None
            if self.enabled is not None and not await self.enabled(guard.id):
                return None
            if guard.once and guard.id in self._fired_once:
                return None
            if count.runs >= self.settings.max_firings:
                if not count.capped:
                    count.capped = True
                    cap = f"the cap of {self.settings.max_firings} firings per scope and run is reached"
                    await self._record(guard, scope, event, facts, "capped", cap)
                return None
        except Exception as error:  # a guard that cannot be evaluated never stops the run
            logger.exception("Guard %s could not be evaluated", guard.id)
            await self._record(
                guard, scope, event, {}, "failed", f"{type(error).__name__}: {error}"
            )
            return None
        count.runs += 1
        self._fired_once.add(guard.id)
        count.last_fired_runs, count.last_fired_at = scope.runs, at
        facts["guard.runs"] = count.runs
        return facts

    async def _dispatch(
        self, guard: _Guard, scope: Scope, event: str, facts: dict[str, Any]
    ) -> Verdict:
        """Carry out the consequence: the one place they are dispatched (``CONSEQUENCES``)."""
        consequence = str(guard.data["consequence"])
        reason = f"{guard.name} fired at {scope.label}: {describe_facts(facts)}"
        handler = CONSEQUENCES.get(consequence)
        if handler is None:  # declared but not built: never stops the run
            await self._record(guard, scope, event, facts, "unavailable", consequence)
            return CONTINUE
        firing = Firing(event)
        try:
            async with asyncio.timeout(self.settings.timeout_seconds):
                verdict, body = await handler(self, guard, facts, reason, firing)
        except TimeoutError:
            await self._record(
                guard,
                scope,
                event,
                facts,
                "failed",
                f"no answer within {self.settings.timeout_seconds:g} s; the flow went on",
                inputs=firing.inputs,
            )
            return CONTINUE
        except FiringFailedError as error:  # no crash: said as it is, the flow goes on
            await self._record(
                guard, scope, event, facts, "failed", str(error), inputs=firing.inputs
            )
            return CONTINUE
        except Exception as error:
            logger.exception("Guard %s failed", guard.id)
            await self._record(
                guard,
                scope,
                event,
                facts,
                "failed",
                f"{type(error).__name__}: {error}",
                inputs=firing.inputs,
            )
            return CONTINUE
        await self._record(
            guard, scope, event, facts, verdict.kind, body, verdict=verdict, inputs=firing.inputs
        )
        return verdict

    async def _record(
        self,
        guard: _Guard,
        scope: Scope,
        event: str,
        facts: Mapping[str, Any],
        outcome: str,
        detail: str | None,
        *,
        verdict: Verdict | None = None,
        inputs: list[dict[str, Any]] | None = None,
    ) -> None:
        firing = {
            "at": now().isoformat(),
            "guard_id": guard.id,
            "guard": guard.name,
            #: the published version the run froze (``None``: a run frozen before versions existed, ADR-081)
            "guard_version": guard.data.get("version"),
            "scope_type": scope.type,
            "scope_id": scope.id,
            "scope_name": scope.name,
            "scope_label": scope.label,
            "scope_parent": scope.parent,
            "trigger": guard.trigger.get("type"),
            "event": event,
            "consequence": guard.data["consequence"],
            "outcome": outcome,
            "facts": dict(facts),
            "summary": describe_facts(facts) if facts else "",
            "detail": (detail or "")[:SHORT_REASON] or None,
        }
        if (
            verdict is not None and verdict.answer
        ):  # the text of an action that passed (card #432); a failure keeps its detail only
            firing["reason"] = verdict.answer[:REASON_KEPT]
            if len(verdict.answer) > REASON_KEPT:
                firing["reason_cut"] = True
        # what the guard's own action was given (ADR-177): names, types, lengths and previews
        if inputs:
            firing["inputs"] = list(inputs)
        self.firings.append(firing)
        try:
            await self.hooks.fired(firing, self.dump())
        except Exception:  # recording must not stop the run either
            logger.exception("Guard firing of %s could not be recorded", guard.id)

    # ── interval watches ─────────────────────────────────────────────

    def _watch(self, scope: Scope) -> None:
        tasks = []
        for guard in self._on(scope):
            if guard.trigger.get("type") == "interval":
                tasks.append(asyncio.create_task(self._poll(guard, scope)))
        if tasks:
            self._watches[scope.key] = tasks

    def _unwatch(self, scope: Scope) -> None:
        for task in self._watches.pop(scope.key, []):
            if task is not asyncio.current_task():
                task.cancel()

    async def _poll(self, guard: _Guard, scope: Scope) -> None:
        every = max(
            float(guard.trigger.get("every_seconds", 0)), self.settings.min_interval_seconds
        )
        while scope.active and not self._closed:
            await sleep(every)
            if not scope.active or self._closed:
                return
            verdict = await self._consider(guard, scope, "interval")
            if verdict.stops:
                await self.hooks.interrupt(verdict)
                return


async def _pause(
    monitor: Monitor, guard: _Guard, facts: Mapping[str, Any], reason: str, firing: Firing
) -> tuple[Verdict, str | None]:
    return Verdict("pause", f"Paused by guard {reason}"), None


async def _abort(
    monitor: Monitor, guard: _Guard, facts: Mapping[str, Any], reason: str, firing: Firing
) -> tuple[Verdict, str | None]:
    return Verdict("abort", f"Aborted by guard {reason}"), None


async def _continue(
    monitor: Monitor, guard: _Guard, facts: Mapping[str, Any], reason: str, firing: Firing
) -> tuple[Verdict, str | None]:
    return CONTINUE, None


async def _run_action(
    monitor: Monitor, guard: _Guard, facts: Mapping[str, Any], reason: str, firing: Firing
) -> tuple[Verdict, str | None]:
    """The guard's own action: reaching its Output by On Pass continues; anything else does the fallback, and so does an input the place's
    mapping cannot fill (ADR-177 §4.4: a guard that should stop a runaway run is not silenced by a missing value). A crash of the action is
    no decision: it is fail open (``_dispatch``, ADR-060 §2.7)."""
    passed, detail = await monitor.hooks.run_body(
        guard.data, facts, event=firing.event, given=firing.inputs
    )
    if passed:
        return Verdict(answer=detail), f"its action passed{': ' + detail if detail else ''}"
    fallback = str(guard.data.get("fallback") or "pause")
    verdict, _ = await CONSEQUENCES[fallback](monitor, guard, facts, reason, firing)
    return verdict, f"its action failed{': ' + detail if detail else ''}; {fallback}"


async def _notify(
    monitor: Monitor, guard: _Guard, facts: Mapping[str, Any], reason: str, firing: Firing
) -> tuple[Verdict, str | None]:
    """Tell the user that the guard fired (ADR-145). It only records and tells: the run goes on; a guard that cannot tell does not stop it."""
    told = await monitor.hooks.notify(guard.data)
    return CONTINUE, {NOTIFIED: NOTIFIED, "dry_run": "would notify (dry run)"}.get(
        told, "could not notify"
    )


async def _handover(
    monitor: Monitor, guard: _Guard, facts: Mapping[str, Any], reason: str, firing: Firing
) -> tuple[Verdict, str | None]:
    """Ask the user whether to go on (ADR-110): the run is paused as ``pause`` does, and a yes/no question stands on the card, worded from
    the facts that made the guard fire. No action, no logic: the guard only asks. Where the run cannot be taken up again after an approval
    (nothing follows, or it is inside a called pipeline) it does what the position allows and says so."""
    where = reason.partition(" fired at ")[2] or reason
    place, _, now_facts = where.rpartition(
        ": "
    )  # the label of the scope, then the facts (``describe_facts`` has no colon)
    titles = await monitor.lane_titles() if monitor.lane_titles is not None else {}
    why = condition_text.describe(guard.when, facts, titles)
    text = (
        f'Guard "{guard.name}" stopped the run at {place}: {why}. Now: {now_facts}. Go on?'
        if why and place
        else f'Guard "{guard.name}" stopped the run at {where}. Go on?'
    )
    asked = await monitor.hooks.ask_user(guard.data, text)
    if asked == "nothing_follows":
        return CONTINUE, "nothing follows here: there is nothing to ask about"
    if asked == "unsupported":
        return (
            Verdict("pause", f"Paused by guard {reason}"),
            "inside a called pipeline the run cannot go on after an answer: paused without a question",
        )
    if asked == "dry_run":
        return Verdict(
            "pause", f"Paused by guard {reason} (dry run: would have asked the user)"
        ), "would ask the user"
    detail = "a question of this run is still open" if asked == "open" else "asked the user"
    return Verdict("pause", f"Stopped by guard {reason}: waiting for your answer"), detail


#: What a consequence does (the ones ``rules/catalog.py`` declares for a guard).
CONSEQUENCES: dict[
    str,
    Callable[
        [Monitor, _Guard, Mapping[str, Any], str, Firing], Awaitable[tuple[Verdict, str | None]]
    ],
] = {
    "pause": _pause,
    "abort": _abort,
    "continue": _continue,
    "run_action": _run_action,
    "handover": _handover,
    "notify": _notify,
}
