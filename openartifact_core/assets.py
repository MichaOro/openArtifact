"""Assets of distributions: translations, templates and static files, merged by the core (ADR-131, addendum 3).

The core declares three additive slots, :data:`LOCALES_SLOT`, :data:`TEMPLATES_SLOT` and :data:`STATIC_SLOT`. A distribution
contributes at most one directory to each, under the key of its own name (:func:`contribute_assets`). The core knows no
distribution: it takes the directories in the order of the slot and merges them, the same way every time.

* Translations (``<code>.json``, flat objects of text): the union of the keys. A key that two distributions define is a conflict,
  and the **later** distribution (in the order of the slot) is refused its translations as a whole (:func:`merge_locales` reports it in
  ``MergedLocales.refused``; the host then refuses the whole distribution, ADR-131 add. 15); the earlier one keeps its own. A text under one key must have one meaning, so there is nothing sensible to pick. Keys that start with
  ``_`` are metadata of a file (``_name``); there the earlier distribution wins and nothing is refused.
* Templates and static files: a relative path belongs to one distribution, its **owner**. The owner is fixed by the load, never by
  the number given to :func:`contribute_assets`, the layout or the order in which distributions are found: the host owns every
  path it has, then each other distribution in the load order of the registry (``Registry.loaded``: the ones others need first,
  otherwise by name) owns the paths no earlier one has (:func:`owners_first`). A distribution that has a path an earlier one
  owns is refused as a whole (:func:`file_conflicts` names it, the path and the owner; the host refuses it, ADR-131 add. 15), the
  owner keeps the path; with several, the host refuses them one at a time from the earliest in the load order, so a distribution
  is measured only against the ones that stay. There is no way to replace a single file of another distribution. A name is looked up in the
  directories in the order of the slot; with no path in two directories that order decides nothing.

The slots hold :class:`~pathlib.Path` values. Reading files is all this module does; serving them is the host's.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from openartifact_core.contract import DistributionContext
    from openartifact_core.registry import Registry

logger = logging.getLogger(__name__)

LOCALES_SLOT = "assets.locales"
TEMPLATES_SLOT = "assets.templates"
STATIC_SLOT = "assets.static"
#: The slots of this module with the sentence that describes each (the registry declares them).
SLOTS = {
    LOCALES_SLOT: "a directory of translations per distribution: <code>.json, flat keys; the union is the dictionary",
    TEMPLATES_SLOT: "a directory of page templates per distribution; a path two have refuses the later one",
    STATIC_SLOT: "a directory of static files per distribution, served under one prefix; a path two have refuses the later one",
}
#: The number the helper gives a distribution that names none: after the ones that name a smaller one (distribution 0 uses 100).
DEFAULT_ORDER = 1000
#: What a file name in a locales directory has to look like (without ``.json``) to be a language.
LOCALE_CODE = re.compile(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})?")


def contribute_assets(
    ctx: DistributionContext,
    *,
    locales: Path | None = None,
    templates: Path | None = None,
    static: Path | None = None,
    order: int = DEFAULT_ORDER,
) -> None:
    """Contribute the directories of this distribution (the ones given) to the slots of the assets. The key is the name of the
    distribution; ``order`` is the place in the slot: the order in which names are looked up, and who keeps a key of a text. It
    decides no template or file two distributions have (see the module's rule)."""
    for slot, directory in (
        (LOCALES_SLOT, locales),
        (TEMPLATES_SLOT, templates),
        (STATIC_SLOT, static),
    ):
        if directory is not None:
            ctx.contribute(slot, ctx.distribution, Path(directory), order=order)


def directories(registry: Registry, slot: str) -> list[tuple[str, Path]]:
    """``(distribution, directory)`` of a slot of the assets in its order."""
    return [(c.distribution, Path(c.value)) for c in registry.contributions(slot)]


# ── translations ──────────────────────────────────────────────────────────────


def read_locales(directory: Path) -> dict[str, dict[str, str]]:
    """The languages of a directory: ``{code: {key: text}}`` from every ``<code>.json``.

    Raises :class:`ValueError` for a file that is not one flat object of text."""
    found: dict[str, dict[str, str]] = {}
    for path in sorted(directory.glob("*.json")):
        if not LOCALE_CODE.fullmatch(path.stem):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError(f"{path}: cannot be read ({error})") from error
        if not isinstance(data, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in data.items()
        ):
            raise ValueError(f"{path.name}: a locale is one flat object of text")
        found[path.stem] = data
    return found


@dataclass
class MergedLocales:
    """The translations of all distributions: ``{code: {key: text}}``, the distributions that were refused their texts and why, and
    which distribution defines each key."""

    messages: dict[str, dict[str, str]] = field(default_factory=dict)
    refused: dict[str, str] = field(default_factory=dict)
    owners: dict[str, str] = field(default_factory=dict)


def merge_locales(sources: Iterable[tuple[str, Path]]) -> MergedLocales:
    """Merge the locales of ``(distribution, directory)`` in the order given; see the module's rule for a key two define."""
    merged = MergedLocales()
    for name, directory in sources:
        try:
            languages = read_locales(directory)
        except ValueError as error:
            merged.refused[name] = f"its translations cannot be read: {error}"
            logger.error("translations of %r refused: %s", name, error)
            continue
        clash = {
            f"{key} ({merged.owners[key]})"
            for code, texts in languages.items()
            for key in texts
            if not key.startswith("_") and key in merged.messages.get(code, {})
        }
        if clash:
            shown = ", ".join(sorted(clash)[:5]) + (", ..." if len(clash) > 5 else "")
            reason = f"it defines keys that an earlier distribution defines already: {shown}"
            merged.refused[name] = reason
            logger.error("translations of %r refused: %s", name, reason)
            continue
        for code, texts in languages.items():
            target = merged.messages.setdefault(code, {})
            for key, text in texts.items():
                if key.startswith("_") and key in target:
                    continue  # metadata of a file: the earlier distribution keeps it
                target[key] = text
                merged.owners.setdefault(key, name)
    return merged


# ── templates and static files ────────────────────────────────────────────────


def owners_first(
    registry: Registry, sources: Iterable[tuple[str, Path]], *, host: str
) -> list[tuple[str, Path]]:
    """``sources`` in the order in which their distributions own a path: ``host`` first, then the load order of ``registry``."""
    rank = {d.name: i for i, d in enumerate(registry.loaded)}
    rank[host] = -1
    return sorted(sources, key=lambda source: rank.get(source[0], len(rank)))


def file_conflicts(registry: Registry, slot: str, *, host: str) -> list[tuple[str, str, str]]:
    """The relative paths of the templates or static files of ``slot`` that two distributions have: ``(path, owner, later
    distribution)``, in a fixed order (the later distributions in the order of :func:`owners_first`, each path sorted). Every later
    distribution is to be refused; see the module's rule."""
    return shadowed_files(owners_first(registry, directories(registry, slot), host=host))


def shadowed_files(sources: Iterable[tuple[str, Path]]) -> list[tuple[str, str, str]]:
    """The relative paths that exist in several directories: ``(path, first, later distribution)``, in a fixed order. The
    first is the first distribution in ``sources`` that has it."""
    seen: dict[str, str] = {}
    shadowed: list[tuple[str, str, str]] = []
    for name, directory in sources:
        if not directory.is_dir():
            continue
        for path in sorted(p for p in directory.rglob("*") if p.is_file()):
            relative = path.relative_to(directory).as_posix()
            if relative in seen:
                shadowed.append((relative, seen[relative], name))
            else:
                seen[relative] = name
    return shadowed


def log_shadowed(kind: str, sources: Iterable[tuple[str, Path]]) -> list[tuple[str, str, str]]:
    """Log (a warning each) the files of ``kind`` that a later distribution has under the name of an earlier one."""
    found = shadowed_files(sources)
    for relative, winner, loser in found:
        logger.warning(
            "%s %r of %r is never used: %r has the same name and comes first",
            kind,
            relative,
            loser,
            winner,
        )
    return found
