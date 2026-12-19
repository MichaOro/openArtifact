"""The server's number icons are the browser's (static/js/components/card-id-model.js): the same size and the same lines."""

from __future__ import annotations

from openartifact.tasks.strip_icon import strip_icons


def lines(number: int, strip: list[tuple[str, int]]) -> list[tuple[str, str]]:
    return next(i for i in strip_icons(strip).icons if i.number == number).lines


def test_a_lane_of_short_numbers_has_one_line() -> None:
    icons = strip_icons([("a", 7), ("b", 213)])
    assert (icons.cols, icons.rows) == (3, 1)
    assert [i.lines for i in icons.icons] == [[("#", "7")], [("#", "213")]]
    assert icons.icons[0].shape == "7/3x1"


def test_the_highest_number_decides_the_lines_of_every_icon() -> None:
    strip = [("a", 7), ("b", 1001), ("c", 1234567)]
    assert strip_icons(strip).rows == 3
    assert lines(7, strip) == [("", ""), ("", ""), ("#", "7")]
    assert lines(1001, strip) == [("", ""), ("#", "1"), ("#", "001")]
    assert lines(1234567, strip) == [("#", "1"), ("#", "234"), ("#", "567")]


def test_an_open_lane_and_an_empty_strip_have_no_icons() -> None:
    assert strip_icons(None).icons == []
    assert strip_icons([]).icons == []
