"""The page regions of the LLM providers page: its blocks and the actions of a provider's row (ADR-131, addendum 23)."""

from __future__ import annotations

from openartifact_core import DistributionContext, PageComponent, declare_region

#: The page id the route passes (``page_id``).
PAGE = "settings.providers"
SECTIONS_SLOT = "openartifact.providers.sections"
ROW_ACTIONS_SLOT = "openartifact.providers.row-actions"
#: The built-in actions of a provider's row, in the order of the row: key, order. Drawn by ``static/js/agents/providers-page.js`` (the
#: keys are pinned against ``providers-slots.js`` by ``tests/test_page_modules.py``).
PAGE_SCRIPT = "/static/js/agents/providers-page.js"
ROW_ACTIONS = (("test", 100), ("refresh-models", 200), ("edit", 300), ("delete", 400))


def contribute(ctx: DistributionContext) -> None:
    declare_region(
        ctx,
        SECTIONS_SLOT,
        PAGE,
        "the blocks of the providers page",
        "a component's template draws one block (any element); the blocks stand one after the other in the content of the page, "
        "above the dialogs; the providers are listed in the element with data-provider-list, a module gets the facade "
        "{t, request, banner, reload}",
    )
    ctx.contribute(
        SECTIONS_SLOT,
        "providers",
        PageComponent("regions/providers/providers.html"),
        order=100,
        adapt="ordered",
    )
    declare_region(
        ctx,
        ROW_ACTIONS_SLOT,
        PAGE,
        "the actions in the row of a provider",
        "a part is a module (no template: nothing is drawn by the server) whose default export "
        "(ctx, config) returns a function (provider) => button element | null, called each time the list is drawn; "
        "ctx is {t, icon, tool, act, reload}; the actions stand after the built-in ones in the order of the slot",
    )
    for key, order in ROW_ACTIONS:
        # no template (the server draws nothing); the module names the page script that draws the built-in action
        ctx.contribute(
            ROW_ACTIONS_SLOT,
            key,
            PageComponent("", module=PAGE_SCRIPT),
            order=order,
            adapt="ordered",
        )
