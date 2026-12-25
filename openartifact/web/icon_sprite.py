"""The icons as one generated static file, ``/static/<build>/icons.svg``: a page draws ``<svg><use href="...#i-<name>">`` instead of
repeating the paths of every icon in its HTML. The file holds no user or instance data (paths only), so it is cached for ever."""

from __future__ import annotations

from jinja2 import Environment

from openartifact.web.generated import GeneratedFiles

SPRITE_PATH = "icons.svg"
SPRITE_MEDIA_TYPE = "image/svg+xml"
_SYMBOL = (
    '<symbol id="i-{name}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" '
    'stroke-linecap="round" stroke-linejoin="round">{body}</symbol>'
)


def generate_icon_sprite(files: GeneratedFiles, env: Environment) -> None:
    """Make the sprite of every icon of ``components/icons.html``; call once the templates of the distributions are installed."""
    module = env.get_template("components/icons.html").module
    names: list[str] = module.icon_names  # type: ignore[attr-defined]
    symbols = "".join(_SYMBOL.format(name=name, body=str(module.icon_body(name)).strip()) for name in names)  # type: ignore[attr-defined]
    sprite = f'<svg xmlns="http://www.w3.org/2000/svg">{symbols}</svg>'
    files.add(SPRITE_PATH, sprite.encode(), SPRITE_MEDIA_TYPE)
