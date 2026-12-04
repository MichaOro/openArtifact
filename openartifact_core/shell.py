"""The screen renderer of the core: the page shell has neutral regions, and what is drawn in them is what was registered.

A region is an additive slot of the core, ``shell.region.<name>``. A distribution contributes a :class:`ShellComponent` (the
template that draws it and the stylesheet it needs) with a key and an order. The shell template includes the components of a
region in order and links their stylesheets. The page's own content is not a region: it is the page.
"""

from __future__ import annotations

from dataclasses import dataclass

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
