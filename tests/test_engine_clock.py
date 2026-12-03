"""The clock of the engine (card #448): the text ``${now}`` shows and the way a test replaces the time."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta, timezone

import pytest

from openartifact.engine import clock


def test_the_real_clock_is_utc_and_aware() -> None:
    assert clock.utcnow().utcoffset() == timedelta(0)


def test_the_text_is_utc_iso_8601_to_the_second_with_z(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        clock, "utcnow", lambda: datetime(2026, 12, 3, 9, 15, 0, 987654, tzinfo=UTC)
    )
    assert clock.now_text() == "2026-12-03T09:15:00Z"  # the fraction is cut, not rounded


def test_a_clock_in_another_zone_is_shown_in_utc(monkeypatch: pytest.MonkeyPatch) -> None:
    plus_two = timezone(timedelta(hours=2))
    monkeypatch.setattr(clock, "utcnow", lambda: datetime(2026, 12, 3, 1, 5, 9, tzinfo=plus_two))
    assert clock.now_text() == "2026-12-02T23:05:09Z"


def test_the_real_text_has_the_shape() -> None:
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", clock.now_text())
