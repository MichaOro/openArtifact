"""The web side of the translations: the language of a request and what the templates get (ADR-056)."""

from __future__ import annotations

import json
from collections.abc import Callable
from contextvars import ContextVar
from typing import Any, cast

from fastapi import Request
from markupsafe import Markup
from starlette.templating import Jinja2Templates

from openartifact import i18n
from openartifact.engine import limits
from openartifact.i18n.containers import dictionary_path
from openartifact.validation import names

#: The language of the page being rendered. Set by :func:`context_processor` just before a template renders, so ``t`` also
#: works inside macros that were imported without the context (the request is not visible there).
current_language: ContextVar[str] = ContextVar("current_language", default=i18n.DEFAULT_LANGUAGE)


def language_for(request: Request) -> str:
    """The request's language (cached on the request): cookie of the switch, else ``Accept-Language``, else English."""
    cached = getattr(request.state, "language", None)
    if cached:
        return str(cached)
    code = i18n.language_of(
        request.cookies.get(i18n.COOKIE), request.headers.get("accept-language")
    )
    request.state.language = code
    return code


def payload(code: str, src: str) -> dict[str, Any]:
    """What the page says inline: the language, the languages that exist and ``src``, the URL of the dictionary script of the language
    (``web/i18n_assets.py``). The dictionary itself is that script, cached for ever, not part of the page (ADR-190)."""
    return {
        "lang": code,
        "languages": [{"code": c, "name": i18n.language_name(c)} for c in i18n.languages()],
        "src": src,
    }


def context_processor(request: Request) -> dict[str, Any]:
    """Remember the request's language for the render that follows (see ``current_language``); adds nothing."""
    current_language.set(language_for(request))
    return {}


def size_limits() -> dict[str, int]:
    """The sizes the browser holds a text to (ADR-178 addendum 4): the content length stored now, read when the page is rendered (a request
    reads the limits stored now, ``limits.InEffect``). ``static/js/limits.js`` is the one reader in the browser; a page open before a change
    takes the new length when it is loaded again."""
    return {"content_max_chars": limits.content_chars()}


def _json_block(data: Any) -> Markup:
    """``data`` as JSON for ``<script type="application/json">`` (``<`` escaped: no way to close the tag)."""
    text = json.dumps(data, ensure_ascii=False)
    return Markup(text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))


def install(templates: Jinja2Templates) -> None:
    """Give the templates ``t``, ``plural``, ``lang`` and ``i18n_json`` for the language of the page being rendered, and ``size_limits_json``."""

    def t(key: str, **variables: Any) -> str:
        return i18n.t(key, current_language.get(), **variables)

    def plural(key: str, count: int, **variables: Any) -> str:
        return i18n.plural(key, count, current_language.get(), **variables)

    def lang() -> str:
        return current_language.get()

    def dictionary_url() -> str:
        """The URL of the dictionary script of the page's language, under the build (``static_url`` is set once the build is known)."""
        static_url = cast(Callable[[str], str], templates.env.globals["static_url"])
        return static_url(dictionary_path(current_language.get()))

    def i18n_json() -> Markup:
        """The inline part of the dictionary as JSON for ``<script type="application/json" id="i18n">``."""
        return _json_block(payload(current_language.get(), dictionary_url()))

    def size_limits_json() -> Markup:
        """The sizes of :func:`size_limits` as JSON for ``<script type="application/json" id="size-limits">``, read for each page."""
        return _json_block(size_limits())

    def name_rules_json() -> Markup:
        """The profiles of ``validation/names.py`` as JSON for ``<script type="application/json" id="name-rules">``: the rule of a name for the editor."""
        return _json_block(names.profiles_json())

    templates.env.globals.update(
        t=t,
        plural=plural,
        lang=lang,
        i18n_json=i18n_json,
        dictionary_url=dictionary_url,
        size_limits_json=size_limits_json,
        name_rules_json=name_rules_json,
    )
