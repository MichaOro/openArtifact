"""Loading distributions: discovery, the order (dependencies first) and the refusals.

A distribution that cannot be loaded never stops the core: it is refused with a sentence (log and registry), its
contributions are not there, and the distributions that need it are refused in turn.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Collection, Iterable, Mapping
from importlib import metadata

from openartifact_core.contract import (
    CORE_API_VERSION,
    CORE_OWNER,
    Distribution,
    DistributionContext,
    Refusal,
    accepts_core,
)
from openartifact_core.registry import Loaded, Registry

logger = logging.getLogger(__name__)

#: The shape of a distribution's name: lower case, digits and dashes, starting with a letter, at most 32 characters. The name
#: becomes a prefix of keys, tables and environment names, so it has to be safe in all of them.
NAME_PATTERN = re.compile(r"[a-z][a-z0-9-]{0,31}")


class Discovered(list[Distribution]):
    """What :func:`discover` found: the distributions, and in :attr:`refused` the entry points that gave none."""

    def __init__(self, found: Iterable[Distribution] = (), refused: Iterable[Refusal] = ()) -> None:
        super().__init__(found)
        #: One :class:`Refusal` per entry point that did not load or gave no :class:`Distribution`: the entry point's name, the
        #: version of the package that announces it, and a sentence with the kind of the error, never its text.
        self.refused: list[Refusal] = list(refused)


def discover(group: str) -> Discovered:
    """The distributions that the installed packages announce in the entry-point group ``group``.

    The group is the host's to name, so the core carries no name of a distribution. An entry point that does not load, or that is no
    :class:`Distribution` (or a function that returns one), is logged and is a refusal in :attr:`Discovered.refused`, which the host
    puts into the registry's ``refused`` (so it shows wherever a refusal does)."""
    found = Discovered()
    for entry in metadata.entry_points(group=group):
        dist = getattr(entry, "dist", None)
        version = str(getattr(dist, "version", "") or "")
        try:
            loaded = entry.load()
            candidate = (
                loaded() if callable(loaded) and not isinstance(loaded, Distribution) else loaded
            )
        except Exception as error:
            logger.warning("the distribution %r could not be loaded", entry.name, exc_info=True)
            found.refused.append(
                Refusal(
                    entry.name,
                    version,
                    f"its entry point {entry.name!r} in {group!r} could not be loaded ({type(error).__name__})",
                )
            )
            continue
        if not isinstance(candidate, Distribution):
            logger.warning(
                "the entry point %r of %r is no distribution: it is ignored", entry.name, group
            )
            found.refused.append(
                Refusal(
                    entry.name,
                    version,
                    f"its entry point {entry.name!r} in {group!r} gives no Distribution ({type(candidate).__name__})",
                )
            )
            continue
        found.append(candidate)
    return found


def _cycle_from(start: str, needs: dict[str, tuple[str, ...]]) -> list[str]:
    """A cycle that ``start`` leads into (the names in order, the first repeated at the end), or ``[]``."""
    path: list[str] = []

    def walk(name: str) -> list[str]:
        if name in path:
            return [*path[path.index(name) :], name]
        if name not in needs:
            return []
        path.append(name)
        for need in needs[name]:
            cycle = walk(need)
            if cycle:
                return cycle
        path.pop()
        return []

    return walk(start)


def _refuse(registry: Registry, dist: Distribution, reason: str, *, error: bool = False) -> None:
    registry.refused.append(Refusal(dist.name, dist.version, reason))
    log = logger.error if error else logger.warning
    log("distribution %r refused: %s", dist.name, reason)


