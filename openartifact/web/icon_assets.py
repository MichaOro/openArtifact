"""The icons as one generated static file, ``/static/<build>/icons.svg``: a ``<symbol>`` per icon of ``components/icons.html``.

A page draws an icon as ``<svg class="icon"><use href="/static/<build>/icons.svg#name"/></svg>`` instead of carrying its shapes
(about 200 of them on a page), and the browser holds the one file for a year like any other fingerprinted file. The file holds the
shapes only: nothing of an instance or a person, so it is public like the rest of the static class.
"""

from __future__ import annotations

from jinja2 import Environment

from openartifact.web.generated import GeneratedFiles

#: Where the sprite lives under the static prefix; ``static_url(SPRITE)`` is the URL a page names.
SPRITE = "icons.svg"
MEDIA_TYPE = "image/svg+xml"


def sprite_file(env: Environment) -> bytes:
    """The sprite, drawn from the template of the installed distributions (a distribution may override the shapes)."""
    return env.get_template("components/icon_sprite.svg").render().strip().encode()


def generate_icon_sprite(files: GeneratedFiles, env: Environment) -> None:
    """Make the sprite; call after the templates of the distributions are installed."""
    files.add(SPRITE, sprite_file(env), MEDIA_TYPE)
