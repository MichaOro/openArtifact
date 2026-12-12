"""The guards of one execution (ADR-060), without an engine: counters, escalation, for/cooldown, the cap, fail open."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest

from openartifact.guards import monitor as monitor_module
from openartifact.guards.monitor import Count, GuardSettings, Monitor, Verdict, due
from openartifact.guards.schemas import EscalationStep


def _guard(
    *,
    events: list[str] | None = None,
    interval: dict[str, Any] | None = None,
    when: list[dict[str, Any]] | None = None,
    consequence: str = "continue",
    escalation: list[dict[str, Any]] | None = None,
    scope: tuple[str, str] = ("stage", "S"),
    fallback: str = "pause",
    ident: str = "g1",
) -> dict[str, Any]:
    trigger = {"type": "interval", **interval} if interval else {"type": "event", "events": events}
    return {
        "id": ident,
        "name": "Round guard",
        "scope_type": scope[0],
        "scope_id": scope[1],
        "trigger": trigger,
        "when": {"type": "group", "mode": "all", "items": when or [_at_least("runs", 1)]},
        "consequence": consequence,
        "fallback": fallback,
        "escalation": escalation or [],
        "definition_id": "body",
    }


def _at_least(field: str, value: int) -> dict[str, Any]:
    return {"type": "condition", "field": field, "op": "at_least", "value": value}


class Hooks:
    def __init__(self, body: Any = None) -> None:
        self.firings: list[dict[str, Any]] = []
        self.states: list[str] = []
        self.interrupted: list[Verdict] = []
        self.body = body
        #: What ``ask_user`` answers (the engine's hook says what became of the question) and the texts it was given.
        self.asked = "asked"
        self.questions: list[str] = []
        #: What ``notify`` answers (the engine's hook says whether the user was told) and the guards it was called for.
        self.told = "notified"
        self.notified: list[str] = []

    async def run_body(
        self,
        guard: Mapping[str, Any],
        facts: Mapping[str, Any],
        *,
        event: str = "",
        given: list[dict[str, Any]] | None = None,
    ) -> tuple[bool, str]:
        return cast(tuple[bool, str], await self.body(facts))

    async def interrupt(self, verdict: Verdict) -> None:
        self.interrupted.append(verdict)

    async def fired(self, firing: Mapping[str, Any], state: str) -> None:
        self.firings.append(dict(firing))

    async def persist(self, state: str) -> None:
        self.states.append(state)

    async def ask_user(self, guard: Mapping[str, Any], text: str) -> str:
        self.questions.append(text)
        return self.asked

    async def notify(self, guard: Mapping[str, Any]) -> str:
        self.notified.append(str(guard["name"]))
        return self.told


class Clock:
    def __init__(self) -> None:
        self.at = datetime(2026, 11, 24, 12, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.at

    def tick(self, seconds: float) -> None:
        self.at += timedelta(seconds=seconds)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    fake = Clock()
    monkeypatch.setattr(monitor_module, "now", fake)
    return fake


async def _rounds(monitor: Monitor, n: int) -> list[int]:
    """Enter stage S n times (a loop back to its entry action); the rounds a guard fired at."""
    fired_at = []
    for round_ in range(1, n + 1):
        before = len(monitor.firings)
        await monitor.enter("stage", "S", "Stage")
        if len(monitor.firings) > before:
            fired_at.append(round_)
    return fired_at


def test_the_escalation_table_fires_at_round_5_and_then_every_3_rounds() -> None:
    steps = [
        {"from_firing": 1, "every_runs": 5},
        {"from_firing": 2, "every_runs": 3},
    ]
    monitor = Monitor([_guard(events=["enter"], escalation=steps)], Hooks())
    assert asyncio.run(_rounds(monitor, 12)) == [5, 8, 11]
    assert [f["facts"]["guard.runs"] for f in monitor.firings] == [1, 2, 3]
    assert monitor.firings[0]["summary"].startswith("round 5")


def test_a_step_in_seconds_counts_from_the_last_firing(clock: Clock) -> None:
    steps = [EscalationStep(from_firing=1, every_seconds=60)]
    entered = clock()
    count = Count()
    assert not due(steps, count, 1, entered + timedelta(seconds=59), entered)
    assert due(steps, count, 1, entered + timedelta(seconds=60), entered)
    count.runs, count.last_fired_at = 1, entered + timedelta(seconds=60)
    assert not due(steps, count, 9, entered + timedelta(seconds=100), entered)


def test_counters_are_never_reset_and_are_persisted_per_scope_and_guard() -> None:
    hooks = Hooks()
    monitor = Monitor([_guard(events=["error"])], hooks)

    async def go() -> None:
        await monitor.enter("pipeline", "P", "Pipeline")
        for passed in (True, False, False):
            await monitor.enter("stage", "S", "Stage")
            await monitor.enter("action", "A", "Action")
            await monitor.ended("A", passed)
            await monitor.leave("action", "A")
        await monitor.leave("stage", "S")

    asyncio.run(go())
    state = json.loads(hooks.states[-1])
    stage = state["scopes"]["|stage:S"]
    assert (stage["runs"], stage["passes"], stage["errors"], stage["active"]) == (3, 1, 2, False)
    assert state["scopes"]["|pipeline:P"]["errors"] == 2  # the pipeline counts what its actions did
    assert state["scopes"]["|action:A"]["runs"] == 3
    assert state["guards"]["g1||stage:S"]["runs"] == 2  # fired on each error


def test_pause_and_abort_are_verdicts_with_the_reason_and_continue_is_none() -> None:
    for consequence, kind in (("pause", "pause"), ("abort", "abort"), ("continue", "continue")):
        monitor = Monitor([_guard(events=["enter"], consequence=consequence)], Hooks())
        verdict = asyncio.run(monitor.enter("stage", "S", "Stage"))
        assert verdict.kind == kind
        if kind != "continue":
            assert "Round guard fired at Stage: round 1" in verdict.note


@pytest.mark.parametrize(
    ("asked", "kind", "note", "detail"),
    [
        (
            "asked",
            "pause",
            "Stopped by guard Round guard fired at Stage: round 1",
            "asked the user",
        ),
        ("open", "pause", "Stopped by guard Round guard fired at Stage: round 1", "still open"),
        ("dry_run", "pause", "would have asked the user", "would ask the user"),
        (
            "unsupported",
            "pause",
            "Paused by guard Round guard fired at Stage: round 1",
            "called pipeline",
        ),
        ("nothing_follows", "continue", "", "nothing follows here"),
    ],
)
def test_the_handover_pauses_and_asks_in_the_words_of_the_condition_and_says_what_became_of_it(
    asked: str, kind: str, note: str, detail: str
) -> None:
    """ADR-110: the consequence pauses like ``pause`` and asks the user; the question names the condition that held and its limit (the owner's
    decision of 2026-11-28: "ein generischer Text, der sich ergibt aus der Bedingung, welche für diesen Zustand geführt hat"; before it named
    only the facts: "round 1"); where nothing follows there is nothing to ask and the run goes on; the firing says which of these happened."""
    hooks = Hooks()
    hooks.asked, hooks.questions = asked, []
    monitor = Monitor([_guard(events=["enter"], consequence="handover")], hooks)
    verdict = asyncio.run(monitor.enter("stage", "S", "Stage"))
    assert verdict.kind == kind and note in verdict.note
    assert hooks.questions == [
        'Guard "Round guard" stopped the run at Stage: Rounds of the scope is 1 (limit: at least 1). Now: round 1. Go on?'
    ]
    assert detail in monitor.firings[0]["detail"]


def test_the_guards_action_continues_on_pass_and_does_the_fallback_on_error() -> None:
    async def body(facts: Mapping[str, Any]) -> tuple[bool, str]:
        return facts["guard.runs"] < 2, "judged"

    monitor = Monitor(
        [_guard(events=["enter"], consequence="run_action", fallback="abort")], Hooks(body)
    )
    first = asyncio.run(monitor.enter("stage", "S", "Stage"))
    second = asyncio.run(monitor.enter("stage", "S", "Stage"))
    assert (first.kind, second.kind) == ("continue", "abort")
    assert monitor.firings[1]["detail"] == "its action failed: judged; abort"


def test_a_guard_that_raises_or_does_not_answer_fails_open_and_is_recorded() -> None:
    async def broken(facts: Mapping[str, Any]) -> tuple[bool, str]:
        raise RuntimeError("the body blew up")

    async def slow(facts: Mapping[str, Any]) -> tuple[bool, str]:
        await asyncio.sleep(5)
        return False, ""

    for body, reason in (
        (broken, "RuntimeError: the body blew up"),
        (slow, "no answer within 0.05 s"),
    ):
        settings = GuardSettings(timeout_seconds=0.05)
        monitor = Monitor(
            [_guard(events=["enter"], consequence="run_action")], Hooks(body), settings
        )
        verdict = asyncio.run(monitor.enter("stage", "S", "Stage"))
        assert verdict.kind == "continue"  # the flow goes on
        assert monitor.firings[-1]["outcome"] == "failed"
        assert reason in monitor.firings[-1]["detail"]


def test_the_cap_stops_a_guard_from_firing_and_says_so_once() -> None:
    monitor = Monitor([_guard(events=["enter"])], Hooks(), GuardSettings(max_firings=3))
    assert asyncio.run(_rounds(monitor, 10)) == [1, 2, 3, 4]  # the 4th round records the cap, once
    assert [f["outcome"] for f in monitor.firings] == ["continue"] * 3 + ["capped"]
    assert "cap of 3 firings" in monitor.firings[-1]["detail"]


def test_a_switched_off_guard_does_not_fire_and_an_unavailable_consequence_never_stops() -> None:
    async def off(guard_id: str) -> bool:
        return False

    monitor = Monitor([_guard(events=["enter"], consequence="pause")], Hooks(), enabled=off)
    assert asyncio.run(_rounds(monitor, 3)) == []
    unbuilt = Monitor([_guard(events=["enter"], consequence="teleport")], Hooks())
    assert asyncio.run(unbuilt.enter("stage", "S", "Stage")).kind == "continue"
    assert unbuilt.firings[0]["outcome"] == "unavailable"


@pytest.mark.parametrize(
    ("answer", "detail"),
    [
        ("notified", "notified"),
        ("dry_run", "would notify (dry run)"),
        ("not_sent", "could not notify"),
    ],
)
def test_the_consequence_notify_asks_the_hook_to_tell_and_never_stops_the_run(
    answer: str, detail: str
) -> None:
    hooks = Hooks()
    hooks.told = answer
    monitor = Monitor([_guard(events=["enter"], consequence="notify")], hooks)
    assert asyncio.run(monitor.enter("stage", "S", "Stage")).kind == "continue"
    assert len(hooks.notified) == 1
    assert [(f["consequence"], f["outcome"], f["detail"]) for f in monitor.firings] == [
        ("notify", "continue", detail)
    ]


def test_facts_include_numeric_result_fields_and_a_missing_one_never_fires() -> None:
    when = [{"type": "condition", "field": "var.gain", "op": "below", "value": 0.05}]
    variables = {"gain": "0.01", "label": "text"}
    monitor = Monitor([_guard(events=["enter"], when=when)], Hooks(), variables=lambda: variables)
    asyncio.run(monitor.enter("stage", "S", "Stage"))
    assert monitor.firings[0]["facts"]["var.gain"] == 0.01
    assert "var.label" not in monitor.firings[0]["facts"]
    variables.clear()
    assert asyncio.run(_rounds(monitor, 2)) == []


def test_an_interval_guard_fires_after_for_respects_cooldown_and_interrupts(
    clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_sleep = asyncio.sleep
    monkeypatch.setattr(monitor_module, "sleep", lambda seconds: real_sleep(0.01))

    async def watch(consequence: str) -> Hooks:
        trigger = {"every_seconds": 1, "for_seconds": 2, "cooldown_seconds": 100}
        guard = _guard(interval=trigger, when=[_at_least("idle", 1)], consequence=consequence)
        hooks = Hooks()
        monitor = Monitor([guard], hooks, GuardSettings(min_interval_seconds=1))
        await monitor.enter("stage", "S", "Stage")
        for _ in range(8):  # each check sees one more second without progress
            clock.tick(1)
            await real_sleep(0.04)
        await monitor.close()
        return hooks

    recorded = asyncio.run(watch("continue"))
    assert len(recorded.firings) == 1  # held for 2 s, then the cooldown keeps it quiet
    assert recorded.firings[0]["facts"]["idle"] >= 3  # first held at 1 s, fired 2 s later
    assert recorded.interrupted == []
    aborted = asyncio.run(watch("abort"))
    assert [v.kind for v in aborted.interrupted] == ["abort"]


def test_progress_and_a_heartbeat_restart_the_stall_clock(clock: Clock) -> None:
    monitor = Monitor([], Hooks())
    asyncio.run(monitor.enter("stage", "S", "Stage"))
    clock.tick(50)
    scope = monitor.scopes["|stage:S"]
    assert monitor.facts(scope)["idle"] == 50
    monitor.progress("still thinking", heartbeat=True)
    clock.tick(5)
    assert monitor.facts(scope)["idle"] == 5
    assert monitor.heartbeat == {
        "at": (clock() - timedelta(seconds=5)).isoformat(),
        "note": "still thinking",
        "count": 1,
    }


def test_a_firing_names_the_version_the_run_froze_and_none_for_a_run_frozen_before_versions() -> (
    None
):
    frozen = {**_guard(events=["enter"], ident="g1"), "version": 3}
    old = _guard(events=["enter"], ident="g2")  # a snapshot from before ADR-081 has no "version"
    monitor = Monitor([frozen, old], Hooks())
    asyncio.run(_rounds(monitor, 1))
    assert {f["guard_id"]: f["guard_version"] for f in monitor.firings} == {"g1": 3, "g2": None}


# ── the words of the question (ADR-110): the condition that held, with its limit ──────────────────────────


def _question(when: list[dict[str, Any]], rounds: int = 1) -> str:
    hooks = Hooks()
    monitor = Monitor([_guard(events=["enter"], consequence="handover", when=when)], hooks)
    for _ in range(rounds):
        asyncio.run(monitor.enter("stage", "S", "Stage"))
    return hooks.questions[-1]


def test_the_question_names_the_limit_of_the_condition_that_held() -> None:
    text = _question([_at_least("runs", 3)], rounds=3)
    assert "Rounds of the scope is 3 (limit: at least 3)" in text


def test_two_conditions_that_hold_are_both_named_and_one_that_does_not_is_left_out() -> None:
    held = [
        _at_least("runs", 1),
        {"type": "condition", "field": "errors", "op": "at_least", "value": 0},
    ]
    both = _question(held)
    assert (
        "Rounds of the scope is 1 (limit: at least 1); Errors (On Error) is 0 (limit: at least 0)"
        in both
    )
    group = {
        "type": "group",
        "mode": "any",
        "items": [_at_least("runs", 1), _at_least("errors", 5)],
    }
    assert "Errors" not in _question([group]), (
        "an 'any' group names what holds, not what is only possible"
    )


def test_a_long_condition_names_three_and_says_how_many_more() -> None:
    many = [_at_least("runs", 1), _at_least("errors", 0), _at_least("passes", 0)]
    many += [_at_least("agent.turns", 0), _at_least("agent.tool_calls", 0)]
    guard = _guard(events=["enter"], consequence="handover", when=many)
    hooks = Hooks()
    monitor = Monitor([guard], hooks)
    monitor.agent = lambda: {"agent.turns": 1, "agent.tool_calls": 1}
    asyncio.run(monitor.enter("stage", "S", "Stage"))
    text = hooks.questions[0]
    assert text.count("(limit:") == 3 and "and 2 more" in text


def test_a_duration_is_told_in_minutes_and_a_field_for_many_says_which() -> None:
    held = [
        {"type": "condition", "field": "elapsed", "op": "at_least", "value": 0},
        {"type": "condition", "field": "var.score", "op": "below", "value": 5},
    ]
    guard = _guard(events=["enter"], consequence="handover", when=held)
    hooks = Hooks()
    monitor = Monitor([guard], hooks, variables=lambda: {"score": 2})
    asyncio.run(monitor.enter("stage", "S", "Stage"))
    assert "Time in the scope is 0 s (limit: at least 0 s)" in hooks.questions[0]
    assert "Result field score is 2 (limit: below 5)" in hooks.questions[0]


# ── a guard that fires only the first time (ADR-110 addendum: the setting ``fire``) ───────────────────────


def _fired_rounds(fire: str | None, rounds: int = 4) -> list[int]:
    data = _guard(events=["enter"], consequence="continue")
    if fire is not None:
        data["fire"] = fire
    return asyncio.run(_rounds(Monitor([data], Hooks()), rounds))


def test_a_guard_without_the_setting_fires_every_time_as_before() -> None:
    assert _fired_rounds(None) == [1, 2, 3, 4]
    assert _fired_rounds("every") == [1, 2, 3, 4]


def test_a_guard_that_fires_once_fires_the_first_time_and_never_again_in_the_run() -> None:
    assert _fired_rounds("once") == [1]


# ── the text of an answer that passed (card #432) ────────────────────


def _action_monitor(answer: str, *, passed: bool = True) -> tuple[Monitor, Hooks]:
    async def body(facts: Mapping[str, Any]) -> tuple[bool, str]:
        return passed, answer

    hooks = Hooks(body)
    return Monitor([_guard(events=["enter"], consequence="run_action")], hooks), hooks


def test_the_text_of_a_pass_is_kept_with_the_firing_in_order() -> None:
    answers = iter(["I need more information", "still not enough", "done"])

    async def body(facts: Mapping[str, Any]) -> tuple[bool, str]:
        return True, next(answers)

    hooks = Hooks(body)
    monitor = Monitor([_guard(events=["enter"], consequence="run_action")], hooks)
    for _ in range(3):
        asyncio.run(monitor.enter("stage", "S", "Stage"))
    assert [f["reason"] for f in monitor.firings] == [
        "I need more information",
        "still not enough",
        "done",
    ]
    assert [f["reason"] for f in hooks.firings] == [f["reason"] for f in monitor.firings]
    assert all("reason_cut" not in f for f in monitor.firings)
    assert monitor.firings[0]["detail"] == "its action passed: I need more information"
    assert [f["reason"] for f in json.loads(monitor.dump())["firings"]][-1] == "done"


def test_a_text_over_the_limit_is_cut_and_says_so() -> None:
    monitor, _ = _action_monitor("a" * (monitor_module.REASON_KEPT + 50))
    asyncio.run(monitor.enter("stage", "S", "Stage"))
    firing = monitor.firings[0]
    assert firing["reason"] == "a" * monitor_module.REASON_KEPT
    assert firing["reason_cut"] is True
    assert len(firing["detail"]) == monitor_module.SHORT_REASON


def test_a_pass_without_text_has_no_reason() -> None:
    monitor, _ = _action_monitor("")
    asyncio.run(monitor.enter("stage", "S", "Stage"))
    assert "reason" not in monitor.firings[0] and "reason_cut" not in monitor.firings[0]
    assert monitor.firings[0]["detail"] == "its action passed"


def test_a_failed_action_keeps_its_detail_and_has_no_reason() -> None:
    monitor, _ = _action_monitor("judged", passed=False)
    verdict = asyncio.run(monitor.enter("stage", "S", "Stage"))
    assert verdict.kind == "pause"
    assert monitor.firings[0]["detail"] == "its action failed: judged; pause"
    assert "reason" not in monitor.firings[0]


def test_the_firings_kept_stay_the_last_100_with_their_texts() -> None:
    async def body(facts: Mapping[str, Any]) -> tuple[bool, str]:
        return True, f"answer {facts['guard.runs']}"

    monitor = Monitor(
        [_guard(events=["enter"], consequence="run_action")],
        Hooks(body),
        settings=GuardSettings(max_firings=1000),
    )
    for _ in range(105):
        asyncio.run(monitor.enter("stage", "S", "Stage"))
    kept = json.loads(monitor.dump())["firings"]
    assert len(kept) == monitor_module.MAX_FIRINGS_KEPT
    assert kept[0]["reason"] == "answer 6" and kept[-1]["reason"] == "answer 105"
