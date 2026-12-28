"""The catalogue of the node kinds as generated static files, ``/static/<build>/catalogue/node-types.<lang>.json`` (ADR-188, ADR-190)."""

from __future__ import annotations

from typing import Any

from openartifact import i18n
from openartifact.api.node_type_catalogue import catalogue_file, catalogue_path, public_entries
from openartifact.web.generated import GeneratedFiles


def generate_catalogues(files: GeneratedFiles) -> list[dict[str, Any]]:
    """Make the catalogue of every language that exists; call after the kinds of the distributions are activated and their translations
    installed. Returns the English one, which the overlay is the difference to (``limit_changes``), so a request does not make it again."""
    for code in i18n.languages():
        files.add(catalogue_path(code), catalogue_file(code))
    return public_entries(i18n.DEFAULT_LANGUAGE)
