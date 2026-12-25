"""The inert markup of the pages the first paint does not need, as generated static files: ``/static/<build>/fragments/<name>.<lang>.html``.

A ``<template>`` the script clones (the card and the lane of the board, the row of the execution list) is not drawn at first paint, but it
was part of every load of the page: the HTML is ``no-store``, so its bytes crossed the wire again each time. A fragment is made once per
language at start, from the template of the same name under ``templates/fragments/``, and cached for a year under its build like the
dictionary. ``static/js/components/fragments.js`` fetches it when the page's script starts and puts the templates into the page.

A fragment is public (it is served without a session, the same for everyone): it is drawn without a request, so nothing of a person or
an instance can reach it, and a template of it that wants such data fails here, at start. An icon in it points at the plain sprite
URL, ``/static/icons.svg``; the script writes the sprite of its build into it (the build is a hash over these files, a fragment cannot
name it).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from jinja2 import Environment

from openartifact import i18n
from openartifact.i18n.web import current_language
from openartifact.web.generated import GeneratedFiles
from openartifact.web.icon_assets import SPRITE
from openartifact.web.static import StaticUrls

MEDIA_TYPE = "text/html"
#: The fragments, by name: the template that draws each.
FRAGMENTS = {"board": "fragments/board.html", "executions": "fragments/executions.html"}
#: What an icon of a fragment points at until the script writes the sprite of the build into it (``fragments.js`` has the same string).
SPRITE_PLACEHOLDER = f"/static/{SPRITE}#"


def fragment_path(name: str, language: str) -> str:
    """The path of a fragment, relative to the static prefix (what ``static_url`` takes)."""
    return f"fragments/{name}.{language}.html"


def fragment_file(
    env: Environment, name: str, language: str, functions: Mapping[str, Callable[..., Any]]
) -> bytes:
    """One fragment in one language. ``functions`` are what a template of the page may call (``region``, ``render_region``)."""
    saved = env.globals["static_url"]
    env.globals["static_url"] = StaticUrls("")
    token = current_language.set(language)
    try:
        return env.get_template(FRAGMENTS[name]).render(**functions).strip().encode() + b"\n"
    finally:
        current_language.reset(token)
        env.globals["static_url"] = saved


def generate_fragments(
    files: GeneratedFiles, env: Environment, functions: Mapping[str, Callable[..., Any]]
) -> None:
    """Make every fragment in every language that exists; call after the translations and the parts of the distributions are installed."""
    for language in i18n.languages():
        for name in FRAGMENTS:
            files.add(
                fragment_path(name, language),
                fragment_file(env, name, language, functions),
                MEDIA_TYPE,
            )
