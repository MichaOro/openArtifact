"""The screen renderer of the core: the page shell has neutral regions, and what is drawn in them is what was registered.

A region is an additive slot of the core, ``shell.region.<name>``. A distribution contributes a :class:`ShellComponent` (the
template that draws it and the stylesheet it needs) with a key and an order. The shell template includes the components of a
region in order and links their stylesheets. The page's own content is not a region: it is the page.

:func:`check_shell` checks the contributions once, when the application is built: a part that cannot be drawn refuses its distribution
(:class:`ShellError`), so no page answers with an error for it. A template that loads and fails only while it is drawn cannot be seen
then: :class:`ContainedParts` draws such a part of another distribution than the host empty, and says so once.
"""

from __future__ import annotations

import dataclasses
import logging
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from jinja2 import Template

from openartifact_core.contract import FailClosedError

if TYPE_CHECKING:
    from jinja2 import Environment
    from jinja2.runtime import Context

    from openartifact_core.registry import Contribution, Registry

logger = logging.getLogger(__name__)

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
    not load, a stylesheet or script that is no :class:`ShellAsset`): the distribution that made it is refused as a whole (ADR-133)."""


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


#: What :class:`ContainedParts` tells the host about a part that failed while a page was drawn: its distribution, its slot, its key and the
#: kind of the error (its class name; never its text, which may carry a value).
PartFailed = Callable[[str, str, str, str], None]


class _ContainedTemplate(Template):
    """The template of a part as an include draws it, contained. The include gets the context from the part's own template (the page's
    variables, its own loop variables), so the part sees what a plain include gives it; the part is drawn into a buffer, and an error
    while it is drawn leaves it empty (nothing it wrote before the error reaches the page)."""

    def __new__(cls, *args: Any, **kwargs: Any) -> _ContainedTemplate:
        return object.__new__(cls)

    def __init__(
        self, template: Template, parts: ContainedParts, where: tuple[str, str, str]
    ) -> None:
        self.environment = template.environment
        self.name = template.name
        self._template = template
        self._parts = parts
        self._where = where

    def new_context(
        self,
        vars: dict[str, Any] | None = None,
        shared: bool = False,
        locals: Mapping[str, Any] | None = None,
    ) -> Context:
        return self._template.new_context(vars, shared, locals)

    def root_render_func(self, context: Context) -> Iterator[str]:
        # it may have failed earlier on this page (a page may draw a part twice)
        if self._parts.has_failed(self._where):
            return
        try:
            drawn = list(self._template.root_render_func(context))
        except Exception as error:
            self._parts.fail(self._where, error)
            return
        yield from drawn


class ContainedParts:
    """Draws the parts of other distributions than the host contained, in the shell's regions and in the page regions. A part whose
    template fails while a page is drawn (an include of a template that is not there, an error in an expression, an undefined value)
    is drawn empty, the page is drawn without it, and ``report(distribution, slot, key, kind)`` is called once for it; the part stays
    empty from then on in this process, it is not drawn again until the application restarts. The parts of ``hosts`` (the host and
    the core) are not touched: :meth:`part` gives them back as they were contributed, and the page includes them as before."""

    def __init__(
        self, environment: Environment, hosts: Collection[str], report: PartFailed
    ) -> None:
        self._environment = environment
        self._hosts = frozenset(hosts)
        self._report = report
        self._empty = environment.from_string("")
        self._failed: set[tuple[str, str, str]] = set()

    def part(self, contribution: Contribution) -> Any:
        """The value of ``contribution`` as a page draws it: the host's as it is, another distribution's with its template contained."""
        value = contribution.value
        if contribution.distribution in self._hosts:
            return value
        return dataclasses.replace(value, template=self._contained(contribution, value.template))

    def has_failed(self, where: tuple[str, str, str]) -> bool:
        return where in self._failed

    def _contained(self, contribution: Contribution, name: str) -> Template:
        where = (contribution.distribution, contribution.slot, contribution.key)
        if where in self._failed:
            return self._empty
        try:
            template = self._environment.get_template(name)
        except Exception as error:  # it was there when the application was built
            self.fail(where, error)
            return self._empty
        return _ContainedTemplate(template, self, where)

    def fail(self, where: tuple[str, str, str], error: Exception) -> None:
        """The part ``where`` (distribution, slot, key) failed while a page was drawn: it is left empty from now on, the log and
        ``report`` get the kind of the error, once."""
        if where in self._failed:
            return
        self._failed.add(where)
        distribution, slot, key = where
        kind = type(error).__name__
        logger.warning(
            "The part %s of the distribution %s in %s failed while a page was drawn (%s): it is left empty from now on",
            key,
            distribution,
            slot,
            kind,
        )
        try:
            self._report(distribution, slot, key, kind)
        except Exception as failure:  # the page is drawn all the same
            logger.warning(
                "The failed part %s of %s could not be reported (%s)",
                key,
                distribution,
                type(failure).__name__,
            )
