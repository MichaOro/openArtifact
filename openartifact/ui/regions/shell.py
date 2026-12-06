"""The tools of the page header and the client modules of every page (ADR-131, addendum 24).

Both are regions of the page id ``shell`` (the shell is the page that every page has): ``openartifact.shell.header-tools`` is drawn by
``components/header.html`` inside the header of the shell, ``openartifact.shell.modules`` is a client slot that ``static/js/main.js`` runs on
every page with the shell. Neither is a slot of the core: the header is a component of distribution 0 in the core's region ``header``.
"""

from __future__ import annotations

from openartifact_core import DistributionContext, PageComponent, declare_region

#: The page id of the shell: its stylesheets are linked and its manifest is emitted on every page that has the shell.
PAGE = "shell"
HEADER_TOOLS_SLOT = "openartifact.shell.header-tools"
MODULES_SLOT = "openartifact.shell.modules"

#: The built-in tools of the header: key, order, adapt level. ``regions/shell/tool_<key>.html`` draws the button.
HEADER_TOOLS = (("language", 100, "hidable"), ("theme", 200, "hidable"), ("signout", 900, "locked"))
#: The built-in modules of every page: key, order, adapt level, the module (``static/js/main.js`` runs them; the keys are pinned against its
#: factories by ``tests/test_page_modules.py``). ``assistant`` is five modules that run in this order.
MODULES = (
    ("stop-banner", 100, "locked", "/static/js/components/stop-banner.js"),
    ("system-overlay", 200, "locked", "/static/js/components/system-overlay.js"),
    ("notifications", 250, "hidable", "/static/js/components/notifications.js"),
    ("assistant", 300, "hidable", "/static/js/assistant/panel.js"),
)


def contribute(ctx: DistributionContext) -> None:
    declare_region(
        ctx,
        HEADER_TOOLS_SLOT,
        PAGE,
        "the tool buttons at the right of the page header",
        'a component\'s template draws one element (a button, or a form around one) that stands in <div class="app-header__tools"> '
        "after the one before it; a module gets the facade {t, request}; the language and theme buttons carry "
        "data-language-toggle and data-theme-toggle, which main.js binds",
    )
    for key, order, adapt in HEADER_TOOLS:
        ctx.contribute(
            HEADER_TOOLS_SLOT,
            key,
            PageComponent(f"regions/shell/tool_{key}.html"),
            order=order,
            adapt=adapt,
        )
    declare_region(
        ctx,
        MODULES_SLOT,
        PAGE,
        "the modules that run on every page with the shell",
        "a part is a module (no template: nothing is drawn by the server) whose default export (ctx, config) runs once when the page "
        "loads; ctx is {t, request}; hiding the assistant hides its user interface only (its API stays) and leaves its panel "
        "(slot shell.region.panels) and its entry in the navigation to be hidden as well",
    )
    for key, order, adapt, module in MODULES:
        ctx.contribute(
            MODULES_SLOT, key, PageComponent("", module=module), order=order, adapt=adapt
        )
