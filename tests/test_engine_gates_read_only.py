"""What the two gates show to others is read-only: the emergency stop is switched through the gate's methods, and the weights of the quota are
a view that cannot be written."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, cast

import pytest

from openartifact.engine import quota, stop_switch
from tests.engine_owner_support import _quota_settings


def _write(gate: stop_switch.StopGate, value: bool) -> None:
    gate.active = value  # type: ignore[assignment]


def test_the_flag_of_the_stop_gate_cannot_be_written_from_outside() -> None:
    gate = stop_switch.StopGate()
    with pytest.raises(AttributeError, match="read-only"):
        _write(gate, True)
    assert gate.active is False
    gate.remember(True)
    with pytest.raises(AttributeError, match="read-only"):
        _write(gate, False)
    assert gate.active is True


def test_the_weights_of_the_quota_gate_are_a_view_that_cannot_be_written() -> None:
    gate = quota.QuotaGate()
    weights = cast("Any", gate.weights)
    with pytest.raises(TypeError):
        weights[quota.OPENCODE] = Decimal(9)
    with pytest.raises(TypeError):
        del weights[quota.OPENCODE]
    assert not hasattr(weights, "update") and not hasattr(weights, "pop")
    assert gate.weights[quota.OPENCODE] == quota.DEFAULT_WEIGHTS[quota.OPENCODE]


def test_the_weights_view_follows_the_gate_when_it_is_configured() -> None:
    gate = quota.QuotaGate()
    before = gate.weights
    gate.configure(_quota_settings(2.0, opencode=0.5))
    assert gate.weights[quota.OPENCODE] == Decimal("0.5")
    assert gate.weights is gate.weights  # one view, not a new one for each read
    assert before is not gate.weights
