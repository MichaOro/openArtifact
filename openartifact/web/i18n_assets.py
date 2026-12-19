"""The dictionaries as generated static files, ``/static/<build>/i18n/<lang>.json`` (ADR-190)."""

from __future__ import annotations

from openartifact import i18n
from openartifact.i18n.containers import dictionary_file
from openartifact.web.generated import GeneratedFiles


def dictionary_path(code: str) -> str:
    """The path of a language's dictionary, relative to the static prefix (what ``static_url`` takes)."""
    return f"i18n/{code}.json"


def generate_dictionaries(files: GeneratedFiles) -> None:
    """Make the dictionary file of every language that exists; call after the translations of the distributions are installed."""
    for code in i18n.languages():
        files.add(dictionary_path(code), dictionary_file(code))
