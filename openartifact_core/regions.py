"""Regions of a page: the parts of a page that distributions fill (ADR-131, addendum 18).

The shell has regions of its own (:mod:`.shell`). A *page region* is the same idea one level down, inside the content of one page:
the owner of a page declares a slot for a list on it (the tabs, the sections of a window), fills it with the parts the page had
hard-wired, and another distribution that needs the owner adds parts to it. A region is an additive slot, so order, ownership and
the layout work as everywhere else; it carries a page id and a contract (what the page promises its parts) that
the registry listing shows.

A part is a :class:`PageComponent`: the template that draws it, the stylesheet and the module it needs (URLs under ``/static/``) and
a ``config`` of its own. A page links the stylesheets of the regions of its own page id, after the shell's and before its own.

A part is drawn by a template of its distribution that sees the context of the page. Whatever hides, replaces or reorders a part
against its maker's will is *adaptation*; it has one place to go, :func:`components`, which the rendering and the stylesheets read.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from jinja2 import Environment, pass_context
from jinja2.runtime import Context
from markupsafe import Markup

from openartifact_core.contract import FailClosedError
from openartifact_core.shell import ContainedParts, check_static_url, check_template

if TYPE_CHECKING:
    from openartifact_core.contract import DistributionContext
    from openartifact_core.registry import Registry

#: The metadata key of a slot that is a page region: ``{"page": <page id>, "contract": <text>}``.
REGION_META = "page_region"


class RegionError(FailClosedError):
    """A part of a region that cannot be used (it is no :class:`PageComponent`, its template is missing): the distribution that
    made it is refused as a whole (ADR-131, addendum 10)."""


@dataclass(frozen=True)
class PageComponent:
    """A part of a page region: ``template`` draws it, ``stylesheet`` and ``module`` (URLs under ``/static/``, ``""`` for none)
    are what it needs, ``config`` is data for its template and module. A part that is only a client module has ``template=""``:
    the server draws nothing for it."""

    template: str
    stylesheet: str = ""
    module: str = ""
    config: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        if not self.template and not self.module:
            raise ValueError(
                "a page component names the template that draws it (or, with none, a module)"
            )
        for url, what in ((self.stylesheet, "a stylesheet"), (self.module, "a module")):
            if url:
                check_static_url(url, f"{what} of a page component")


def declare_region(
    ctx: DistributionContext, slot: str, page: str, description: str, contract: str
) -> None:
    """Declare ``slot`` (``<distribution>.<name>``) as the region of the page ``page``. ``contract`` says what the page promises its
    parts (the markup around them, the hooks the page's script reads, e.g. ``data-*`` attributes). A page region is arrangeable:
    the layout file may order it and hide in it."""
    ctx.declare_additive(
        slot,
        description=f"{description} [page region of {page}; contract: {contract}]",
        meta={REGION_META: {"page": page, "contract": contract}},
        arrangeable=True,
    )


def region_slots(registry: Registry, page: str | None = None) -> list[str]:
    """The ids of the page regions (of the page ``page``, if given) in the order they were declared."""
    found = []
    for slot in registry.slots():
        info = slot.meta.get(REGION_META)
        if info is not None and (page is None or info["page"] == page):
            found.append(slot.name)
    return found


def components(registry: Registry, slot: str) -> list[PageComponent]:
    """The parts of a region in their order: the one place the rendering and the stylesheets read, so that an adaptation of a
    contribution (hide, replace) has one place to act."""
    return [c.value for c in registry.contributions(slot)]


def region_styles(registry: Registry, page: str) -> list[str]:
    """The stylesheets of the parts of the regions of ``page``, in the order of the regions' declaration and of their parts, each once."""
    urls: list[str] = []
    for slot in region_slots(registry, page):
        for component in components(registry, slot):
            if component.stylesheet and component.stylesheet not in urls:
                urls.append(component.stylesheet)
    return urls


def page_modules(registry: Registry, page: str) -> dict[str, dict[str, Any]]:
    """What the client side of ``page`` needs besides the built-in parts (ADR-131, addendum 20): per region of the page that has at
    least one part of another distribution than the region's owner *with a module*, or one hidden part, the parts with a module in order
    (``entries``: key, module, config, order) and the whole order of the region's keys (``order``, built-in parts included, so that the
    client can put each where it belongs). ``hidden`` lists the parts the layout hides (the client does not run a built-in that is hidden), ``replaced`` stays empty until a part can be replaced. A region without such
    a part, and a page without such a region, give nothing: a page of one distribution alone has no manifest."""
    found: dict[str, dict[str, Any]] = {}
    for slot in registry.slots():
        info = slot.meta.get(REGION_META)
        if info is None or info["page"] != page:
            continue
        parts = registry.contributions(slot.name)
        hidden = [c.key for c in registry.hidden(slot.name)]
        entries = [
            {
                "key": c.key,
                "module": c.value.module,
                "config": dict(c.value.config or {}),
                "order": c.order,
            }
            for c in parts
            if c.distribution != slot.owner and c.value.module
        ]
        if entries or hidden:
            found[slot.name] = {
                "entries": entries,
                "hidden": hidden,
                "replaced": {},
                "order": [c.key for c in parts],
            }
    return found


def check_regions(registry: Registry, environment: Environment | None = None) -> None:
    """Every part of every page region is a :class:`PageComponent` and, given the Jinja ``environment``, its template loads and
    compiles (:func:`~openartifact_core.shell.check_template`).
    The first that is not raises :class:`RegionError` naming its distribution."""
    for slot in region_slots(registry):
        for contribution in registry.contributions(slot):
            where = f"{contribution.distribution}/{contribution.key} in {slot}"
            part = contribution.value
            if not isinstance(part, PageComponent):
                raise RegionError(
                    contribution.distribution,
                    f"page component {where} is no PageComponent: {part!r}",
                )
            if part.module:
                try:
                    json.dumps(dict(part.config or {}))
                except (TypeError, ValueError) as error:
                    raise RegionError(
                        contribution.distribution,
                        f"page component {where}: its config is not JSON (the module gets it): {error}",
                    ) from error
            if environment is not None and part.template:
                check_template(
                    environment,
                    part.template,
                    RegionError,
                    contribution.distribution,
                    f"page component {where}",
                )


def template_functions(
    registry: Registry, contained: ContainedParts | None = None
) -> dict[str, Callable[..., Any]]:
    """What a page template calls: ``region(slot)`` (the parts in order that the server draws: those with a template), ``render_region(slot)`` (their templates drawn one after
    the other, with the context of the page) and ``region_styles(page)`` (the stylesheets of the regions of a page) and ``region_modules(page)`` (:func:`page_modules`).
    With ``contained``, the parts of other distributions than the host are drawn through it (:class:`~openartifact_core.shell.ContainedParts`)."""

    def region(slot: str) -> list[PageComponent]:
        # a part that is only a module has no template: the server draws nothing for it, a page's loop never sees it
        if not registry.has_slot(slot):
            return []
        if contained is None:
            return [c for c in components(registry, slot) if c.template]
        return [contained.part(c) for c in registry.contributions(slot) if c.value.template]

    @pass_context
    def render_region(context: Context, slot: str) -> Markup:
        return Markup("").join(
            Markup(context.environment.get_template(c.template).render(context.get_all()))
            for c in region(slot)
        )

    def styles(page: str) -> list[str]:
        return region_styles(registry, page) if page else []

    def modules(page: str) -> dict[str, dict[str, Any]]:
        return page_modules(registry, page) if page else {}

    return {
        "region": region,
        "render_region": render_region,
        "region_styles": styles,
        "region_modules": modules,
    }
