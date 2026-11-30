"""The help documents of settings: a short read-me a setting can open from its (i) (``help_doc: <id>`` in a node manifest).

The English text lives in ``graph/nodes/_help_docs.yaml`` (the other languages as ``nodes.<kind>.settings.<key>.help_doc.*`` in the
locale files, see ``graph/localize.py``). A document is a title and sections; a section has a heading, a text (Markdown of the limited
kind ``static/js/components/markdown.js`` draws), an optional ``example`` (code) and optionally a ``list`` the application fills from
its own source of truth so the text can never differ from the code (ADR-019): today ``script_modules``, the modules the Code node's
script may import (``ALLOWED_MODULES`` of ``runtime/script_host.py``), in groups a person can read.
"""

from __future__ import annotations

import functools
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict

from openartifact.runtime.script_host import ALLOWED_MODULES

DOCS_FILE = Path(__file__).parent / "nodes" / "_help_docs.yaml"

#: The groups of the modules a script may import: id -> (English name, modules). Every module of ``ALLOWED_MODULES`` is in exactly one;
#: one that is in none is shown in the group ``other`` (a test keeps that group empty, so a new module gets a place here).
SCRIPT_MODULE_GROUPS: dict[str, tuple[str, tuple[str, ...]]] = {
    "text": (
        "Text and formats",
        (
            "re",
            "string",
            "textwrap",
            "difflib",
            "unicodedata",
            "fnmatch",
            "pprint",
            "reprlib",
            "json",
            "csv",
            "tomllib",
            "html",
            "html.entities",
            "html.parser",
            "xml.etree.ElementTree",
            "urllib.parse",
        ),
    ),
    "numbers": (
        "Numbers",
        ("math", "cmath", "decimal", "fractions", "statistics", "random", "numbers"),
    ),
    "time": ("Date and time", ("datetime", "calendar", "time")),
    "structures": (
        "Data structures and helpers",
        (
            "collections",
            "collections.abc",
            "itertools",
            "functools",
            "operator",
            "heapq",
            "bisect",
            "array",
            "graphlib",
            "copy",
            "dataclasses",
            "enum",
            "typing",
            "abc",
            "contextlib",
            "io",
        ),
    ),
    "encoding": ("Encoding and checksums", ("base64", "binascii", "hashlib", "hmac", "struct")),
}
OTHER_GROUP = ("other", "Other")


class HelpDocError(ValueError):
    """A help document file that does not say what it must."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Section(_Strict):
    id: str
    heading: str
    text: str = ""
    #: Code shown as written, in a block (never translated).
    example: str | None = None
    #: A list the application fills from its code: the modules a Code node's script may import.
    list: Literal["script_modules"] | None = None


class HelpDoc(_Strict):
    title: str
    sections: list[Section]


def script_modules() -> list[dict[str, Any]]:
    """The modules a script may import, in groups: ``[{"id", "label", "modules": [...]}]``, derived from ``ALLOWED_MODULES``."""
    groups: list[dict[str, Any]] = []
    seen: set[str] = set()
    for group_id, (label, modules) in SCRIPT_MODULE_GROUPS.items():
        listed = sorted(m for m in modules if m in ALLOWED_MODULES)
        seen.update(listed)
        groups.append({"id": group_id, "label": label, "modules": listed})
    rest = sorted(ALLOWED_MODULES - seen)
    if rest:
        groups.append({"id": OTHER_GROUP[0], "label": OTHER_GROUP[1], "modules": rest})
    return [g for g in groups if g["modules"]]


LISTS = {"script_modules": script_modules}


@functools.cache
def load() -> dict[str, HelpDoc]:
    """Every document of ``_help_docs.yaml`` by id (valid: unique section ids, known lists)."""
    try:
        raw = yaml.safe_load(DOCS_FILE.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as error:
        raise HelpDocError(f"{DOCS_FILE.name}: not valid YAML: {error}") from error
    if not isinstance(raw, dict):
        raise HelpDocError(f"{DOCS_FILE.name}: expected one entry per document")
    docs: dict[str, HelpDoc] = {}
    for doc_id, data in raw.items():
        try:
            doc = HelpDoc.model_validate(data)
        except ValueError as error:
            raise HelpDocError(f"{DOCS_FILE.name}: {doc_id}: {error}") from error
        ids = [s.id for s in doc.sections]
        if len(set(ids)) != len(ids):
            raise HelpDocError(f"{DOCS_FILE.name}: {doc_id}: a section id is used twice")
        docs[str(doc_id)] = doc
    return docs


def ids() -> list[str]:
    """The ids a setting's ``help_doc`` may name."""
    return sorted(load())


def describe(doc_id: str) -> dict[str, Any]:
    """The document as the editor gets it (English; ``localize`` lays a language over it): ``{"id", "title", "sections"}``, each section
    ``{"id", "heading", "text"}`` and, where it has them, ``example`` and ``groups`` (the filled list)."""
    doc = load()[doc_id]
    sections: list[dict[str, Any]] = []
    for section in doc.sections:
        entry: dict[str, Any] = {"id": section.id, "heading": section.heading, "text": section.text}
        if section.example is not None:
            entry["example"] = section.example
        if section.list is not None:
            entry["groups"] = LISTS[section.list]()
        sections.append(entry)
    return {"id": doc_id, "title": doc.title, "sections": sections}