def load(
    registry: Registry,
    distributions: Iterable[Distribution],
    *,
    core_version: str = CORE_API_VERSION,
    layout: Mapping[str, list[str]] | None = None,
    hide: Mapping[str, list[str]] | None = None,
    reserved: Collection[str] = (),
    refuse: Mapping[str, str] | None = None,
) -> None:
    """Load ``distributions`` into ``registry``: the ones others need first, otherwise by name (never in the order they were
    found), then freeze the registry with the optional ``layout`` (a list of keys that come first, per slot id) and ``hide`` (keys the
    installation hides, per slot id, where their maker allows it: ADR-131, addendum 19).

    ``reserved`` are names the host keeps for its own key spaces (the first segment of a key it stores): a distribution of that name
    is refused. A name that does not match :data:`NAME_PATTERN` is refused too.

    Refused, each with a logged sentence and without a trace in the slots: a name taken twice or reserved, an unreadable or
    incompatible core range, a missing dependency, a dependency that was refused, a cycle, an exception inside ``register``.

    ``refuse`` maps names to a sentence: those distributions are refused with it, before anything of them is registered (the host
    uses it for a distribution whose fail-closed contributions could not be built, ADR-131 add. 10); the ones that need them follow."""
    pending: list[Distribution] = []
    done: set[str] = {d.name for d in registry.loaded}
    names: set[str] = set(done)
    refused: set[str] = set()
    for dist in sorted(distributions, key=lambda d: (d.name, d.version)):
        if dist.name == CORE_OWNER or not dist.name:
            _refuse(registry, dist, f"the name {dist.name!r} is not allowed")
        elif not NAME_PATTERN.fullmatch(dist.name):
            _refuse(
                registry,
                dist,
                f"the name {dist.name!r} is not allowed: it has to match {NAME_PATTERN.pattern} "
                "(lower case letters, digits and dashes, at most 32 characters, starting with a letter)",
            )
        elif dist.name in reserved:
            _refuse(
                registry,
                dist,
                f"the name {dist.name!r} is not allowed: the host keeps it for its own keys",
            )
        elif dist.name in (refuse or {}):
            refused.add(dist.name)
            _refuse(registry, dist, (refuse or {})[dist.name], error=True)
        elif dist.name in names:
            _refuse(registry, dist, f"another distribution is called {dist.name!r} already")
        else:
            try:
                compatible = accepts_core(dist.core, core_version)
            except ValueError as error:
                refused.add(dist.name)
                _refuse(registry, dist, f"its core range cannot be read: {error}")
                continue
            if not compatible:
                refused.add(dist.name)
                _refuse(
                    registry,
                    dist,
                    f"it needs the core {dist.core!r}, this is core {core_version}",
                )
                continue
            names.add(dist.name)
            pending.append(dist)

    needs_of = {d.name: d.needs for d in pending}
    while pending:
        progressed = False
        for dist in list(pending):
            gone = [n for n in dist.needs if n in refused]
            missing = [n for n in dist.needs if n not in names and n not in refused]
            if missing:
                pending.remove(dist)
                refused.add(dist.name)
                _refuse(registry, dist, f"it needs {', '.join(missing)}, which is not installed")
                progressed = True
            elif gone:
                pending.remove(dist)
                refused.add(dist.name)
                _refuse(registry, dist, f"it needs {', '.join(gone)}, which was refused")
                progressed = True
            elif all(n in done for n in dist.needs):
                pending.remove(dist)
                progressed = True
                if _register(registry, dist, _closure(dist.name, needs_of)):
                    done.add(dist.name)
                else:
                    refused.add(dist.name)
            if progressed:
                break  # start again from the first: the order stays stable
        if not progressed:
            needs = {d.name: d.needs for d in pending}
            cycle = _cycle_from(pending[0].name, needs)
            members = set(cycle) if cycle else {pending[0].name}
            sentence = " -> ".join(cycle) if cycle else pending[0].name
            for dist in [d for d in pending if d.name in members]:
                pending.remove(dist)
                refused.add(dist.name)
                _refuse(registry, dist, f"a cycle of needs: {sentence}")
    registry.freeze(
        layout, hide
    )  # the order of every slot, once, now that every distribution is in


def _closure(name: str, needs_of: dict[str, tuple[str, ...]]) -> set[str]:
    """Everything ``name`` needs, directly or through others."""
    seen: set[str] = set()
    stack = list(needs_of.get(name, ()))
    while stack:
        need = stack.pop()
        if need not in seen:
            seen.add(need)
            stack += needs_of.get(need, ())
    return seen


def _register(registry: Registry, dist: Distribution, allowed: set[str]) -> bool:
    registry.allow(dist.name, allowed)
    state = registry.snapshot()
    try:
        dist.register(DistributionContext(registry, dist.name))
    except Exception as error:
        registry.restore(state)
        _refuse(
            registry,
            dist,
            f"its register hook failed ({type(error).__name__}: {error}); its contributions are taken back",
            error=True,
        )
        logger.debug("register of %r", dist.name, exc_info=True)
        return False
    registry.loaded.append(Loaded(dist.name, dist.version, dist.needs))
    return True
