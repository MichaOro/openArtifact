"""The weighted quota, its weights and what the running actions hold: ``QuotaGate`` works without an engine.

Part of the tests of who owns which state of the run engine: each state that mirrors the database has one owner, and ``RunEngine`` reaches it
only through that owner."""

from __future__ import annotations

import ast
import inspect
import sys
from collections.abc import Generator
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import quota
from tests.engine_owner_support import (
    HEADERS,
    TOKEN,
    _agent_snapshot,
    _engine,
    _quota_settings,
)


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


def test_the_quota_gate_alone_starts_off_with_the_default_weights_and_holds_nothing() -> None:
    gate = quota.QuotaGate()
    assert gate.total is None
    assert gate.on() is False
    assert gate.weights == {
        quota.CLAUDE_CODE: Decimal("1.0"),
        quota.OPENCODE: Decimal("0.9"),
        quota.INTERNAL: Decimal("0.2"),
    }
    assert (
        gate.weights is not quota.DEFAULT_WEIGHTS
    )  # its own copy: a change of the mirror never reaches the defaults
    assert isinstance(gate.ledger, quota.Ledger)
    assert gate.used() == Decimal(0)
    assert gate.has("card") is False


def test_configure_takes_the_quota_and_the_weights_of_the_personal_settings() -> None:
    gate = quota.QuotaGate()
    gate.configure(_quota_settings(2.0, claude=0.75, opencode=0.5, internal=0.25))
    assert gate.on() is True
    assert gate.total == Decimal("2.0")
    assert gate.weights == {
        quota.CLAUDE_CODE: Decimal("0.75"),
        quota.OPENCODE: Decimal("0.5"),
        quota.INTERNAL: Decimal("0.25"),
    }
    gate.configure(
        _quota_settings(None)
    )  # an empty field: off, and the weights fall back to the defaults
    assert gate.on() is False
    assert gate.total is None
    assert gate.weights == quota.DEFAULT_WEIGHTS
    gate.configure(_quota_settings(0))  # 0 is no quota either
    assert gate.on() is False
    assert gate.total is None


def test_the_quota_gate_reserves_with_its_own_quota_and_gives_back_once() -> None:
    gate = quota.QuotaGate()
    gate.configure(_quota_settings(1.5))
    assert gate.reserve("a", "act-a", quota.CLAUDE_CODE, Decimal("1.0")) is True
    assert gate.used() == Decimal("1.0")
    assert gate.reserve("b", "act-b", quota.OPENCODE, Decimal("0.9")) is False  # 1.9 > 1.5
    assert gate.used() == Decimal("1.0")  # a refusal changes nothing
    assert gate.has("b") is False
    assert (
        gate.reserve("b", "act-b", quota.INTERNAL, Decimal("0.5")) is True
    )  # exactly at the quota fits
    assert gate.used() == Decimal("1.5")
    assert gate.holds("a", "act-a") is True
    assert gate.holds("a", "act-b") is False
    assert gate.has("a") is True
    assert gate.release("a") is True
    assert gate.release("a") is False  # given back once only
    assert gate.has("a") is False
    assert gate.used() == Decimal("0.5")
    gate.configure(_quota_settings(0.75))  # a lower quota is used by the next reservation at once
    assert gate.reserve("c", "act-c", quota.INTERNAL, Decimal("0.5")) is False
    assert gate.used() == Decimal("0.5")
    gate.clear()
    assert gate.used() == Decimal(0)
    assert gate.has("b") is False
    gate.configure(_quota_settings(None))  # off: everything fits
    assert gate.reserve("d", "act-d", quota.CLAUDE_CODE, Decimal("5")) is True
    assert gate.used() == Decimal("5")


def test_the_quota_gate_picks_the_heaviest_kind_under_its_configured_weights() -> None:
    gate = quota.QuotaGate()
    snapshot, action = _agent_snapshot(quota.INTERNAL, quota.OPENCODE)
    assert gate.kind_of(snapshot, action) == quota.OPENCODE  # 0.9 over 0.2 by default
    gate.configure(_quota_settings(2.0, opencode=0.5, internal=1.5))
    assert gate.kind_of(snapshot, action) == quota.INTERNAL
    plain, plain_action = _agent_snapshot()
    assert gate.kind_of(plain, plain_action) is None  # an action without an agent has no kind


