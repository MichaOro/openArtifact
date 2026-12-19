"""The host side of the assets of distributions (ADR-131): what the core merged is installed into the translations, the templates
and the static files of the web application."""

from __future__ import annotations

import logging
from pathlib import Path

from jinja2 import FileSystemLoader
from starlette.templating import Jinja2Templates

from openartifact import i18n
from openartifact.distribution import NAME
from openartifact.web.generated import GeneratedFiles
from openartifact.web.static import RevalidatingStaticFiles
from openartifact_core import (
    LOCALES_SLOT,
    STATIC_SLOT,
    TEMPLATES_SLOT,
    FailClosedError,
    Registry,
    directories,
    file_conflicts,
    merge_locales,
)
from openartifact_core.assets import owners_first

logger = logging.getLogger(__name__)


class AssetsError(FailClosedError):
    """The translations, templates or static files of a distribution that cannot be installed (fail closed, ADR-131 add. 15)."""


def install_assets(core: Registry, templates: Jinja2Templates) -> list[Path]:
    """Install the assets of the distributions of ``core``: the merged translations into :mod:`openartifact.i18n`, the template
    directories (in order) into ``templates``. Returns the static directories in order, for :func:`static_files`.

    Fail closed: a directory that is missing, a locale that cannot be read, a key that an earlier distribution defines already and
    a template or static file whose path another distribution owns (this distribution, the host, owns all of its own; see
    :mod:`openartifact_core.assets`) raise an :class:`AssetsError` that names the distribution (nothing is installed then).

    Called once when the application is built. The translations and the templates are those of the process, like the
    ``templates`` object itself; an application built later installs its own."""
    locale_dirs = directories(core, LOCALES_SLOT)
    template_dirs = directories(core, TEMPLATES_SLOT)
    static_dirs = directories(core, STATIC_SLOT)
    for kind, found in (
        ("translations", locale_dirs),
        ("templates", template_dirs),
        ("static files", static_dirs),
    ):
        for name, directory in found:
            if not directory.is_dir():
                raise AssetsError(
                    name,
                    f"the {kind} of {name} refused: {directory} is no directory",
                    summary=f"its {kind} are refused: the directory is missing",
                )
    # the owners decide a key two define, never the number or the layout: the host first, then the load order
    merged = merge_locales(owners_first(core, locale_dirs, host=NAME))
    for name, reason in merged.refused.items():
        raise AssetsError(
            name,
            f"the translations of {name} refused: {reason}",
            summary=f"its translations are refused: {reason.split(':')[0]}",
        )
    # the earliest in the load order is refused first: a later distribution is measured only against the ones that stay
    load_order = [d.name for d in core.loaded]
    conflicts = [
        (load_order.index(later), kind, relative, owner, later)
        for kind, slot in (("template", TEMPLATES_SLOT), ("static file", STATIC_SLOT))
        for relative, owner, later in file_conflicts(core, slot, host=NAME)
    ]
    if conflicts:
        _, kind, relative, owner, later = min(conflicts)
        shown = repr(relative[:200])
        raise AssetsError(
            later,
            f"the {kind}s of {later} refused: the {kind} {shown} is one of {owner} already",
            summary=f"its {kind}s are refused: the {kind} {shown} is one of {owner} already",
        )
    i18n.install(merged.messages)
    templates.env.loader = FileSystemLoader([str(d) for _, d in template_dirs])
    if templates.env.cache is not None:
        templates.env.cache.clear()
    return [d for _, d in static_dirs]


def static_files(
    static_dirs: list[Path],
    *,
    build: str = "",
    immutable: bool = True,
    generated: GeneratedFiles | None = None,
) -> RevalidatingStaticFiles | None:
    """The static application of ``/static`` over the directories, or ``None`` when no distribution has any. Under the URL of
    ``build`` (``/static/<build>/...``) a file is cached for ever, unless ``immutable`` is off (see :class:`RevalidatingStaticFiles`)."""
    if not static_dirs:
        return None
    return RevalidatingStaticFiles(
        directories=static_dirs, build=build, immutable=immutable, generated=generated
    )
