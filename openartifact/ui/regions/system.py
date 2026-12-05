"""The sections of the system's window and the checks that make startup findings (ADR-131, addendum 25).

The window (``components/system_modal.html``, ``static/js/components/system-overlay.js``) is on every page, so its region belongs to every
page (the page id ``shell`` of addendum 24). Its two sections, the executions the system ended and the findings of the start, are ``locked``: what the system
reports cannot be hidden or replaced. Another distribution adds a section next to them; the window opens for it like for the others.
"""

from __future__ import annotations

from openartifact.startup_findings import BUILTIN_CHECKS, CHECKS_SLOT
from openartifact.ui.regions.shell import PAGE as SHELL_PAGE
from openartifact_core import DistributionContext, PageComponent, declare_region

SECTIONS_SLOT = "openartifact.system.sections"
#: The slot of the checks of the startup findings (data, not a region): the checks are in ``startup_findings.py``.
FINDINGS_SLOT = CHECKS_SLOT
#: The built-in sections in the order of the window: key, order. ``regions/system/<key>.html`` draws the section.
SECTIONS = (("executions", 100), ("findings", 200))


def contribute(ctx: DistributionContext) -> None:
    declare_region(
        ctx,
        SECTIONS_SLOT,
        SHELL_PAGE,
        "the sections of the window of what the system reports (on every page)",
        "a component's template draws one section: an element with data-system-section=<key>, hidden, whose class is "
        "system__section (a heading with data-system-heading, the list, the footer); its module (default export "
        "(ctx, config)) returns {items: [{id}], load(): Promise, render(), onEvent?(type, data), acknowledgeOnClose?(), "
        "closeAcknowledges?} and gets the facade {root, t, request, window: {ready(), changed()}}; the window shows the "
        "section while it has items, opens for it and closes when no section has any",
    )
    for key, order in SECTIONS:
        # what the system reports is always reachable: the sections are locked, a layout cannot hide them
        ctx.contribute(
            SECTIONS_SLOT,
            key,
            PageComponent(f"regions/system/{key}.html"),
            order=order,
            adapt="locked",
        )
    ctx.declare_additive(
        FINDINGS_SLOT,
        description="the checks that make startup findings: check(context) -> iterable of Finding, context = CheckContext "
        "(settings, names of the environment, registry); a check of another distribution that raises is isolated and "
        "reported as a finding of its distribution, and its findings carry the distribution",
    )
    for key, order, check in BUILTIN_CHECKS:
        # what the start finds wrong or weak is always told: the checks of distribution 0 are locked
        ctx.contribute(FINDINGS_SLOT, key, check, order=order, adapt="locked")