def test_the_quota_gate_decides_synchronously() -> None:
    assert inspect.iscoroutinefunction(quota.QuotaGate.configure) is False
    assert inspect.iscoroutinefunction(quota.QuotaGate.on) is False
    assert inspect.iscoroutinefunction(quota.QuotaGate.kind_of) is False
    assert inspect.iscoroutinefunction(quota.QuotaGate.reserve) is False
    assert inspect.iscoroutinefunction(quota.QuotaGate.release) is False
    assert inspect.iscoroutinefunction(quota.QuotaGate.has) is False
    assert inspect.iscoroutinefunction(quota.QuotaGate.holds) is False
    assert inspect.iscoroutinefunction(quota.QuotaGate.used) is False
    assert inspect.iscoroutinefunction(quota.QuotaGate.clear) is False
    assert inspect.iscoroutinefunction(quota.QuotaGate.weight_for) is False


def test_the_engine_holds_its_ledger_in_the_gate(api: TestClient) -> None:
    engine = _engine(api)
    gate = engine._quota_gate
    assert isinstance(gate, quota.QuotaGate)
    assert engine._admission.quota_gate is gate
    assert gate.reserve("owner-test", "act", quota.CLAUDE_CODE, Decimal("1.0")) is True
    assert gate.ledger.used() == Decimal("1.0")  # a reservation at the gate is in the gate's ledger
    assert gate.ledger.release("owner-test") is True
    assert gate.used() == Decimal(0)  # a release at the ledger is seen at the gate


