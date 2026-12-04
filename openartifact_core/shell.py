"""The screen renderer of the core: the page shell has neutral regions, and what is drawn in them is what was registered.

A region is an additive slot of the core, ``shell.region.<name>``. A distribution contributes a :class:`ShellComponent` (the
template that draws it and the stylesheet it needs) with a key and an order. The shell template includes the components of a
region in order and links their stylesheets. The page's own content is not a region: it is the page.

:func:`check_shell` checks the contributions once, when the application is built: a part that cannot be drawn refuses its distribution
(:class:`ShellError`), so no page answers with an error for it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from openartifact_core.contract import FailClosedError

if TYPE_CHECKING:
    from jinja2 import Environment

    from openartifact_core.registry import Registry

#: The regions of the shell, in the order the page draws them: a navigation next to the content, a header over it, and panels over all.
#: ``windows`` are the dialogs every page carries (their template is included after the icons, before the scripts).
REGIONS = ("navigation", "header", "panels", "windows")

#: The slots of the global stylesheets and the global module scripts.
STYLES_SLOT = "shell.styles"
SCRIPTS_SLOT = "shell.scripts"

#: Where a stylesheet is linked: ``bare`` on every page including the sign-in page, ``shell`` on the pages with the shell before the
#: stylesheets of the regions' components, ``late`` on those pages after them (so it can override them).
STAGES = ("bare", "shell", "late")


def region_slot(region: str) -> str:
    """The id of the slot of a region."""
    return f"shell.region.{region}"


@dataclass(frozen=True)
class ShellComponent:
    """A component of a region: the template that draws it and the stylesheet it needs (``""`` for none)."""

    template: str
    stylesheet: str = ""


def check_static_url(url: str, what: str) -> None:
    """A URL a page links lies under ``/static/`` (the content security policy) and climbs nowhere."""
    if not url.startswith("/static/") or ".." in url or "//" in url[1:]:
        raise ValueError(f"{what} lies under /static/ (the content security policy): {url!r}")


@dataclass(frozen=True)
class ShellAsset:
    """A global stylesheet or module script: its URL (under ``/static/``) and, for a stylesheet, where it is linked (:data:`STAGES`)."""

    url: str
    stage: str = "shell"

    def __post_init__(self) -> None:
        check_static_url(self.url, "a shell asset")
        if self.stage not in STAGES:
            raise ValueError(f"the stage of a shell asset is one of {STAGES}: {self.stage!r}")


class ShellError(FailClosedError):
    """A contribution to the shell that cannot be drawn (a part of a region that is no :class:`ShellComponent` or whose template does
    not load, a stylesheet or script that is no :class:`ShellAsset`): the distribution that made it is refused as a whole (ADR-131,
    addendum 15)."""


def check_template(
    environment: Environment,
    template: str,
    error: type[FailClosedError],
    distribution: str,
    what: str,
) -> None:
    """The template ``template`` of ``what`` loads and compiles in ``environment``; otherwise ``error`` is raised naming
    ``distribution`` (the shell's parts and the page regions' parts share this check). A missing template and one that cannot be
    read (a syntax error) are both the distribution's failure; the sentence shown carries the kind of the error, never its text."""
    from jinja2 import TemplateError, TemplateNotFound

    try:
        environment.get_template(template)
    except TemplateNotFound as caught:
        raise error(distribution, f"{what}: the template {template!r} does not exist") from caught
    except TemplateError as caught:
        raise error(
            distribution,
            f"{what}: the template {template!r} cannot be read ({type(caught).__name__}: {caught})",
            summary=f"{what}: the template {template!r} cannot be read ({type(caught).__name__})",
        ) from caught


def check_shell(registry: Registry, environment: Environment | None = None) -> None:
    """Every part of the shell's regions is a :class:`ShellComponent` and, given the Jinja ``environment``, its template loads; every
    contribution to :data:`STYLES_SLOT` and :data:`SCRIPTS_SLOT` is a :class:`ShellAsset`. The first that is not raises
    :class:`ShellError` naming its distribution (the kind of the error, never its text)."""
    for region in REGIONS:
        for contribution in registry.contributions(region_slot(region)):
            where = f"{contribution.distribution}/{contribution.key} in {region_slot(region)}"
            part = contribution.value
            if not isinstance(part, ShellComponent):
                raise ShellError(
                    contribution.distribution,
                    f"shell component {where} is no ShellComponent ({type(part).__name__})",
                )
            if environment is not None:
                check_template(
                    environment,
                    part.template,
                    ShellError,
                    contribution.distribution,
                    f"shell component {where}",
                )
    for slot in (STYLES_SLOT, SCRIPTS_SLOT):
        for contribution in registry.contributions(slot):
            if not isinstance(contribution.value, ShellAsset):
                raise ShellError(
                    contribution.distribution,
                    f"{contribution.distribution}/{contribution.key} in {slot} is no ShellAsset ({type(contribution.value).__name__})",
                )
