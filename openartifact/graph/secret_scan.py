"""Does a text of a node look like a secret written in plain text? (ADR-101; the token shapes are errors, the heuristics warnings: ADR-102.)

A secret belongs in the credential store and a node refers to it (``${secret:NAME}``); a token typed into a node would be
published with the version, shown in the editor and kept in every copy. This module only *recognises* the usual shapes; the
publish check turns a token shape into an error and a heuristic finding into a warning the owner may confirm; a setting that holds a token
shape is not even saved (ADR-102).

Pure, no I/O. :func:`scan` returns the **kinds** it recognised (``"a GitHub token"``), never the text it found, so no message built
from it can repeat a secret.
"""

from __future__ import annotations

import re

#: Token shapes that are recognised in every text of a node: (pattern, kind as shown in the message)
_SHAPES: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
        "a GitHub token",
    ),
    (re.compile(r"\bsk-[A-Za-z0-9][A-Za-z0-9_-]{19,}"), "an API key of the form sk-…"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "an AWS access key id"),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), "a Slack token"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"), "a Google API key"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "a private key"),
)

#: ``Authorization: Bearer <token>`` (HTTP headers, code): the token part is group 1
_BEARER = re.compile(r"(?i)\bAuthorization\s*[:=]\s*[\"']?Bearer\s+([A-Za-z0-9._~+/=-]{16,})")
#: ``password=…``, ``api_key: …``, ``token = "…"``: the value is group 2 (8 or more characters without a quote, blank or ``&``)
_ASSIGNED = re.compile(
    r"(?i)\b(password|passwd|secret|api[_-]?key|token)[\"']?\s*[=:]\s*[\"']?([^\s\"'&;,)]{8,})"
)
#: A reference or a template (``${secret:NAME}``, ``${input.x}``, ``{{ x }}``): cut out before the text is looked at, so its words are no assignment
_REFERENCE = re.compile(r"\$\{[^}\r\n]*\}|\{\{[^}\r\n]*\}\}")

#: What a value that is no secret looks like: a reference, a template, a placeholder
_PLACEHOLDER_WORDS = (
    "xxx",
    "***",
    "changeme",
    "change-me",
    "example",
    "your-",
    "your_",
    "yourtoken",
    "placeholder",
    "<",
    "dummy",
    "todo",
)


def is_placeholder(value: str) -> bool:
    """A reference (``${secret:x}``, ``${input.x}``), a template (``{{x}}``, ``$VAR``) or an obvious placeholder (``xxxx``, ``<token>``,
    ``your-token``, ``changeme``, ``example``)."""
    text = value.strip().lower()
    if not text or "${" in text or "{{" in text or text.startswith(("$", "secret:")):
        return True
    if len(set(text)) <= 2:  # "aaaaaaaa", "********"
        return True
    return any(word in text for word in _PLACEHOLDER_WORDS)


def shapes(text: str) -> list[str]:
    """The kinds of the well-known token shapes (GitHub, sk-…, AWS, Slack, Google, a private key block) in ``text``: the HIGH-CONFIDENCE
    findings. They are errors of the publish check and refused when a setting is saved (ADR-102); they can be recognised in any text."""
    text = _REFERENCE.sub(" ", text)
    found: list[tuple[int, str]] = []
    for pattern, kind in _SHAPES:
        for match in pattern.finditer(text):
            if not is_placeholder(match.group(0)):
                found.append((match.start(), kind))
    return _kinds(found)


def assigned(text: str) -> list[str]:
    """The kinds of the HEURISTIC findings: ``Authorization: Bearer <token>`` and ``password=``/``api_key=``/``token=``-style assignments
    with a value of 8 or more characters that is no reference or placeholder. Only a warning of the publish check (the owner confirms):
    a script may have such a line for good reasons, and only places where that line is configuration (HTTP, code) are looked at."""
    text = _REFERENCE.sub(" ", text)
    found: list[tuple[int, str]] = []
    for match in _BEARER.finditer(text):
        if not is_placeholder(match.group(1)):
            found.append((match.start(), "a bearer token"))
    for match in _ASSIGNED.finditer(text):
        if not is_placeholder(match.group(2)):
            found.append((match.start(), f"a value assigned to '{match.group(1).lower()}'"))
    return _kinds(found)


def _kinds(found: list[tuple[int, str]]) -> list[str]:
    kinds: list[str] = []
    for _, kind in sorted(found):
        if kind not in kinds:
            kinds.append(kind)
    return kinds


def scan(text: str, *, assignments: bool = False) -> list[str]:
    """The kinds of secret that ``text`` looks like it holds, in order of appearance, without repeats; empty for a clean text.

    The token shapes (:func:`shapes`) are recognised everywhere. ``assignments`` also looks for the heuristics (:func:`assigned`), for
    places where such a line is configuration (HTTP headers, url, body, scripts), not for free prose such as a prompt.
    """
    text = _REFERENCE.sub(" ", text)
    found: list[tuple[int, str]] = []
    for pattern, kind in _SHAPES:
        for match in pattern.finditer(text):
            if not is_placeholder(match.group(0)):
                found.append((match.start(), kind))
    if assignments:
        for match in _BEARER.finditer(text):
            if not is_placeholder(match.group(1)):
                found.append((match.start(), "a bearer token"))
        for match in _ASSIGNED.finditer(text):
            if not is_placeholder(match.group(2)):
                found.append((match.start(), f"a value assigned to '{match.group(1).lower()}'"))
    return _kinds(found)
