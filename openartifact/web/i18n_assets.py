"""The dictionaries as generated static files, ``/static/<build>/i18n/<lang>.js`` (ADR-190)."""

from __future__ import annotations

from openartifact import i18n
from openartifact.i18n.containers import MEDIA_TYPE, dictionary_file, dictionary_path
from openartifact.web.generated import GeneratedFiles


def generate_dictionaries(files: GeneratedFiles) -> None:
    """Make the dictionary file of every language that exists; call after the translations of the distributions are installed."""
    for code in i18n.languages():
        files.add(dictionary_path(code), dictionary_file(code), MEDIA_TYPE)
