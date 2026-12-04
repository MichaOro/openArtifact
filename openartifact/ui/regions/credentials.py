"""The page region of the credentials page: its blocks (ADR-131, addendum 23). Additive only: the built-in block is ``locked``, so no
installation and no distribution can hide, replace or reorder the way the credentials are shown; the types of a credential are not a slot."""

from __future__ import annotations

from openartifact_core import DistributionContext, PageComponent, declare_region

#: The page id the route passes (``page_id``).
PAGE = "settings.credentials"
SECTIONS_SLOT = "openartifact.credentials.sections"


def contribute(ctx: DistributionContext) -> None:
    declare_region(
        ctx,
        SECTIONS_SLOT,
        PAGE,
        "the blocks of the credentials page (additive: the built-in block is locked)",
        "a component's template draws one block (any element); the blocks stand one after the other in the content of the page, "
        "above the dialogs; the page runs no module of a part: it sees no credential data",
    )
    ctx.contribute(
        SECTIONS_SLOT,
        "credentials",
        PageComponent("regions/credentials/credentials.html"),
        order=100,
        adapt="locked",  # the page that shows and changes the credentials is never taken away or moved
    )
