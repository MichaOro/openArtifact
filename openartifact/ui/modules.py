"""The manifest of the client modules of a page (ADR-131, addendum 20): what ``static/js/registry.js`` reads to run the modules of
other distributions. Emitted only when a page has one; a page of distribution 0 alone has none."""

from __future__ import annotations

import json
from collections.abc import Callable

from markupsafe import Markup

from openartifact_core import Registry, page_modules

#: The version of the facade (``ctx``) the page modules get; the same number as ``UI_API_VERSION`` in ``static/js/registry.js``
#: (pinned by ``tests/test_page_modules.py``). Raised when a facade changes in a way a module can notice.
UI_API_VERSION = 1


def manifest(
    core: Registry, *pages: str, url: Callable[[str], str] | None = None
) -> dict[str, object] | None:
    """``{"api": UI_API_VERSION, "slots": {<slot>: {entries, hidden, replaced, order}}}``, or ``None`` when the pages have no foreign module and hide no part.
    ``url`` (``static_url``) puts the URL of each module under the build of the static files: a module a distribution names as
    ``/static/notes/x.js`` is then the same module the page's own scripts import relatively, not a second copy of them."""
    slots: dict[str, object] = {}
    for page in pages:
        found = page_modules(core, page) if page else {}
        if url is not None:
            for slot in found.values():
                for entry in slot["entries"]:
                    entry["module"] = url(entry["module"])
        slots.update(found)
    return {"api": UI_API_VERSION, "slots": slots} if slots else None


def manifest_json(
    core: Registry, *, url: Callable[[str], str] | None = None
) -> Callable[[str], Markup]:
    """The template function ``page_modules_json(page_id, ...)``: the manifest as JSON for ``<script type="application/json">``
    (``<``, ``>`` and ``&`` escaped: no way to close the tag), or ``""`` when there is none."""

    def render(*pages: str) -> Markup:
        found = manifest(core, *pages, url=url)
        if found is None:
            return Markup("")
        text = json.dumps(found, ensure_ascii=False)
        return Markup(text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))

    return render
