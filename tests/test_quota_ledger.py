"""The weighted quota, stage 2 (ADR-128, card #365 step B): the kind of an action, the ledger of what is held, the numbers in a note.

Pure code, no engine and no database. The examples of ``test_quota.py`` stay as they are.
"""

from __future__ import annotations

from decimal import Decimal

from openartifact.engine import quota
from openartifact.engine.quota import CLAUDE_CODE, INTERNAL, OPENCODE

W = quota.DEFAULT_WEIGHTS
ACTION = {"id": "act", "kind": "action", "definition_id": "d1"}


def _agent(runtime: str | None = None, **more: object) -> dict[str, object]:
    frozen: dict[str, object] = {"id": "a1", "name": "Coder", **more}
    if runtime is not None:
        frozen["runtime"] = runtime
    return {"kind": "agent", "id": "n", "agent": frozen}


def _snapshot(*nodes: dict[str, object]) -> dict[str, object]:
    return {"definitions": {"d1": {"nodes": [{"kind": "timer", "id": "t"}, *nodes]}}}


def test_the_kind_of_an_agent_node_is_the_runtime_that_applies_after_the_nodes_override() -> None:
    # ``frozen["runtime"]`` is the agent's own runtime already merged with the override of the node (agents/freeze.py)
    assert quota.kinds_of_action(_snapshot(_agent("claude_code")), ACTION) == {CLAUDE_CODE}
    assert quota.kinds_of_action(_snapshot(_agent("opencode")), ACTION) == {OPENCODE}
    assert quota.kinds_of_action(_snapshot(_agent("internal")), ACTION) == {INTERNAL}
    assert quota.kinds_of_action(_snapshot(_agent(None)), ACTION) == {
        INTERNAL
    }  # not set is internal


def test_an_action_without_an_agent_has_no_kind_and_so_no_weight() -> None:
    assert quota.kinds_of_action(_snapshot(), ACTION) == set()
    assert quota.kinds_of_action(_snapshot(), {"id": "empty", "definition_id": None}) == set()
    assert quota.kinds_of_action({"definitions": {}}, ACTION) == set()  # an unknown definition


def test_an_agent_that_fails_before_any_request_takes_no_place() -> None:
    broken = _agent("claude_code", error="The agent is not published")
    assert quota.kinds_of_action(_snapshot(broken), ACTION) == set()
    assert quota.kinds_of_action(_snapshot({"kind": "agent", "id": "n"}), ACTION) == set()


def test_several_agents_in_one_action_give_the_kind_with_the_greatest_weight() -> None:
    both = _snapshot(_agent("internal"), _agent("opencode"), _agent("internal"))
    kinds = quota.kinds_of_action(both, ACTION)
    assert kinds == {INTERNAL, OPENCODE}
    assert quota.heaviest(kinds, W) == OPENCODE
    assert quota.heaviest(kinds, {**W, INTERNAL: Decimal("5")}) == INTERNAL
    assert quota.heaviest(set(), W) is None


def test_a_weight_of_zero_holds_no_place() -> None:
    assert quota.weight_of(INTERNAL, {**W, INTERNAL: Decimal("0")}) == Decimal("0")
    ledger = quota.Ledger()
    assert ledger.reserve("t", "a", INTERNAL, Decimal("0"), Decimal("1")) is True
    assert ledger.used() == Decimal("0")


def test_the_ledger_holds_what_fits_and_refuses_what_does_not_without_changing() -> None:
    ledger = quota.Ledger()
    two = Decimal("2")
    assert ledger.reserve("m", "a1", OPENCODE, Decimal("0.75"), two)
    for name in ("l1", "l2", "l3", "l4"):
        assert ledger.reserve(name, "a1", INTERNAL, Decimal("0.25"), two)
    assert ledger.used() == Decimal("1.75")  # the owner's example
    assert not ledger.reserve("c", "a1", CLAUDE_CODE, Decimal("0.75"), two)  # a Claude is not free
    assert ledger.used() == Decimal("1.75") and not ledger.holds("c", "a1")
    assert ledger.release("l1") and ledger.used() == Decimal("1.5")
    assert not ledger.reserve(
        "c", "a1", CLAUDE_CODE, Decimal("0.75"), two
    )  # 2.25: one internal is not enough
    assert ledger.release("m")  # the OpenCode ends
    assert ledger.reserve(
        "c", "a1", CLAUDE_CODE, Decimal("0.75"), two
    )  # 0.75 of three internal + 0.75 = 1.5 fits
    assert ledger.used() == Decimal("1.5")
    assert ledger.reserve("x", "a1", INTERNAL, Decimal("0.5"), two)  # to the quota exactly
    assert not ledger.reserve("y", "a1", INTERNAL, Decimal("0.01"), two)


def test_the_ledger_gives_the_last_place_to_one_of_two_that_ask_in_a_row() -> None:
    ledger = quota.Ledger()
    one = Decimal("1")
    results = [ledger.reserve(k, "a", CLAUDE_CODE, Decimal("0.75"), one) for k in ("x", "y")]
    assert results == [True, False]
    assert ledger.used() == Decimal("0.75")


def test_the_ledger_knows_the_action_a_hold_is_for_and_forgets_it_with_the_release() -> None:
    ledger = quota.Ledger()
    ledger.reserve("t", "a1", INTERNAL, Decimal("0.2"), None)
    assert ledger.holds("t", "a1") and not ledger.holds("t", "a2")
    assert ledger.release("t") is True and ledger.release("t") is False
    ledger.reserve("t", "a1", INTERNAL, Decimal("0.2"), None)
    ledger.clear()
    assert ledger.used() == Decimal("0")


def test_a_weight_more_than_the_whole_quota_never_fits_even_on_an_empty_ledger() -> None:
    ledger = quota.Ledger()
    assert not ledger.reserve("t", "a", CLAUDE_CODE, Decimal("3"), Decimal("2"))
    assert not ledger.fits(Decimal("3"), Decimal("2"))
    assert ledger.fits(Decimal("3"), None) and ledger.fits(
        Decimal("3"), Decimal("0")
    )  # no quota: all fit


def test_numbers_are_shown_without_trailing_zeros() -> None:
    shown = [quota.show(Decimal(v)) for v in ("1.00", "0.75", "0.9", "2", "0.20", "12.50")]
    assert shown == ["1", "0.75", "0.9", "2", "0.2", "12.5"]
