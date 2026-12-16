"""The clock the engine reads (card #448): ``${now}`` asks it, and a test replaces :func:`utcnow` to fix the time.

Nothing else in the engine should call ``datetime.now`` for a value a node can read, so that a test never depends on the real time.
"""

from __future__ import annotations

from datetime import UTC, datetime


def utcnow() -> datetime:
    """The current time, timezone-aware, UTC. The one function a test replaces (``monkeypatch.setattr(clock, "utcnow", ...)``)."""
    return datetime.now(UTC)


def now_text() -> str:
    """The current time as ``${now}`` shows it: UTC, ISO 8601 to the second, with ``Z`` (``2026-12-03T09:15:00Z``)."""
    return utcnow().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


#: The codes a free format ``${now:PATTERN}`` may hold, with what each shows: the one list the engine, the syntax check and the documentation read
#: (the editor offers ``now`` and ``now:date`` and says that a pattern is possible; it needs no list). A ``%`` followed by any other character is refused.
FORMAT_CODES: dict[str, str] = {
    "Y": "year, four digits",
    "m": "month, two digits",
    "d": "day of the month, two digits",
    "H": "hour (00 to 23), two digits",
    "M": "minute, two digits",
    "S": "second, two digits",
    "f": "microseconds, six digits",
    "L": "milliseconds, three digits",
    "%": "a percent sign",
}
#: The named formats of ``${now:NAME}``; each is a pattern of :data:`FORMAT_CODES`.
NAMED_FORMATS: dict[str, str] = {"date": "%Y-%m-%d"}


class NowFormatError(ValueError):
    """The format of a ``${now:...}`` is not allowed; the message names the code and lists the allowed ones, for the person."""


def _pattern_of(spec: str) -> str:
    return NAMED_FORMATS.get(spec, spec)


def _allowed() -> str:
    return ", ".join(f"%{code}" for code in FORMAT_CODES) + "; named: " + ", ".join(NAMED_FORMATS)


def check_format(spec: str) -> None:
    """:class:`NowFormatError` when ``spec`` (the text after ``now:``) is empty or holds a code that is not in :data:`FORMAT_CODES`; nothing is guessed."""
    pattern = _pattern_of(spec)
    if not pattern:
        raise NowFormatError(f"the time format after 'now:' is empty (allowed: {_allowed()})")
    position = 0
    while (position := pattern.find("%", position)) != -1:
        code = pattern[position + 1 : position + 2]
        if code not in FORMAT_CODES:  # "" (a lone % at the end) is not in it either
            shown = f"%{code}" if code else "a lone % at the end"
            raise NowFormatError(
                f"the time format '{spec[:60]}' holds {shown}, which is not a known code (allowed: {_allowed()})"
            )
        position += 2


def format_now(spec: str) -> str:
    """The current time in the format ``spec`` (the text after ``now:``): a name of :data:`NAMED_FORMATS` or a pattern of :data:`FORMAT_CODES`, UTC.
    Any other character of the pattern stays as typed. :class:`NowFormatError` for a code that is not allowed."""
    check_format(spec)
    moment = utcnow().astimezone(UTC)
    shown = {
        "Y": f"{moment.year:04d}",
        "m": f"{moment.month:02d}",
        "d": f"{moment.day:02d}",
        "H": f"{moment.hour:02d}",
        "M": f"{moment.minute:02d}",
        "S": f"{moment.second:02d}",
        "f": f"{moment.microsecond:06d}",
        "L": f"{moment.microsecond // 1000:03d}",
        "%": "%",
    }
    pattern = _pattern_of(spec)
    out: list[str] = []
    position = 0
    while position < len(pattern):
        if pattern[position] == "%":
            out.append(shown[pattern[position + 1]])
            position += 2
        else:
            out.append(pattern[position])
            position += 1
    return "".join(out)
