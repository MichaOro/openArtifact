"""The icons are one sprite under the build, not markup of every page: the sprite holds every icon of the registry with the same shapes
as the macro, no page carries the shapes of an icon the sprite has, and the file is the same for every instance and person."""

from __future__ import annotations

import re

from fastapi.testclient import TestClient

from openartifact.web.icon_assets import SPRITE, sprite_file
from tests.perf_budget_support import PAGES

#: An icon drawn with its shapes inside the page, the way the macro did before the sprite.
INLINE_SHAPES = re.compile(r'<svg[^>]*class="icon[^"]*"[^>]*>\s*<(?:path|circle|rect|polygon|ellipse|line)\b')
ICON_USE = re.compile(r'<svg class="icon[^"]*" aria-hidden="true" focusable="false"><use href="([^"#]+)#([a-z0-9-]+)"/></svg>')


def test_the_sprite_has_a_symbol_for_every_icon_of_the_registry(perf_api: TestClient) -> None:
    from openartifact.web.routes import templates as web_templates

    env = web_templates.env
    names = env.get_template("components/icons.html").module.icon_names  # type: ignore[attr-defined]
    sprite = sprite_file(env).decode()
    symbols = re.findall(r'<symbol id="([a-z0-9-]+)" viewBox="0 0 24 24">(.*?)</symbol>', sprite)
    assert [name for name, _ in symbols] == list(names)
    assert all(shapes.startswith("<") for _, shapes in symbols)
    assert "<script" not in sprite and "style" not in sprite


def test_no_page_carries_an_inline_icon_that_the_sprite_has(
    rendered_pages: dict[str, str], perf_api: TestClient
) -> None:
    from openartifact.web.routes import templates as web_templates

    known = set(web_templates.env.get_template("components/icons.html").module.icon_names)  # type: ignore[attr-defined]
    url = perf_api.app._static_urls(SPRITE)  # type: ignore[attr-defined]
    assert set(rendered_pages) == set(PAGES)
    for key, html in rendered_pages.items():
        assert INLINE_SHAPES.search(html) is None, f"{key}: an icon carries its shapes"
        uses = ICON_USE.findall(html)
        assert uses, f"{key}: no icon drawn with <use>"
        assert {href for href, _ in uses} == {url}, f"{key}: an icon points elsewhere than the sprite of the build"
        assert {name for _, name in uses} <= known, f"{key}: an icon the sprite does not have"
        assert '<template id="icons"' not in html


def test_the_sprite_is_served_fingerprinted_immutable_and_as_svg(perf_api: TestClient) -> None:
    url = perf_api.app._static_urls(SPRITE)  # type: ignore[attr-defined]
    assert re.fullmatch(r"/static/v[0-9a-f]{12}/icons\.svg", url)
    response = perf_api.get(url)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert "immutable" in response.headers["cache-control"]
    assert response.content == sprite_file(_env_of(perf_api))


def _env_of(perf_api: TestClient):  # type: ignore[no-untyped-def]
    from openartifact.web.routes import templates as web_templates

    return web_templates.env
