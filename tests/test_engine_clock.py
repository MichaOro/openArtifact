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


# ── ${now:...}: the named and the free formats ───────────────────────


def _fix(monkeypatch: pytest.MonkeyPatch) -> None:
    moment = datetime(2026, 12, 3, 9, 5, 7, 12345, tzinfo=UTC)
    monkeypatch.setattr(clock, "utcnow", lambda: moment)


@pytest.mark.parametrize(
    ("spec", "shown"),
    [
        ("date", "2026-12-03"),
        ("%Y", "2026"),
        ("%m", "12"),
        ("%d", "03"),
        ("%H", "09"),
        ("%M", "05"),
        ("%S", "07"),
        ("%f", "012345"),
        ("%L", "012"),
        ("%%", "%"),
        ("%Y%m%d_%H%M%S", "20261203_090507"),
        ("%H:%M:%S.%L", "09:05:07.012"),
        ("%d.%m.%Y 100%%", "03.12.2026 100%"),
        ("at %H h", "at 09 h"),
    ],
)
def test_every_code_and_the_named_format_show_the_fixed_time(
    monkeypatch: pytest.MonkeyPatch, spec: str, shown: str
) -> None:
    _fix(monkeypatch)
    assert clock.format_now(spec) == shown


def test_a_format_is_always_utc(monkeypatch: pytest.MonkeyPatch) -> None:
    plus_two = timezone(timedelta(hours=2))
    monkeypatch.setattr(clock, "utcnow", lambda: datetime(2026, 12, 3, 1, 5, 9, tzinfo=plus_two))
    assert clock.format_now("%d %H:%M") == "02 23:05"


@pytest.mark.parametrize("code", ["h", "s", "y", "B", "j", "z", "Z", " "])
def test_an_unknown_code_is_refused_by_name_with_the_allowed_ones(code: str) -> None:
    with pytest.raises(
        clock.NowFormatError,
        match=rf"holds %{re.escape(code[0])}.*allowed: %Y, %m, %d, %H, %M, %S, %f, %L, %%",
    ):
        clock.check_format(f"%Y%{code}")


def test_a_lone_percent_and_an_empty_format_are_refused() -> None:
    with pytest.raises(clock.NowFormatError, match="a lone % at the end"):
        clock.check_format("%Y%")
    with pytest.raises(clock.NowFormatError, match="is empty"):
        clock.check_format("")


def test_the_one_set_lists_what_the_documentation_names() -> None:
    assert list(clock.FORMAT_CODES) == ["Y", "m", "d", "H", "M", "S", "f", "L", "%"]
    assert clock.NAMED_FORMATS == {"date": "%Y-%m-%d"}


def test_the_owners_mixed_example_is_refused_at_its_first_unknown_code() -> None:
    with pytest.raises(clock.NowFormatError, match="holds %h"):
        clock.check_format("%Y%m%d%h%m%s%ms")
    with pytest.raises(clock.NowFormatError, match="holds %s"):
        clock.check_format("%Y%m%d%m%s")
