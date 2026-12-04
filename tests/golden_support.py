"""What the golden tests share so that a release does not change them: the application's version, written where the output carries it,
becomes a fixed placeholder before the output is hashed or compared. Only the places that ARE the version are replaced (the sidebar
footer, the OpenAPI ``info.version``, the ``version`` of the health answer), never an arbitrary equal substring elsewhere."""

from __future__ import annotations

import sys
from typing import Any

import pytest

from openartifact import version

#: What stands for the application's version in a golden file.
PLACEHOLDER = "<version>"
#: The names under which modules of the application hold the version (bound at import, so a patch must reach each).
_BOUND_NAMES = ("__version__", "APP_VERSION")


def _footer(value: str) -> str:
    return f'<span class="sidebar__footer-text">v{value}</span>'


def page_without_version(html: str) -> str:
    """The rendered page with the version in the sidebar footer replaced by the placeholder."""
    return html.replace(_footer(version.__version__), _footer(PLACEHOLDER))


def openapi_without_version(schema: dict[str, Any]) -> dict[str, Any]:
    """The OpenAPI document with ``info.version`` (which must be the application's version) replaced by the placeholder."""
    assert schema["info"]["version"] == version.__version__
    return {**schema, "info": {**schema["info"], "version": PLACEHOLDER}}


def health_without_version(body: dict[str, Any], content_length: str) -> tuple[dict[str, Any], str]:
    """The health answer's body with its ``version`` replaced by the placeholder, and the content length that body has then."""
    assert body["version"] == version.__version__
    length = int(content_length) - len(version.__version__) + len(PLACEHOLDER)
    return {**body, "version": PLACEHOLDER}, str(length)


def patch_version(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    """Make the application report ``value`` as its version: every module of it that bound the version at import gets it."""
    current = version.__version__
    for name, module in list(sys.modules.items()):
        if module is None or not (name == "openartifact" or name.startswith("openartifact.")):
            continue
        for attribute in _BOUND_NAMES:
            if getattr(module, attribute, None) == current:
                monkeypatch.setattr(module, attribute, value)