def test_set_quota_arrives_at_the_gate_before_the_wake_up(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _engine(api)
    gate = engine._quota_gate
    seen: list[tuple[Decimal | None, dict[str, Decimal]]] = []
    monkeypatch.setattr(engine, "wake_soon", lambda: seen.append((gate.total, dict(gate.weights))))
    assert api.portal is not None
    api.portal.call(
        engine.set_quota, _quota_settings(2.0, claude=0.75, opencode=0.5, internal=0.25)
    )
    assert seen == [
        (
            Decimal("2.0"),
            {
                quota.CLAUDE_CODE: Decimal("0.75"),
                quota.OPENCODE: Decimal("0.5"),
                quota.INTERNAL: Decimal("0.25"),
            },
        )
    ]  # one wake-up, and it already sees the new numbers
    assert gate.on() is True


def test_the_quota_module_imports_only_the_standard_library() -> None:
    tree = ast.parse(Path(inspect.getfile(quota)).read_text(encoding="utf-8"))
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "a relative import reaches into the application"
            modules.append(node.module or "")
    assert modules  # the walk found the imports
    assert [name for name in modules if name.split(".")[0] not in sys.stdlib_module_names] == []


def test_refresh_quota_reads_the_operators_settings_into_the_gate(api: TestClient) -> None:
    engine = _engine(api)
    gate = engine._quota_gate
    saved = api.put(
        "/api/settings/personal",
        json={
            quota.SETTING_QUOTA: 2.5,
            quota.SETTING_WEIGHT[quota.CLAUDE_CODE]: 0.75,
            quota.SETTING_WEIGHT[quota.OPENCODE]: 0.5,
            quota.SETTING_WEIGHT[quota.INTERNAL]: 0.25,
        },
    )
    assert saved.status_code == 200, saved.text
    gate.configure({})  # forget them: only the database still has them
    assert gate.total is None
    assert gate.weights == quota.DEFAULT_WEIGHTS
    assert api.portal is not None
    api.portal.call(engine.refresh_quota)
    assert gate.total == Decimal("2.5")
    assert gate.weights == {
        quota.CLAUDE_CODE: Decimal("0.75"),
        quota.OPENCODE: Decimal("0.5"),
        quota.INTERNAL: Decimal("0.25"),
    }


def test_the_quota_gate_gives_the_weight_of_a_kind_and_zero_for_an_unknown_one() -> None:
    gate = quota.QuotaGate()
    assert gate.weight_for(quota.CLAUDE_CODE) == Decimal("1.0")
    assert gate.weight_for(quota.OPENCODE) == Decimal("0.9")
    assert gate.weight_for(quota.INTERNAL) == Decimal("0.2")
    assert gate.weight_for(None) == Decimal(0)  # a run whose kind is not known yet
    assert gate.weight_for("") == Decimal(0)
    assert gate.weight_for("no-such-kind") == Decimal(0)
    assert type(gate.weight_for(None)) is Decimal
    gate.configure(_quota_settings(2.0, opencode=0.5, internal=0))
    assert gate.weight_for(quota.OPENCODE) == Decimal("0.5")
    assert gate.weight_for(quota.INTERNAL) == Decimal(0)
    assert gate.reserve("card", "a", quota.OPENCODE, gate.weight_for(quota.OPENCODE)) is True
    assert (
        gate.weights is gate.weights
    )  # the weights are read, never copied or changed by the lookup


def test_try_reserve_takes_the_place_when_nobody_waits_and_it_fits() -> None:
    gate = quota.QuotaGate()
    gate.configure(_quota_settings(1.5, claude=1.0, opencode=0.5))
    assert gate.try_reserve("a", "act-a", quota.CLAUDE_CODE, behind_waiting=False) is True
    assert gate.holds("a", "act-a") is True
    assert gate.ledger.used() == Decimal("1.0")
    assert (
        gate.try_reserve("b", "act-b", quota.OPENCODE, behind_waiting=False) is True
    )  # 1.5 at 1.5
    assert gate.used() == Decimal("1.5")
    assert gate.holds("b", "act-b") is True


def test_try_reserve_refuses_what_does_not_fit_and_changes_nothing() -> None:
    gate = quota.QuotaGate()
    gate.configure(_quota_settings(1.5, claude=1.0, opencode=0.75))
    assert gate.try_reserve("a", "act-a", quota.CLAUDE_CODE, behind_waiting=False) is True
    assert (
        gate.try_reserve("b", "act-b", quota.OPENCODE, behind_waiting=False) is False
    )  # 1.75 > 1.5
    assert gate.has("b") is False
    assert gate.used() == Decimal("1.0")


def test_try_reserve_behind_a_waiting_run_refuses_even_when_it_would_fit_and_changes_nothing() -> (
    None
):
    gate = quota.QuotaGate()
    gate.configure(_quota_settings(2.0, claude=1.0, internal=0.25))
    assert gate.ledger.fits(Decimal("0.25"), Decimal("2.0"))  # there would be room
    assert gate.try_reserve("a", "act-a", quota.INTERNAL, behind_waiting=True) is False
    assert gate.has("a") is False
    assert gate.used() == Decimal(0)
    assert gate.try_reserve("a", "act-a", quota.INTERNAL, behind_waiting=False) is True
    assert gate.used() == Decimal("0.25")  # the same call goes through when nobody waits


def test_try_reserve_with_the_quota_off_fits_everything_unless_somebody_waits() -> None:
    gate = quota.QuotaGate()
    assert gate.on() is False
    assert gate.try_reserve("a", "act-a", quota.CLAUDE_CODE, behind_waiting=False) is True
    assert gate.used() == Decimal("1.0")  # the ledger still counts what is held
    assert gate.try_reserve("b", "act-b", quota.CLAUDE_CODE, behind_waiting=True) is False
    assert gate.has("b") is False


def test_try_reserve_of_a_kind_with_no_weight_holds_nothing_and_fits_even_a_full_quota() -> None:
    gate = quota.QuotaGate()
    gate.configure(_quota_settings(1.0, claude=1.0, internal=0))
    assert gate.try_reserve("a", "act-a", quota.CLAUDE_CODE, behind_waiting=False) is True
    assert (
        gate.try_reserve("b", "act-b", quota.INTERNAL, behind_waiting=False) is True
    )  # full, weight 0
    assert gate.has("b") is False  # nothing is held, so nothing is to be given back
    assert gate.used() == Decimal("1.0")
    assert (
        gate.try_reserve("b", "act-b", quota.INTERNAL, behind_waiting=True) is False
    )  # still behind
    assert gate.try_reserve("c", "act-c", "no-such-kind", behind_waiting=False) is True  # weight 0
    assert gate.has("c") is False


def test_try_reserve_uses_the_weight_of_the_kind_as_it_is_now() -> None:
    gate = quota.QuotaGate()
    gate.configure(_quota_settings(1.0, claude=0.75))
    assert gate.try_reserve("a", "act-a", quota.CLAUDE_CODE, behind_waiting=False) is True
    assert gate.ledger.holds("a", "act-a") is True
    assert gate.used() == gate.weight_for(quota.CLAUDE_CODE) == Decimal("0.75")
    assert (
        gate.try_reserve("a", "act-b", quota.CLAUDE_CODE, behind_waiting=False) is False
    )  # 1.5 > 1
    assert gate.holds("a", "act-a") is True  # a refusal leaves what the card holds


def test_try_reserve_decides_synchronously() -> None:
    assert inspect.iscoroutinefunction(quota.QuotaGate.try_reserve) is False
    assert "behind_waiting" in inspect.signature(quota.QuotaGate.try_reserve).parameters
    assert (
        inspect.signature(quota.QuotaGate.try_reserve).parameters["behind_waiting"].kind
        is inspect.Parameter.KEYWORD_ONLY
    )
